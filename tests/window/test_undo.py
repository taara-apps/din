# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Undo: of quick changes, and when something else has changed the event since."""

from datetime import datetime, timedelta

import pytest

import din.application  # noqa: F401  (loads the UI files)
from din.model.eds import InBothError

from gi.repository import Gtk  # isort: skip


def message(din) -> str:
    label = din.find(din.window.toasts, Gtk.Label, lambda w: "it has changed" in w.get_label())
    return label.get_label() if label else ""


def change_elsewhere(din, old: str, new: str) -> None:
    """Another program writes to the calendar's file."""
    [file] = [f for f in din.folder.glob("*.ics") if old in f.read_text()]
    file.write_text(file.read_text().replace(old, new))
    din.wait(lambda: any(new in title for title in din.titles()))
    din.settle()


@pytest.fixture
def lunch(din):
    din.window.quick_add.entry.set_text("Lunch tomorrow 1pm")
    din.window.quick_add._add()
    din.settle()
    [occ] = din.backend.search("Lunch", datetime.now(), 5)
    din.window._save_occurrence(occ, occ.event.clone(title="Lunch with Sam"), "change")
    din.settle()
    assert din.titles() == ["Lunch with Sam"]


def test_undo_and_redo_as_usual(din, lunch):
    for action, titles in (
        ("undo", ["Lunch"]),
        ("undo", []),
        ("redo", ["Lunch"]),
        ("redo", ["Lunch with Sam"]),
    ):
        din.do(action)
        din.settle()
        assert din.titles() == titles and not message(din)


def test_a_newer_change_stays_unless_asked(din, lunch):
    change_elsewhere(din, "Lunch with Sam", "Lunch with Sam and Kim")
    din.do("undo")
    din.settle()
    assert din.titles() == ["Lunch with Sam and Kim"] and message(din).startswith("Not undone")
    din.press("_Undo Anyway")
    assert din.titles() == ["Lunch"]
    din.do("redo")  # and it isn't lost
    din.settle()
    assert din.titles() == ["Lunch with Sam and Kim"]


def test_quick_drags_and_undos_dont_wait_for_each_other(din):
    ten = datetime.now().replace(hour=10, minute=0, second=0, microsecond=0) + timedelta(days=1)
    hour = timedelta(hours=1)
    din.window.stack.set_visible_child_name("agenda")
    din.do("today")
    din.add("Lunch", ten)
    din.pick("Lunch")

    def where() -> list[datetime]:
        """As the view shows it, saved or not."""
        return [o.start for o in din.window.view()._occs]

    for n in (2, 4):  # the second one before the first is saved
        [occ] = din.window.selection
        din.window.apply_changes([(occ, ten + n * hour, ten + (n + 1) * hour)])
        assert where() == [ten + n * hour] and din.window.selection[0].start == ten + n * hour
    din.settle()
    assert where() == [ten + 4 * hour] and din.shown() == [("Lunch", ten + 4 * hour)]
    din.do("undo")
    din.do("undo")  # the first one isn't done yet
    din.settle()
    assert where() == [ten] and din.shown() == [("Lunch", ten)] and din.window.selection == []


def test_an_event_that_may_be_in_both_calendars_can_be_put_back(din, other):
    ten = datetime.now().replace(hour=10, minute=0, second=0, microsecond=0) + timedelta(days=1)
    din.add("Lunch", ten)
    [occ] = din.pick("Lunch")

    def half_done(*_args):
        def operation():
            comp = occ.event.clone(calendar=other)
            comp.uid = occ.event.uid
            din.backend.plan_create(other, comp)()
            raise InBothError("The server doesn't answer")

        return operation

    din.backend.plan_save, usual = half_done, din.backend.plan_save
    try:
        din.window._save_occurrence(occ, occ.event.clone(calendar=other), "change")
        din.settle()
    finally:
        din.backend.plan_save = usual
    din.says("It may be in both calendars now: the server didn’t answer")
    assert din.titles() == ["Lunch", "Lunch"]
    din.press("_Undo")
    assert din.titles() == ["Lunch"] and din.pick("Lunch")[0].event.calendar == occ.event.calendar


def test_only_one_question_about_undoing_and_only_while_it_makes_sense(din, lunch):
    change_elsewhere(din, "Lunch with Sam", "Lunch with Sam and Kim")
    for _n in range(3):
        din.do("undo")
        din.settle()
    assert len(din.window._staying) == 1
    din.add("Dinner", datetime.now() + timedelta(days=2))  # Undo is about this one now
    din.pause(0.5)
    assert not din.window._staying and not message(din)
