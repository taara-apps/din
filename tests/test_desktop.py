# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Din's launcher and start-at-login entry, run from its source and installed."""

import time

import pytest

from din import desktop


@pytest.fixture
def home(tmp_path, monkeypatch):
    for name in ("LAUNCHER_PATH", "ICON_PATH", "SYMBOLIC_ICON_PATH", "AUTOSTART_PATH", "DBUS_SERVICE_PATH"):
        monkeypatch.setattr(desktop, name, tmp_path / name)
    monkeypatch.setattr(desktop, "IN_FLATPAK", False)
    monkeypatch.setattr(desktop, "flatpak_installed", lambda: False)
    monkeypatch.setattr(desktop, "PACKAGED", [])  # also with a package of Din on this computer
    monkeypatch.setattr(desktop.Gio.Subprocess, "new", lambda *_: None)
    return tmp_path


def test_from_source_registers_itself(home):
    desktop.install()
    assert "-m din %U" in desktop.LAUNCHER_PATH.read_text()
    assert "--gapplication-service" in desktop.DBUS_SERVICE_PATH.read_text()
    assert not desktop.AUTOSTART_PATH.exists()


def test_installed_leaves_the_launcher_to_the_package(home, monkeypatch):
    desktop.install()
    desktop.set_autostart(True)
    monkeypatch.setattr(desktop, "COMMAND", "/usr/bin/taara-din")
    desktop.install()
    assert [p.name for p in home.iterdir()] == ["AUTOSTART_PATH"]
    assert "\nExec=/usr/bin/taara-din --background\n" in desktop.AUTOSTART_PATH.read_text()


def test_start_at_login_follows_the_new_command(home, monkeypatch):
    """Up to 2.0.1 it was din: now nothing, or somebody else's synthesizer."""
    monkeypatch.setattr(desktop, "COMMAND", "/usr/bin/din")
    desktop.set_autostart(True)
    monkeypatch.setattr(desktop, "COMMAND", "/usr/bin/taara-din")
    desktop.install()
    assert "\nExec=/usr/bin/taara-din --background\n" in desktop.AUTOSTART_PATH.read_text()


def test_installed_does_not_start_at_login_unasked(home, monkeypatch):
    monkeypatch.setattr(desktop, "COMMAND", "/usr/bin/taara-din")
    desktop.install()
    assert not list(home.iterdir())


def test_installed_keeps_entries_the_person_changed(home, monkeypatch):
    theirs = "[Desktop Entry]\nName=My calendar\nExec=env GTK_THEME=x din %U\n"
    for path in (desktop.LAUNCHER_PATH, desktop.AUTOSTART_PATH, desktop.ICON_PATH):
        path.write_text(theirs)
    monkeypatch.setattr(desktop, "COMMAND", "/usr/bin/taara-din")
    desktop.install()
    assert all(p.read_text() == theirs for p in home.iterdir()) and len(list(home.iterdir())) == 3


def test_the_chosen_icon_stays_when_din_starts_again(home, monkeypatch):
    desktop.install("glow")
    assert "Glow set" in desktop.ICON_PATH.read_text()
    assert desktop.set_icon("night") and "Night set" in desktop.ICON_PATH.read_text()  # there's no other
    monkeypatch.setattr(desktop, "COMMAND", "/usr/bin/taara-din")
    desktop.install("print")  # also takes away what the source copy left
    assert [p.name for p in home.iterdir()] == ["ICON_PATH"]
    assert "Print set" in desktop.ICON_PATH.read_text()
    assert desktop.set_icon("night") and not list(home.iterdir())  # the package has it


@pytest.mark.parametrize("command", ["", "/usr/bin/taara-din"])
@pytest.mark.parametrize(
    "icon",
    [
        "<svg/>",
        desktop._icon("night") + "<!-- mine -->",
        desktop._sealed("kde")[1:],
        desktop._sealed("kde") + "<!-- mine -->",
    ],
)
def test_an_icon_the_person_made_is_theirs(home, monkeypatch, command, icon):
    desktop.install()  # what the source copy left is taken away, but not this
    desktop.ICON_PATH.write_text(icon)
    monkeypatch.setattr(desktop, "COMMAND", command)
    for look in ("kde", "night"):
        desktop.install(look)
        assert not desktop.set_icon(look) and desktop.ICON_PATH.read_text() == icon


def test_an_icon_older_versions_wrote_is_replaced(home, monkeypatch):
    old = "<svg><!-- an icon from before they were signed --></svg>"
    monkeypatch.setattr(desktop, "UNSIGNED", {desktop._seal(old)})
    desktop.ICON_PATH.write_text(old)
    desktop.install("glow")
    assert "Glow set" in desktop.ICON_PATH.read_text()


