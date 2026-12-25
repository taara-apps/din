# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Desktop integration: the .desktop entry, app icon and start-at-login.

Run from the source folder, Din registers itself with the desktop. Installed, the
package provides all that; as a Flatpak, start-at-login goes through the Background
portal.
"""

from __future__ import annotations

import os
import sys
from importlib.resources import files
from pathlib import Path

from gi.repository import Gio, GLib

from . import APP_ID, COMMAND, PROFILE, waiting

DEVEL = PROFILE == "development"
IN_FLATPAK = os.path.exists("/.flatpak-info")
PORTAL = ("org.freedesktop.portal.Desktop", "/org/freedesktop/portal/desktop")


def _config_home() -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")


def _data_home() -> Path:
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")


LAUNCHER_PATH = _data_home() / "applications" / f"{APP_ID}.desktop"
ICON_PATH = _data_home() / "icons" / "hicolor" / "scalable" / "apps" / f"{APP_ID}.svg"
SYMBOLIC_ICON_PATH = _data_home() / "icons" / "hicolor" / "symbolic" / "apps" / f"{APP_ID}-symbolic.svg"
AUTOSTART_PATH = _config_home() / "autostart" / f"{APP_ID}.desktop"
# Lets GNOME Shell start Din for searches when it isn't running.
DBUS_SERVICE_PATH = _data_home() / "dbus-1" / "services" / f"{APP_ID}.service"


QUICK_ADD_OPTION = "quick-add"


def quick_add_command() -> str:
    """The command for a shortcut that opens quick add from any app."""
    if IN_FLATPAK:
        return f"flatpak run {APP_ID} --{QUICK_ADD_OPTION}"
    return f"{COMMAND or f'"{sys.executable}" -m din'} --{QUICK_ADD_OPTION}"


def _desktop_entry(background: bool) -> str:
    # The project's own interpreter, so the entry works without `uv run`.
    command = COMMAND or f'"{sys.executable}" -m din'
    if background:
        command += f" --{waiting.BACKGROUND_OPTION}"
    else:
        command += " %U"  # .ics files opened with Din
    lines = [
        "[Desktop Entry]",
        "Type=Application",
        "Name=Din",
        "Comment=Plan your days and get reminders",
        "Keywords=calendar;event;reminder;schedule;",
        f"Exec={command}",
        f"Icon={APP_ID}",
        "Categories=GNOME;GTK;Office;Calendar;",
        "MimeType=text/calendar;",
        "StartupNotify=true",
    ]
    if background:
        lines += ["NoDisplay=true", "X-GNOME-Autostart-enabled=true"]
    return "\n".join(lines) + "\n"


def _write_if_changed(path: Path, content: str) -> bool:
    if not path.exists() or path.read_text() != content:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
        return True
    return False


def _from_source(path: Path) -> bool:
    """Was this entry written by a Din that ran from its source folder?"""
    try:
        return " -m din" in path.read_text(errors="replace")
    except OSError:
        return False


def install() -> None:
    """Register Din with the desktop so it has a name and icon.

    GNOME Shell needs the .desktop file to display the app's notifications.
    """
    if IN_FLATPAK:
        return  # the Flatpak brings its own launcher, icons and D-Bus service
    if COMMAND or flatpak_installed():
        # The package has its own launcher. One left by running Din from the source
        # folder would open that copy from the app grid instead. (One the person changed
        # with a menu editor is theirs.)
        if _from_source(LAUNCHER_PATH):
            for path in (LAUNCHER_PATH, ICON_PATH, SYMBOLIC_ICON_PATH):
                path.unlink(missing_ok=True)
        if _from_source(DBUS_SERVICE_PATH):
            DBUS_SERVICE_PATH.unlink()
        if COMMAND and _from_source(AUTOSTART_PATH):
            set_autostart(True)
        return
    if _write_if_changed(LAUNCHER_PATH, _desktop_entry(background=False)):
        # So "Open With" lists Din for .ics files (the launcher's MimeType).
        try:
            Gio.Subprocess.new(
                ["update-desktop-database", "-q", str(LAUNCHER_PATH.parent)],
                Gio.SubprocessFlags.STDERR_SILENCE,
            )
        except GLib.Error:
            pass  # not installed: GNOME catches up on its own later
    _write_if_changed(ICON_PATH, files("din").joinpath("data/icon.svg").read_text())
    _write_if_changed(SYMBOLIC_ICON_PATH, files("din").joinpath("data/icon-symbolic.svg").read_text())
    _write_if_changed(
        DBUS_SERVICE_PATH,
        f'[D-BUS Service]\nName={APP_ID}\nExec="{sys.executable}" -m din --gapplication-service\n',
    )
    if AUTOSTART_PATH.exists():
        set_autostart(True)  # also refreshes the command if the interpreter moved


def flatpak_install_command(file: str) -> str:
    """Updates this Flatpak from a file: for this person only if that's how it was installed,
    as another copy for everyone would sit beside it, unused."""
    info = GLib.KeyFile()
    try:
        info.load_from_file("/.flatpak-info", GLib.KeyFileFlags.NONE)
        mine = "/.local/share/flatpak/" in info.get_string("Instance", "app-path")
    except GLib.Error:
        mine = False
    return f"flatpak install {'--user ' if mine else ''}./{file}"


def flatpak_installed() -> bool:
    """Is Din installed as a Flatpak (for this user or everyone)?"""
    exported = Path("exports") / "share" / "applications" / f"{APP_ID}.desktop"
    return any((base / exported).exists() for base in (_data_home() / "flatpak", Path("/var/lib/flatpak")))


def autostart_enabled(config) -> bool:
    if IN_FLATPAK:  # the portal can't be asked, so remember what was chosen
        return bool(config["autostart"])
    return AUTOSTART_PATH.exists()


def set_autostart(enabled: bool, config=None) -> None:
    """config: needed in a Flatpak, where the choice is remembered there."""
    if IN_FLATPAK:
        config["autostart"] = enabled
        request_background(enabled)
    elif enabled:
        _write_if_changed(AUTOSTART_PATH, _desktop_entry(background=True))
    else:
        AUTOSTART_PATH.unlink(missing_ok=True)


def request_background(autostart: bool) -> None:
    """In a Flatpak: ask to keep running without a window, and whether to start at login."""
    from .i18n import _

    options = {
        "reason": GLib.Variant("s", _("Din shows reminders while it’s closed")),
        "autostart": GLib.Variant("b", autostart),
        "commandline": GLib.Variant("as", ["din", f"--{waiting.BACKGROUND_OPTION}"]),
    }
    try:
        Gio.bus_get_sync(Gio.BusType.SESSION).call(
            *PORTAL,
            "org.freedesktop.portal.Background",
            "RequestBackground",
            GLib.Variant("(sa{sv})", ("", options)),
            None,
            Gio.DBusCallFlags.NONE,
            -1,
            None,
            None,
        )
    except GLib.Error:
        pass  # no portal: nothing to ask
