# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Desktop integration: the .desktop entry, app icon and start-at-login.

Run from the source folder or its AppImage, Din registers itself with the desktop.
Installed, the package provides all that; as a Flatpak, start-at-login goes through the
Background portal.
"""

from __future__ import annotations

import hashlib
import os
import re
import shlex
import sys
from collections.abc import Callable
from contextlib import suppress
from pathlib import Path
from shutil import which

from gi.repository import Gio, GLib

from . import APP_ID, APPIMAGE, COMMAND, PROFILE, VERSION, waiting
from .i18n import FOLDER

DEVEL = PROFILE == "development"
IN_FLATPAK = os.path.exists("/.flatpak-info")
PORTAL = ("org.freedesktop.portal.Desktop", "/org/freedesktop/portal/desktop")


def _config_home() -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")


def _data_home() -> Path:
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")


def _icons_home() -> Path:
    """The person's own icons, which come before a package's: outside a Flatpak's sandbox."""
    if IN_FLATPAK:
        return Path(os.environ.get("HOST_XDG_DATA_HOME") or Path.home() / ".local" / "share") / "icons"
    return _data_home() / "icons"


LAUNCHER_PATH = _data_home() / "applications" / f"{APP_ID}.desktop"
ICON_PATH = _icons_home() / "hicolor" / "scalable" / "apps" / f"{APP_ID}.svg"
SYMBOLIC_ICON_PATH = _data_home() / "icons" / "hicolor" / "symbolic" / "apps" / f"{APP_ID}-symbolic.svg"
AUTOSTART_PATH = _config_home() / "autostart" / f"{APP_ID}.desktop"
# Lets GNOME Shell start Din for searches when it isn't running.
DBUS_SERVICE_PATH = _data_home() / "dbus-1" / "services" / f"{APP_ID}.service"

PACKAGED = [Path(d) / "applications" / f"{APP_ID}.desktop" for d in ("/usr/share", "/usr/local/share")]

SIGNATURE = "<!-- Written by Din "
# Icons written before Din signed them, up to 2.0.1.
UNSIGNED = ("bd65478a0e205c20", "d7bc7c5d7b359a84", "7e5301f8488c5b90")


FLATPAK_UPDATED = Path("/app/.updated")  # there once a newer version is installed
QUICK_ADD_OPTION = "quick-add"


def watch_for_update(then: Callable[[], None]) -> Gio.FileMonitor | None:
    """Call then (once) if another version is installed while this one is open. Keep what
    it returns. An AppImage or the source folder isn't watched."""
    if IN_FLATPAK:
        path = FLATPAK_UPDATED
    elif COMMAND and not APPIMAGE:
        path = Path(__file__).with_name("__init__.py")
    else:
        return None
    monitor = Gio.File.new_for_path(str(path)).monitor_file(Gio.FileMonitorFlags.WATCH_MOVES, None)

    def changed(*_args) -> None:
        try:
            text = path.read_text()
        except OSError:  # it's being replaced, or Din was removed
            return
        if IN_FLATPAK or ("VERSION = " in text and f'VERSION = "{VERSION}"' not in text):
            monitor.cancel()
            then()

    monitor.connect("changed", changed)
    return monitor


def quick_add_command() -> str:
    """The command for a shortcut that opens quick add from any app."""
    if IN_FLATPAK:
        return f"flatpak run {APP_ID} --{QUICK_ADD_OPTION}"
    if APPIMAGE:
        return f"{shlex.quote(APPIMAGE)} --{QUICK_ADD_OPTION}"
    return f"{COMMAND or f'"{sys.executable}" -m din'} --{QUICK_ADD_OPTION}"


FROM_APPIMAGE = "# Written by Din's AppImage"


def _in_quotes(path: str) -> str:
    """A path as D-Bus services and launchers write it in Exec, whatever the person called
    the folder: quoted for the command, and again for the file it's in."""
    for sign in '\\"`$':
        path = path.replace(sign, "\\" + sign)
    return '"' + path.replace("\\", "\\\\") + '"'


