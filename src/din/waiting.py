# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Reminders while Din is closed, on desktops that don't show them by themselves.

The app writes down what's still to come (notify.py) and becomes this helper when it
quits. It has no window and reads no calendars: it sleeps until the next reminder is
due, using no processor time at all, and ends as soon as the app is opened again. Once
a day, or when a calendar file changes, it lets the app make a new list, unseen."""

from __future__ import annotations

import errno
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timedelta

from gi.repository import Gio, GLib

from . import APP_ID, APPIMAGE, notify
from .config import Config
from .model.files import ACCOUNTS_DIR, CALENDARS_DIR, data_dir

OPTION = "reminders"  # din --reminders
BACKGROUND_OPTION = "background"  # din --background: look at the calendars, without a window
REFRESH_S = 24 * 3600
SETTLE_S = 20  # after a calendar file changed: more changes may follow
GRACE_S = 5  # the app that became this helper may still be leaving the bus


def command(option: str) -> list[str]:
    """This program as it was started (from a Flatpak or the source folder), with option."""
    if APPIMAGE:
        return [APPIMAGE, f"--{option}"]
    start = len(sys.orig_argv) - len(sys.argv) + 1
    return [sys.executable, *sys.orig_argv[1:start], f"--{option}"]


def become(option: str) -> None:
    """Turn this process into din --option: its memory is given back. Started from a
    terminal, a new process does it, so the terminal isn't kept waiting. From an AppImage
    too: its files stay unpacked for as long as the process lasts."""
    args = command(option)
    sys.stdout.flush()
    sys.stderr.flush()
    try:
        if APPIMAGE or os.isatty(0):
            subprocess.Popen(  # noqa: S603 (Din itself, as it was started)
                args, stdin=subprocess.DEVNULL, start_new_session=True
            )
        else:
            os.execv(args[0], args)  # noqa: S606
    except OSError as e:
        print(f"Din: couldn’t wait for reminders: {e}", file=sys.stderr)


class Alarm:
    """Calls back at a moment of the clock, also when the computer slept through it or
    the clock was changed. Nothing runs until then."""

    def __init__(self, on_ring):
        self._on_ring = on_ring
        self._fd = os.timerfd_create(time.CLOCK_REALTIME, flags=os.TFD_NONBLOCK | os.TFD_CLOEXEC)
        GLib.unix_fd_add_full(GLib.PRIORITY_DEFAULT, self._fd, GLib.IOCondition.IN, self._ready)

    def set(self, at: float) -> None:
        flags = os.TFD_TIMER_ABSTIME | os.TFD_TIMER_CANCEL_ON_SET
        os.timerfd_settime(self._fd, flags=flags, initial=max(at, 1.0))

    def _ready(self, *_args) -> bool:
        try:
            os.read(self._fd, 8)
        except OSError as e:
            if e.errno == errno.EAGAIN:
                return GLib.SOURCE_CONTINUE
            # ECANCELED: the clock was set, so what's due may have changed.
        self._on_ring()
        return GLib.SOURCE_CONTINUE


class Waiting(Gio.Application):
    def __init__(self):
        # Not unique: it doesn't take the app's name, so opening Din opens the app.
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.NON_UNIQUE)
        self.refresh = False  # quit to make a new list
        self._settling = 0

    def do_startup(self) -> None:
        Gio.Application.do_startup(self)
        self.config = Config()
        GLib.set_application_name(self.config.app_name)  # else KDE calls the sender python3
        self.made, self.items = notify.read_list()
        self._began = time.monotonic()
        # Where the desktop hands a click to the program that sent the notification.
        for name in ("show-date", "join", "snooze", "finish-task"):
            action = Gio.SimpleAction.new(name, GLib.VariantType.new("s"))
            action.connect("activate", self._on_action)
            self.add_action(action)
        self._alarm = Alarm(self._ring)
        self._monitors = [
            Gio.File.new_for_path(str(data_dir() / name)).monitor_directory(Gio.FileMonitorFlags.NONE, None)
            for name in (CALENDARS_DIR, ACCOUNTS_DIR)
        ]
        for monitor in self._monitors:
            monitor.connect("changed", self._on_files)
        Gio.bus_watch_name(
            Gio.BusType.SESSION, APP_ID, Gio.BusNameWatcherFlags.NONE, lambda *_args: self._app_opened(), None
        )

    def do_activate(self) -> None:
        self.hold()
        self._ring()

    def _app_opened(self) -> None:
        if time.monotonic() - self._began > GRACE_S:
            self.quit()
        else:  # it may be the one that's leaving
            GLib.timeout_add_seconds(GRACE_S, lambda: self._look_again() and False)

    def _look_again(self) -> None:
        def answered(bus, result) -> None:
            try:
                if bus.call_finish(result).unpack()[0]:
                    self.quit()
            except GLib.Error:
                pass

        self.get_dbus_connection().call(
            "org.freedesktop.DBus",
            "/org/freedesktop/DBus",
            "org.freedesktop.DBus",
            "NameHasOwner",
            GLib.Variant("(s)", (APP_ID,)),
            None,
            Gio.DBusCallFlags.NONE,
            -1,
            None,
            answered,
        )

    def _on_files(self, *_args) -> None:
        if not self._settling:
            self._settling = GLib.timeout_add_seconds(SETTLE_S, self._make_new_list)

    def _make_new_list(self) -> bool:
        self.refresh = True
        self.quit()
        return GLib.SOURCE_REMOVE

    def _snoozed(self) -> list[dict]:
        return self.config["snoozed"] or []

    def _ring(self) -> None:
        """Show what's due, then sleep until the next one."""
        now = time.time()
        due = [item for item in self.items if item["at"] <= now]
        self.items = [item for item in self.items if item["at"] > now]
        snoozed = self._snoozed()
        back = [s for s in snoozed if datetime.fromisoformat(s["at"]).timestamp() <= now]
        for item in [*due, *back]:
            notify.send(self, item, self.config["snooze-minutes"])
        if back:
            self.config["snoozed"] = [s for s in snoozed if s not in back]
        if due:  # so the app doesn't show them again as missed
            self.config["reminders-checked"] = datetime.now().isoformat(timespec="seconds")
        if now - self.made > REFRESH_S and time.monotonic() - self._began > GRACE_S:
            self._make_new_list()
            return
        self._sleep(now)

    def _sleep(self, now: float) -> None:
        moments = [item["at"] for item in self.items]
        moments += [datetime.fromisoformat(s["at"]).timestamp() for s in self._snoozed()]
        self._alarm.set(min(moments + [max(self.made, now - REFRESH_S) + REFRESH_S + GRACE_S + 1]))

    def _on_action(self, action: Gio.SimpleAction, target: GLib.Variant) -> None:
        if action.get_name() == "snooze":
            snooze(self, self.config, target.get_string())
            self._sleep(time.time())
            return
        # Opening something is the app's work: its D-Bus service starts it.
        self.get_dbus_connection().call(
            APP_ID,
            "/" + APP_ID.replace(".", "/"),
            "org.freedesktop.Application",
            "ActivateAction",
            GLib.Variant("(sava{sv})", (action.get_name(), [target], {})),
            None,
            Gio.DBusCallFlags.NONE,
            -1,
            None,
            None,
        )


def snooze(app: Gio.Application, config: Config, payload: str) -> None:
    """Later again. payload comes from the notification, or from any program on the bus."""
    try:
        item = json.loads(payload)
        item = {key: str(item.get(key, "")) for key in notify.TEXTS}
    except (ValueError, AttributeError, RecursionError):
        return
    later = datetime.now() + timedelta(minutes=config["snooze-minutes"])
    item["at"] = later.isoformat(timespec="seconds")
    if item["id"]:
        app.withdraw_notification(item["id"])
    config["snoozed"] = [*(config["snoozed"] or []), item]


def main() -> int:
    app = Waiting()
    status = app.run([])
    Gio.Settings.sync()
    if app.refresh:
        become(BACKGROUND_OPTION)
    return status
