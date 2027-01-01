# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Tasks in the window, and the buttons on the notifications about them."""

import json
from datetime import date, datetime, timedelta

import pytest

import din.application  # noqa: F401  (loads the UI files)
from din.model.models import Task

from gi.repository import Gio, GLib  # isort: skip

TODAY = date.today()


def the_task(din):
    [task] = din.backend.tasks()
    return task


@pytest.fixture
def milk(din):
    din.window.add_task("Buy milk tomorrow")
    din.settle()
    assert the_task(din).title == "Buy milk" and the_task(din).due == TODAY + timedelta(days=1)
    return the_task(din)


def test_done_and_undone(din, milk):
    din.window.toggle_task(milk, True)
    din.settle()
    assert the_task(din).done
    din.says("“Buy milk” done")
    din.press("_Undo")
    assert not the_task(din).done


def test_one_that_repeats_is_due_again(din):
    plants = Task("Water plants", TODAY, rrule="FREQ=DAILY")
    din.window.create_task(din.window.default_task_list(), plants)
    din.settle()
    din.window.toggle_task(the_task(din), True)
    din.settle()
    assert not the_task(din).done and the_task(din).due_date == TODAY + timedelta(days=1)
    din.says("“Water plants” done. Due again: Tomorrow")


def test_dragged_to_another_day_and_deleted(din, milk):
    din.window.move_task(milk, TODAY + timedelta(days=3))
    din.settle()
    assert the_task(din).due == TODAY + timedelta(days=3)
    din.window.delete_task(the_task(din))
    din.settle()
    assert din.backend.tasks() == []
    entry = din.window.trash.shown()[0]
    din.window.deleted.restore(entry, "Buy milk")
    din.settle()
    assert the_task(din).due == TODAY + timedelta(days=3)


def test_time_set_aside(din, milk):
    start = datetime.combine(TODAY + timedelta(days=1), datetime.min.time().replace(hour=9))
    din.window.set_aside(milk, start, start + timedelta(minutes=30))
    din.settle()
    assert din.shown() == [("Buy milk", start)] and not the_task(din).done


def test_mark_as_done_in_a_notification(din, milk):
    din.do("finish-task", GLib.Variant("s", f"{milk.list}\x1f{milk.uid}"))
    din.wait(lambda: the_task(din).done)


def test_snooze_in_a_notification(din):
    before = din.app.config["snoozed"] or []
    item = {"title": "Lunch", "body": "Now", "day": TODAY.isoformat(), "id": "event-1"}
    din.do("snooze", GLib.Variant("s", json.dumps(item)))
    [later] = [s for s in din.app.config["snoozed"] if s not in before]
    din.app.config["snoozed"] = before
    minutes = (datetime.fromisoformat(later["at"]) - datetime.now()).total_seconds() / 60
    assert later["title"] == "Lunch" and abs(minutes - din.app.config["snooze-minutes"]) < 1


def test_a_notification_opens_its_day(din):
    day = TODAY + timedelta(days=70)
    din.do("show-date", GLib.Variant("s", day.isoformat()))
    din.settle()
    assert din.window.current == day


def test_join_opens_only_web_links(din, monkeypatch):
    opened = []
    monkeypatch.setattr(Gio.AppInfo, "launch_default_for_uri", lambda uri, _context: opened.append(uri))
    for uri in ("https://meet.example.org/a", "file:///etc/passwd", "javascript:alert(1)", ""):
        din.do("join", GLib.Variant("s", uri))
    assert opened == ["https://meet.example.org/a"]


def steps(din) -> list[str]:
    return [step.title for step in the_task(din).steps]


@pytest.fixture
def trip(din):
    task = Task("Trip", TODAY, steps=[Task("Pack"), Task("Book")])
    din.window.create_task(din.window.default_task_list(), task)
    din.settle()
    assert steps(din) == ["Pack", "Book"]
    return the_task(din)


def test_undoing_a_delete_brings_the_steps_back(din, trip):
    din.window.delete_task(trip)
    din.settle()
    assert din.backend.tasks() == [] and din.titles() == []
    din.press("_Undo")
    assert steps(din) == ["Pack", "Book"]
    din.do("redo")
    din.settle()
    assert din.titles() == []


@pytest.fixture
def untitled(din):
    """A task and a step without titles, from another app."""
    tasks = din.backend.task_lists[din.window.default_task_list()]
    text = "".join(
        f"BEGIN:VTODO\nUID:{uid}\nDESCRIPTION:Notes of {uid}\n{more}END:VTODO\n"
        for uid, more in (("one", ""), ("step", "RELATED-TO:one\n"))
    )
    tasks.path.write_text(tasks.path.read_text().replace("END:VCALENDAR", text + "END:VCALENDAR"))
    din.wait(lambda: len(tasks.items) == 2)
    din.settle()
    return the_task(din)


def notes(din) -> list[str]:
    task = the_task(din)
    return [task.notes, *(step.notes for step in task.steps)]


def test_a_task_without_a_title_is_kept(din, untitled):
    both = ["Notes of one", "Notes of step"]
    din.window.toggle_task(untitled, True)
    din.settle()
    assert the_task(din).done and notes(din) == both
    din.window.move_task(the_task(din), TODAY + timedelta(days=2))
    din.settle()
    assert the_task(din).due == TODAY + timedelta(days=2) and notes(din) == both
    din.window.edit_task(the_task(din))
    form = din.window.get_visible_dialog()
    form.title_row.set_text("Named")
    form._new_step()  # left empty: it isn't added
    form._save()
    din.settle()
    assert the_task(din).title == "Named" and notes(din) == both
