# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Calendar files opened in the window."""

from datetime import datetime

import pytest

import din.application  # noqa: F401  (loads the UI files)

from gi.repository import Adw, Gio, Gtk  # isort: skip

DAY = datetime.now().strftime("%Y%m%d")


def event(uid: str, title: str) -> str:
    return f"BEGIN:VEVENT\nUID:{uid}\nDTSTART:{DAY}T100000\nDTEND:{DAY}T110000\nSUMMARY:{title}\nEND:VEVENT\n"


@pytest.fixture
def open_file(din, tmp_path):
    def opened(*events: str, name: str = "some.ics") -> Adw.Dialog:
        path = tmp_path / name
        path.write_text(f"BEGIN:VCALENDAR\nVERSION:2.0\nPRODID:-//T//EN\n{''.join(events)}END:VCALENDAR\n")
        din.window.open_files([Gio.File.new_for_path(str(path))])
        din.wait(din.window.get_visible_dialog)
        din.settle()
        return din.window.get_visible_dialog()

    return opened


def add(din, dialog) -> None:
    button = din.find(dialog, Gtk.Button, lambda b: b.has_css_class("suggested-action"))
    button.emit("clicked")
    din.settle()


def test_added_then_updated_then_undone(din, open_file):
    add(din, open_file(event("a", "Lunch"), event("b", "Dinner")))
    assert din.titles() == ["Dinner", "Lunch"]
    add(din, open_file(event("a", "Late lunch"), event("b", "Dinner")))
    assert din.titles() == ["Dinner", "Late lunch"]
    din.press("_Undo")
    assert din.titles() == ["Dinner", "Lunch"]
    din.do("undo")
    din.settle()
    assert din.titles() == []


def test_the_next_file_is_offered_when_one_cant_be_added(din, full_disk, tmp_path):
    files = [tmp_path / "one.ics", tmp_path / "two.ics"]
    for file in files:
        file.write_text(f"BEGIN:VCALENDAR\nVERSION:2.0\n{event(file.stem, file.stem)}END:VCALENDAR\n")
    din.window.open_files([Gio.File.new_for_path(str(file)) for file in files])
    din.wait(din.window.get_visible_dialog)
    first = din.window.get_visible_dialog()
    add(din, first)
    din.says("Couldn’t import the events")
    din.wait(lambda: din.window.get_visible_dialog() not in (None, first))
    full_disk()
    add(din, din.window.get_visible_dialog())
    assert din.titles() == ["two"]


def test_a_file_without_events_says_so(din, open_file):
    dialog = open_file()
    assert isinstance(dialog, Adw.AlertDialog) and "no events" in dialog.get_body()
    assert din.titles() == []


def test_a_damaged_file_is_read_again_once_repaired(din, other):
    """Read-only meanwhile, and the banner says so."""
    window, cal = din.window, din.backend.calendar(other)
    din.add("Lunch", datetime.now(), calendar=other)
    good = cal.path.read_text()
    cal.path.write_text(good[: len(good) // 2])
    din.wait(lambda: din.backend.calendar(other).error)
    assert din.backend.calendar(other).readonly and window.banner.get_revealed()
    assert "Work" in window.banner.get_title()
    assert cal.path.read_text() == good[: len(good) // 2]  # never written to
    cal.path.write_text(good.replace("Lunch", "Late lunch"))
    din.wait(lambda: not din.backend.calendar(other).error)
    din.settle()
    assert not window.banner.get_revealed() and din.titles() == ["Late lunch"]
    din.add("Dinner", datetime.now(), calendar=other)
    assert din.titles() == ["Dinner", "Late lunch"] and "Dinner" in cal.path.read_text()


def test_a_task_list_that_was_damaged_from_the_start(din):
    """What's in it isn't known until it can be read."""
    path = din.folder / "chores.ics"
    path.write_text("BEGIN:VCAL")
    din.wait(lambda: (cal := din.backend.calendar("chores")) and cal.error)
    task = "BEGIN:VTODO\nUID:a\nSUMMARY:Sweep\nEND:VTODO\n"
    path.write_text(f"BEGIN:VCALENDAR\nVERSION:2.0\nX-DIN-KIND:TASKS\n{task}END:VCALENDAR\n")
    din.wait(lambda: "chores" in din.backend.task_lists)
    din.settle()
    assert "chores" not in din.backend.calendars and din.titles() == ["Sweep"]
    good = path.read_text()
    path.write_text(good[:40])
    din.wait(lambda: din.window.banner.get_revealed())
    assert "chores" in din.window.banner.get_title()
    path.write_text(good)
    din.wait(lambda: not din.window.banner.get_revealed())
    path.unlink()
    din.wait(lambda: "chores" not in din.backend.task_lists)
