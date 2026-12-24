# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Daily backups: complete, once a day, never the last one lost, and safe to restore."""

import os
from datetime import datetime, timedelta

import pytest

from din.model.backups import Backups

NOW = datetime(2026, 11, 25, 9)
CAL = "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nX-WR-CALNAME:{}\r\nEND:VCALENDAR\r\n"


@pytest.fixture
def store(tmp_path):
    (tmp_path / "calendars").mkdir()
    write(tmp_path, "home", "Home")
    write(tmp_path, "work", "Work")
    return tmp_path


def write(root, name, title):
    # A new file in its place, as Din's own saves do.
    path = root / "calendars" / f"{name}.ics"
    path.unlink(missing_ok=True)
    path.write_bytes(CAL.format(title).encode())


def backups(root) -> Backups:
    return Backups(root / "calendars", root / "backups")


def fine(_path):
    pass


def test_once_a_day_and_counted(store):
    b = backups(store)
    assert b.due(NOW) and b.list() == []
    b.make(NOW)
    assert not b.due(NOW + timedelta(hours=14)) and b.due(NOW + timedelta(hours=15))
    [found] = b.list()
    assert (found.at, found.calendars, found.task_lists) == (NOW, 2, 0)
    assert found.path.stat().st_mode & 0o777 == 0o700


def test_unchanged_files_are_kept_once(store):
    b = backups(store)
    first = b.make(NOW)
    write(store, "work", "Work 2")
    second = b.make(NOW + timedelta(days=1))
    assert os.path.samefile(first / "home.ics", second / "home.ics")
    assert "Work 2" in (second / "work.ics").read_text() and "Work 2" not in (first / "work.ics").read_text()
    # Never linked to the calendar itself: another program may write into that file.
    assert not os.path.samefile(second / "home.ics", store / "calendars" / "home.ics")


def test_old_ones_go_but_never_the_newest(store):
    b = backups(store)
    for days in (0, 10, 50):
        b.make(NOW + timedelta(days=days))
    (b.folder / "mine").mkdir()  # not named by Din
    b.purge(30, NOW + timedelta(days=51))
    assert [x.at.day for x in b.list()] == [(NOW + timedelta(days=50)).day]
    b.purge(30, NOW + timedelta(days=500))
    assert len(b.list()) == 1 and (b.folder / "mine").exists()


def test_restoring_backs_up_first_and_keeps_newer_calendars(store):
    b = backups(store)
    old = b.make(NOW)
    write(store, "work", "Changed")
    (store / "calendars" / "home.ics").unlink()
    write(store, "new", "New")
    assert b.restore(old, fine) == ["home.ics", "work.ics"]
    assert (store / "calendars" / "home.ics").exists() and (store / "calendars" / "new.ics").exists()
    assert "Changed" not in (store / "calendars" / "work.ics").read_text()
    b.restore(b.list()[0].path, fine)  # and back again
    assert "Changed" in (store / "calendars" / "work.ics").read_text()


def test_a_damaged_backup_changes_nothing(store):
    b = backups(store)
    old = b.make(NOW)
    (old / "work.ics").write_text("nonsense")
    write(store, "home", "Changed")

    def readable(path):
        if "VCALENDAR" not in path.read_text():
            raise OSError("bad")

    with pytest.raises(OSError):
        b.restore(old, readable)
    assert "Changed" in (store / "calendars" / "home.ics").read_text() and len(b.list()) == 1


def test_half_a_backup_isnt_one(store, monkeypatch):
    b = backups(store)
    monkeypatch.setattr("shutil.copyfile", lambda *_a: (_ for _ in ()).throw(OSError("disk full")))
    with pytest.raises(OSError):
        b.make(NOW)
    assert b.list() == [] and list(b.folder.iterdir()) == []


def test_nothing_to_back_up(tmp_path):
    assert backups(tmp_path).make(NOW) is None and backups(tmp_path).list() == []