UPDATER = f"/usr/libexec/{Path(COMMAND).name}-update"  # of the RPM and the deb (data/update.in)
PACKAGE_KIND = Path("/usr/lib/taara-din/package")  # says which of the two it is


def installed_as() -> str:
    """How this Din was installed: "flatpak", "appimage", "rpm", "deb", or "" (from its
    source, or by a distribution)."""
    if IN_FLATPAK:
        return "flatpak"
    if APPIMAGE:
        return "appimage"
    with suppress(OSError):
        if COMMAND and (kind := PACKAGE_KIND.read_text().strip()) in ("rpm", "deb"):
            return kind
    return ""


def can_update_itself() -> bool:
    kind = installed_as()
    if kind == "appimage":  # not one that was unpacked
        return Path(APPIMAGE).name != "AppRun" and os.access(Path(APPIMAGE).parent, os.W_OK)
    if kind in ("rpm", "deb"):  # an image-based system (Silverblue) has its own way
        tools = ("pkexec", {"rpm": "dnf", "deb": "apt-get"}[kind])
        return os.path.exists(UPDATER) and all(map(which, tools)) and not os.path.exists("/run/ostree-booted")
    return False


def version_on_disk() -> str:
    """Of the installed Din, which may be newer than this one."""
    found = re.search(
        r'^VERSION = "(.+)"$', Path(__file__).with_name("__init__.py").read_text(), re.MULTILINE
    )
    return found[1] if found else ""


def _desktop_entry(background: bool) -> str:
    # The project's own interpreter, so the entry works without `uv run`.
    command = COMMAND or f'"{sys.executable}" -m din'
    if APPIMAGE:
        command = _in_quotes(APPIMAGE).replace("%", "%%")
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
    if APPIMAGE:  # once the file is gone, desktops leave the launcher out
        lines[1:1] = [FROM_APPIMAGE, "TryExec=" + APPIMAGE.replace("\\", "\\\\")]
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
    """Was this entry written by a Din that ran from its source folder or its AppImage?"""
    try:
        text = path.read_text(errors="replace")
    except OSError:
        return False
    return " -m din" in text or f"\n{FROM_APPIMAGE}\n" in text


def _from_before(path: Path) -> bool:
    """Was this entry written by a package of Din up to 2.0.1? Its command was din, which
    in many distributions is another program."""
    try:
        return f"\nExec=/usr/bin/din --{waiting.BACKGROUND_OPTION}\n" in path.read_text(errors="replace")
    except OSError:
        return False


def _icon(look: str) -> str:
    """Din's icon in one of its looks (the app-icon setting)."""
    return FOLDER.joinpath("data/icon.svg" if look == "night" else f"data/looks/{look}.svg").read_text()


def icon_name(look: str) -> str:
    """The icon in Din's own windows."""
    return APP_ID if DEVEL and look == "night" else f"din-look-{look}"


def can_change_icon() -> bool:
    """A Flatpak needs to be allowed to write to the person's icons."""
    if not IN_FLATPAK:
        return True
    info = GLib.KeyFile()
    try:
        info.load_from_file("/.flatpak-info", GLib.KeyFileFlags.NONE)
        allowed = info.get_string_list("Context", "filesystems")
    except GLib.Error:
        return False
    return bool({"xdg-data/icons", "xdg-data/icons:create"}.intersection(allowed))


def _seal(svg: str) -> str:
    return hashlib.sha256(svg.encode()).hexdigest()[:16]


def _signed(svg: str) -> str:
    return f"{svg}{SIGNATURE}{_seal(svg)} -->\n"


def _sealed(look: str) -> str:
    """The icon as Din writes it: signed, so that Din knows it again, also in later versions."""
    return _signed(_icon(look))


