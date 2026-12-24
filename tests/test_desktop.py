# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Din's launcher and start-at-login entry, run from its source and installed."""

import pytest

from din import desktop


@pytest.fixture
def home(tmp_path, monkeypatch):
    for name in ("LAUNCHER_PATH", "ICON_PATH", "SYMBOLIC_ICON_PATH", "AUTOSTART_PATH", "DBUS_SERVICE_PATH"):
        monkeypatch.setattr(desktop, name, tmp_path / name)
    monkeypatch.setattr(desktop, "IN_FLATPAK", False)
    monkeypatch.setattr(desktop, "flatpak_installed", lambda: False)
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
    monkeypatch.setattr(desktop, "COMMAND", "/usr/bin/din")
    desktop.install()
    assert [p.name for p in home.iterdir()] == ["AUTOSTART_PATH"]
    assert "\nExec=/usr/bin/din --background\n" in desktop.AUTOSTART_PATH.read_text()


def test_installed_does_not_start_at_login_unasked(home, monkeypatch):
    monkeypatch.setattr(desktop, "COMMAND", "/usr/bin/din")
    desktop.install()
    assert not list(home.iterdir())


def test_installed_keeps_entries_the_person_changed(home, monkeypatch):
    theirs = "[Desktop Entry]\nName=My calendar\nExec=env GTK_THEME=x din %U\n"
    for path in (desktop.LAUNCHER_PATH, desktop.AUTOSTART_PATH, desktop.ICON_PATH):
        path.write_text(theirs)
    monkeypatch.setattr(desktop, "COMMAND", "/usr/bin/din")
    desktop.install()
    assert all(p.read_text() == theirs for p in home.iterdir()) and len(list(home.iterdir())) == 3
