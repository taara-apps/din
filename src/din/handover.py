# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Starting Din while it's already open: the open one is asked over D-Bus, before this one
loads GTK and the rest of the app, which takes much longer than asking. An open one from
before an update makes way; otherwise it would only show its own window again. One that
doesn't answer at all can be ended (frozen.py): it keeps Din's name, so no other can open."""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import time
from contextlib import suppress
from pathlib import Path

from gi.repository import Gio, GLib

from . import APP_ID, VERSION

ANSWER_MS = 3000
AGAIN_MS = 5000  # it may only be busy, as while it starts
STARTS_S = 60  # so long after it began it may still be starting (stuck.py ends one that hangs then)
LEAVE_S = 10  # for an older Din to save everything and quit
QUITS_MS = 45000  # more, for one that doesn't answer any more because it's quitting
END_S = 3  # for one that's told to end


def _call(interface: str, method: str, args: GLib.Variant | None, wait: int | None = None) -> GLib.Variant:
    path = "/" + APP_ID.replace(".", "/")
    flags = Gio.DBusCallFlags.NO_AUTO_START
    bus = Gio.bus_get_sync(Gio.BusType.SESSION)
    return bus.call_sync(APP_ID, path, interface, method, args, None, flags, wait or ANSWER_MS, None)


def _late(error: GLib.Error) -> bool:
    return error.matches(Gio.io_error_quark(), Gio.IOErrorEnum.TIMED_OUT)


def frozen(wait: int | None = None) -> bool:
    """Is a Din open that doesn't answer? (GLib answers some calls on a thread of its own,
    also for a Din that hangs. This one needs the app itself.)"""
    try:
        _call("org.gtk.Actions", "List", None, wait or AGAIN_MS)
    except GLib.Error as e:
        return _late(e)
    return False


def _owner(of: str = APP_ID) -> int | None:
    """The process that has Din's name, or another one, on the bus."""
    bus = Gio.bus_get_sync(Gio.BusType.SESSION)
    name = "org.freedesktop.DBus"
    ask = "GetConnectionUnixProcessID"
    with suppress(GLib.Error):  # none has it
        args = GLib.Variant("(s)", (of,))
        return bus.call_sync(name, "/", name, ask, args, None, 0, ANSWER_MS, None).unpack()[0]
    return None


def _program(pid: int) -> str:
    with suppress(OSError):
        if Path(f"/proc/{pid}").stat().st_uid == os.getuid():
            return Path(f"/proc/{pid}/comm").read_text().strip()
    return ""


def _starting() -> bool:
    """Did the Din that has the name only just begin?"""
    try:
        # After the name, which may have spaces: the 22nd is when it began, in ticks since the computer did.
        began = int(Path(f"/proc/{_owner() or 0}/stat").read_text().rpartition(")")[2].split()[19])
    except (OSError, ValueError, IndexError):
        return False
    return time.clock_gettime(time.CLOCK_BOOTTIME) - began / os.sysconf("SC_CLK_TCK") < STARTS_S


def hangs() -> bool:
    """frozen(), but one that may only be starting gets more time."""
    while frozen():
        if not _starting():
            return True
    return False


def can_end() -> bool:
    """Not from a Flatpak or another container that counts programs for itself: the number
    the bus gives could be a program there that has nothing to do with Din."""
    bus = Gio.bus_get_sync(Gio.BusType.SESSION)  # kept: it closes with its last user
    if _owner(bus.get_unique_name()) != os.getpid():
        return False
    return not Path("/.flatpak-info").exists() and bool(_program(_owner() or 0))


def end() -> bool:
    """End the Din that doesn't answer. What it has saved is safe: files are replaced whole."""
    for how in (signal.SIGTERM, signal.SIGKILL):
        pid = _owner()
        if pid is None:
            return True
        if not can_end() or pid == os.getpid():
            return False
        program = _program(pid)
        if program == "xdg-dbus-proxy":  # speaks for a Flatpak: that has to be ended, not this
            with suppress(OSError, subprocess.SubprocessError):
                subprocess.run(["flatpak", "kill", APP_ID], timeout=END_S, capture_output=True)  # noqa: S603, S607
        else:
            # Held on to, then looked at again: its number can't pass to another program now.
            with suppress(OSError):
                held = os.pidfd_open(pid)
                try:
                    if _owner() == pid:
                        signal.pidfd_send_signal(held, how)
                finally:
                    os.close(held)
        until = time.monotonic() + END_S
        while time.monotonic() < until:
            if _owner() != pid:
                return True
            time.sleep(0.05)
    return False


def _number(version: str) -> tuple[int, ...]:
    return tuple(int(part) if part.isdigit() else 0 for part in version.split("."))


def replace_older() -> bool:
    """If the Din that's open is older than this one, ask it to quit, and wait until it has.
    False if there is one that doesn't answer."""
    actions = "org.gtk.Actions"
    try:
        if "version" in _call(actions, "List", None).unpack()[0]:  # since 2.1.1
            _enabled, _type, state = _call(actions, "Describe", GLib.Variant("(s)", ("version",))).unpack()[0]
            if _number(state[0]) >= _number(VERSION):
                return True
        args = GLib.Variant("(sava{sv})", ("quit", [], {}))
        _call("org.freedesktop.Application", "ActivateAction", args)
        until = time.monotonic() + LEAVE_S
        while time.monotonic() < until:
            _call("org.freedesktop.DBus.Peer", "Ping", None)
            time.sleep(0.05)
    except GLib.Error as e:
        return not (_late(e) and hangs())  # else none is open, or it has quit
    return not frozen(QUITS_MS)  # it was asked to quit, and hasn't


def quick_add() -> bool | None:
    """Ask the Din that's open to show quick add. False if none is open, None if it doesn't
    answer."""
    # As GTK sends it: lets the window that opens come to the front.
    token = os.environ.get("XDG_ACTIVATION_TOKEN") or os.environ.get("DESKTOP_STARTUP_ID")
    names = ("activation-token", "desktop-startup-id") if token else ()
    data = {name: GLib.Variant("s", token) for name in names}
    known = True
    try:
        args = GLib.Variant("(sava{sv})", ("quick-add", [], data))
        _call("org.freedesktop.Application", "ActivateAction", args)
    except GLib.Error as e:
        if _late(e):  # if it's only busy, it shows the window when it can
            return None if hangs() else True
        known = not e.matches(Gio.dbus_error_quark(), Gio.DBusError.INVALID_ARGS)
        if known:
            return False
    try:
        # Open since before an update, it doesn't know quick add. (Older GLibs don't say so.)
        if not known or "quick-add" not in _call("org.gtk.Actions", "List", None).unpack()[0]:
            print("Din was updated: quit it and open it again to use quick add.", file=sys.stderr)
            _call("org.freedesktop.Application", "Activate", GLib.Variant("(a{sv})", (data,)))
    except GLib.Error:
        pass  # it's quitting, or busy with the window
    return True