def _is_theirs() -> bool:
    """Is there an icon the person made, or one of Din's that they changed?"""
    try:
        svg = ICON_PATH.read_text()
    except FileNotFoundError:
        return ICON_PATH.is_symlink()
    except (OSError, UnicodeDecodeError):
        return True
    if _seal(svg) in UNSIGNED:
        return False
    return svg != _signed(svg.partition(SIGNATURE)[0])


def _tell_desktop() -> None:
    """Din's own icon came or went: until it looks again, the desktop shows the old one, or
    nothing in its place."""
    with suppress(OSError):  # no such folder: then no icon of Din's was there either
        os.utime(ICON_PATH.parents[2])  # the desktop looks for new icons when this changed
    if IN_FLATPAK:
        return
    # GNOME does so within seconds when the launchers' folder changes, otherwise when it
    # next needs an icon.
    with suppress(OSError):
        LAUNCHER_PATH.parent.mkdir(parents=True, exist_ok=True)
        nudge = LAUNCHER_PATH.with_suffix(".new")
        nudge.touch()
        nudge.unlink()


def set_icon(look: str) -> bool:
    """Give Din this look in the list of apps. False if that can't be done."""
    if not can_change_icon() or _is_theirs():
        return False
    try:
        if look == "night" and (IN_FLATPAK or _installed()):
            ICON_PATH.unlink(missing_ok=True)  # the package has it
        else:
            ICON_PATH.parent.mkdir(parents=True, exist_ok=True)
            new = ICON_PATH.with_suffix(".new")
            new.write_text(_sealed(look))
            new.replace(ICON_PATH)
        _tell_desktop()
    except OSError as e:
        print(f"Din: couldn't change the icon: {e}", file=sys.stderr)
        return False
    return True


def install(look: str = "night") -> None:
    """Register Din with the desktop so it has a name and icon.

    GNOME Shell needs the .desktop file to display the app's notifications.
    """
    if IN_FLATPAK:
        _refresh_icon(look)
        return  # the Flatpak brings its own launcher, icons and D-Bus service
    if _installed():
        # The package has its own launcher. One left by running Din from the source folder
        # or its AppImage would open that copy from the app grid instead. (One the person
        # changed with a menu editor is theirs.)
        if _from_source(LAUNCHER_PATH):
            for path in (LAUNCHER_PATH, SYMBOLIC_ICON_PATH, *([] if _is_theirs() else [ICON_PATH])):
                path.unlink(missing_ok=True)
            _tell_desktop()
        if _from_source(DBUS_SERVICE_PATH):
            DBUS_SERVICE_PATH.unlink()
        if COMMAND and (_from_source(AUTOSTART_PATH) or _from_before(AUTOSTART_PATH)):
            set_autostart(True)
        _refresh_icon(look)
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
    if not _is_theirs():
        _write_if_changed(ICON_PATH, _sealed(look))
    _write_if_changed(SYMBOLIC_ICON_PATH, FOLDER.joinpath("data/icon-symbolic.svg").read_text())
    _write_if_changed(
        DBUS_SERVICE_PATH,
        f"[D-BUS Service]\n{f'{FROM_APPIMAGE}\n' if APPIMAGE else ''}Name={APP_ID}\n"
        f"Exec={_in_quotes(APPIMAGE) if APPIMAGE else f'"{sys.executable}" -m din'} --gapplication-service\n",
    )
    if AUTOSTART_PATH.exists():
        set_autostart(True)  # also refreshes the command if the interpreter moved


def _refresh_icon(look: str) -> None:
    """The look that was chosen, if this version of Din draws it differently or it's gone."""
    if (
        look != "night"
        and not _is_theirs()
        and not (ICON_PATH.exists() and ICON_PATH.read_text() == _sealed(look))
    ):
        set_icon(look)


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


def _installed() -> bool:
    """Is Din installed on this computer, by a package or as a Flatpak?"""
    return bool(COMMAND) or flatpak_installed() or bool(APPIMAGE and any(p.exists() for p in PACKAGED))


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