def test_an_icon_that_cant_be_written_is_no_disaster(home, monkeypatch):
    monkeypatch.setattr(desktop, "COMMAND", "/usr/bin/taara-din")
    (home / "file").touch()
    monkeypatch.setattr(desktop, "ICON_PATH", home / "file" / "apps" / "icon.svg")
    assert not desktop.set_icon("kde")
    desktop.install("kde")


def test_a_flatpak_changes_its_icon_only_when_allowed(home, monkeypatch):
    monkeypatch.setattr(desktop, "IN_FLATPAK", True)
    monkeypatch.setattr(desktop, "can_change_icon", lambda: False)
    desktop.install("kde")
    assert not desktop.set_icon("kde") and not list(home.iterdir())
    monkeypatch.setattr(desktop, "can_change_icon", lambda: True)
    desktop.install("kde")
    assert [p.name for p in home.iterdir()] == ["ICON_PATH"]


@pytest.mark.parametrize(
    ("where", "command"),
    [
        ("/home/me/.local/share/flatpak/app/x", "flatpak install --user ./din-9.flatpak"),
        ("/var/lib/flatpak/app/x", "flatpak install ./din-9.flatpak"),
    ],
)
def test_an_update_goes_where_din_is(tmp_path, monkeypatch, where, command):
    info = tmp_path / "info"
    info.write_text(f"[Instance]\napp-path={where}\n")
    load = desktop.GLib.KeyFile.load_from_file
    monkeypatch.setattr(desktop.GLib.KeyFile, "load_from_file", lambda self, _p, f: load(self, str(info), f))
    assert desktop.flatpak_install_command("din-9.flatpak") == command


def test_the_command_for_a_quick_add_shortcut(monkeypatch):
    monkeypatch.setattr(desktop, "IN_FLATPAK", True)
    assert desktop.quick_add_command() == f"flatpak run {desktop.APP_ID} --quick-add"
    monkeypatch.setattr(desktop, "IN_FLATPAK", False)
    monkeypatch.setattr(desktop, "COMMAND", "/usr/bin/taara-din")
    assert desktop.quick_add_command() == "/usr/bin/taara-din --quick-add"


def test_from_an_appimage_it_registers_itself(home, monkeypatch):
    """Whatever the folder is called, the desktop and D-Bus have to find the file in it."""
    file = home / 'My "apps" 100% $HOME \\o' / "din.AppImage"
    file.parent.mkdir()
    file.write_text("#!/bin/sh\n")
    file.chmod(0o755)
    monkeypatch.setattr(desktop, "APPIMAGE", str(file))
    desktop.install()
    desktop.set_autostart(True)
    for path in (desktop.LAUNCHER_PATH, desktop.AUTOSTART_PATH):
        entry = desktop.GLib.KeyFile()
        entry.load_from_file(str(path), 0)
        assert entry.get_string("Desktop Entry", "TryExec") == str(file)
        started = entry.get_string("Desktop Entry", "Exec").replace("%%", "%")
        assert desktop.GLib.shell_parse_argv(started)[1][0] == str(file)
    assert started.endswith(" --background")
    service = desktop.GLib.KeyFile()
    service.load_from_file(str(desktop.DBUS_SERVICE_PATH), 0)
    command = desktop.GLib.shell_parse_argv(service.get_string("D-BUS Service", "Exec"))[1]
    assert command == [str(file), "--gapplication-service"]
    assert desktop.GLib.shell_parse_argv(desktop.quick_add_command())[1] == [str(file), "--quick-add"]


def test_a_package_replaces_the_appimage(home, monkeypatch):
    monkeypatch.setattr(desktop, "APPIMAGE", "/home/me/din.AppImage")
    desktop.install()
    desktop.set_autostart(True)
    monkeypatch.setattr(desktop, "APPIMAGE", "")
    monkeypatch.setattr(desktop, "COMMAND", "/usr/bin/taara-din")
    desktop.install()
    assert [p.name for p in home.iterdir()] == ["AUTOSTART_PATH"]
    assert "\nExec=/usr/bin/taara-din --background\n" in desktop.AUTOSTART_PATH.read_text()
    assert "AppImage" not in desktop.AUTOSTART_PATH.read_text()


def test_the_desktop_looks_again_when_dins_icon_goes(home, monkeypatch):
    """GNOME showed nothing in its place until the next login."""
    told = []
    monkeypatch.setattr(desktop, "_tell_desktop", lambda: told.append(1))
    monkeypatch.setattr(desktop, "APPIMAGE", "/home/me/din.AppImage")
    desktop.install()
    assert not told
    monkeypatch.setattr(desktop, "flatpak_installed", lambda: True)
    desktop.install()
    assert told and not desktop.ICON_PATH.exists()
    desktop.install()
    assert len(told) == 1  # nothing left to tell


def test_an_old_launcher_without_an_icon_is_no_disaster(home, monkeypatch):
    """Din didn't open: the folder the desktop's icons are in wasn't there."""
    icon = home / "icons" / "hicolor" / "scalable" / "apps" / "din.svg"
    monkeypatch.setattr(desktop, "ICON_PATH", icon)
    desktop.LAUNCHER_PATH.write_text("[Desktop Entry]\nExec=/gone/python -m din\n")
    monkeypatch.setattr(desktop, "COMMAND", "/usr/bin/taara-din")
    desktop.install()
    assert not desktop.LAUNCHER_PATH.exists()


def test_it_notices_an_update(tmp_path, monkeypatch):
    """The package's files are replaced while Din is open."""
    installed = tmp_path / "__init__.py"
    installed.write_text('VERSION = "1.0"')
    monkeypatch.setattr(desktop, "__file__", str(tmp_path / "desktop.py"))
    monkeypatch.setattr(desktop, "VERSION", "1.0")
    monkeypatch.setattr(desktop, "IN_FLATPAK", False)
    monkeypatch.setattr(desktop, "COMMAND", "/usr/bin/taara-din")
    told = []
    watch = desktop.watch_for_update(lambda: told.append(True))
    context = desktop.GLib.MainContext.default()

    def install(text):
        (tmp_path / "new").write_text(text)
        (tmp_path / "new").rename(installed)
        until = time.monotonic() + 3
        while not told and time.monotonic() < until:
            context.iteration(False)
            time.sleep(0.01)

    install('VERSION = "1.0"')  # the same version again
    assert not told
    install('VERSION = "1.1"')
    assert told == [True] and watch.is_cancelled()
    monkeypatch.setattr(desktop, "COMMAND", "")  # from the source folder
    assert desktop.watch_for_update(lambda: None) is None


@pytest.fixture
def installed(tmp_path, monkeypatch):
    """As a package puts Din on the computer."""
    kind, updater = tmp_path / "package", tmp_path / "din-update"
    updater.touch()
    monkeypatch.setattr(desktop, "IN_FLATPAK", False)
    monkeypatch.setattr(desktop, "APPIMAGE", "")
    monkeypatch.setattr(desktop, "COMMAND", "/usr/bin/taara-din")
    monkeypatch.setattr(desktop, "PACKAGE_KIND", kind)
    monkeypatch.setattr(desktop, "UPDATER", str(updater))
    monkeypatch.setattr(desktop, "which", lambda _name: "/usr/bin/pkexec")
    exists = desktop.os.path.exists
    monkeypatch.setattr(desktop.os.path, "exists", lambda p: p != "/run/ostree-booted" and exists(p))
    return kind


@pytest.mark.parametrize("kind", ["rpm", "deb"])
def test_a_package_can_update_itself(installed, monkeypatch, kind):
    installed.write_text(f"{kind}\n")
    assert desktop.installed_as() == kind and desktop.can_update_itself()
    tool = {"rpm": "dnf", "deb": "apt-get"}[kind]
    for missing in ("pkexec", tool):  # openSUSE has no dnf
        monkeypatch.setattr(desktop, "which", lambda name, missing=missing: None if name == missing else name)
        assert not desktop.can_update_itself()


def test_an_image_based_system_updates_din_itself(installed, monkeypatch):
    installed.write_text("rpm")
    monkeypatch.setattr(desktop.os.path, "exists", lambda _p: True)
    assert not desktop.can_update_itself()


@pytest.mark.parametrize("text", [None, "", "snap"])
def test_a_distributions_din_does_not_update_itself(installed, text):
    if text is not None:
        installed.write_text(text)
    assert desktop.installed_as() == "" and not desktop.can_update_itself()


def test_an_appimage_can_update_itself_where_it_may_write(installed, tmp_path, monkeypatch):
    monkeypatch.setattr(desktop, "APPIMAGE", str(tmp_path / "Din.AppImage"))
    assert desktop.installed_as() == "appimage" and desktop.can_update_itself()
    monkeypatch.setattr(desktop, "APPIMAGE", str(tmp_path / "AppRun"))  # unpacked
    assert not desktop.can_update_itself()
    monkeypatch.setattr(desktop, "APPIMAGE", "/proc/Din.AppImage")
    assert not desktop.can_update_itself()


def test_a_flatpak_does_not_update_itself(installed, monkeypatch):
    monkeypatch.setattr(desktop, "IN_FLATPAK", True)
    assert desktop.installed_as() == "flatpak" and not desktop.can_update_itself()


def test_the_version_on_disk():
    from din import VERSION

    assert desktop.version_on_disk() == VERSION
