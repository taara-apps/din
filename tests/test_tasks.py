# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Tasks with steps, priority, repeats and reminders: in the file, and when done."""

from dataclasses import replace
from datetime import date, datetime

import gi
import pytest

gi.require_version("ICalGLib", "3.0")
from gi.repository import ICalGLib as I

from din.model import ical
from din.model.models import Task
from din.model.tasks import finish, numbered, with_steps

DAY = date(2026, 11, 25)  # a Wednesday


def stored(task, base=None):
    text = ical.component_from_task(task, base).as_ical_string()
    return ical.task_from_component(I.Component.new_from_string(text), ical.builtin_zone), text


@pytest.mark.parametrize("due", [DAY, datetime(2026, 11, 25, 17)])
def test_everything_is_kept_in_the_file(due):
    task = Task("Flights", due=due, priority=1, rrule="FREQ=YEARLY", reminder=10, parent="p", order=3)
    back, text = stored(task)
    for name in ("due", "priority", "rrule", "reminder", "parent", "order"):
        assert getattr(back, name) == getattr(task, name), name
    assert "RELATED=END" in text and text.count("BEGIN:VALARM") == 1 and "DTSTART" in text
    again, text = stored(replace(back, rrule="", reminder=None, priority=0, parent=None), back.raw)
    assert (again.rrule, again.reminder, again.priority, again.parent) == ("", None, 0, None)
    assert not any(word in text for word in ("VALARM", "RRULE", "DTSTART", "PRIORITY", "RELATED-TO"))


def test_what_other_apps_stored_stays():
    comp = I.Component.new_from_string(
        "BEGIN:VTODO\r\nUID:x\r\nSUMMARY:Rent\r\nDTSTART;VALUE=DATE:20261120\r\nDUE;VALUE=DATE:20261125\r\n"
        "RELATED-TO;RELTYPE=SIBLING:other\r\nX-OTHER:1\r\nPRIORITY:3\r\n"
        "BEGIN:VALARM\r\nACTION:AUDIO\r\nTRIGGER;VALUE=DATE-TIME:20261124T090000Z\r\nEND:VALARM\r\n"
        "END:VTODO\r\n"
    )
    task = ical.task_from_component(comp, ical.builtin_zone)
    assert (task.parent, task.priority, task.reminder) == (None, 3, None)
    _back, text = stored(replace(task, due=date(2026, 12, 25), reminder=0, parent="p"), comp)
    assert "DTSTART;VALUE=DATE:20261220" in text  # its own start moved along
    for kept in ("RELTYPE=SIBLING:other", "X-OTHER:1", "ACTION:AUDIO", "PRIORITY:3"):
        assert kept in text


@pytest.mark.parametrize(
    ("rule", "due", "today", "then"),
    [
        ("FREQ=DAILY", DAY, DAY, date(2026, 11, 26)),
        ("FREQ=DAILY", date(2026, 11, 20), DAY, DAY),  # days missed aren't caught up on
        ("FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR", date(2026, 11, 27), DAY, date(2026, 11, 30)),
        ("FREQ=WEEKLY;INTERVAL=2", DAY, DAY, date(2026, 12, 9)),
        ("FREQ=MONTHLY", date(2027, 1, 31), DAY, date(2027, 3, 31)),
        ("FREQ=YEARLY", datetime(2026, 11, 25, 17), DAY, datetime(2027, 11, 25, 17)),
        ("FREQ=DAILY", datetime(2026, 11, 24, 17), DAY, datetime(2026, 11, 25, 17)),
    ],
)
def test_a_repeating_task_is_due_again(rule, due, today, then):
    task = Task("Repeats", due=due, rrule=rule, steps=[Task("Step", done=True)])
    after = finish(task, today)
    assert after.due == then and not after.done and not after.steps[0].done


def test_the_last_time_it_is_done():
    task = Task("Twice", due=DAY, rrule="FREQ=DAILY;COUNT=2")
    once = finish(task, DAY)
    assert (once.due, once.rrule, once.done) == (date(2026, 11, 26), "FREQ=DAILY;COUNT=1", False)
    assert finish(once, date(2026, 11, 26)).done
    assert finish(Task("Ends", due=DAY, rrule="FREQ=DAILY;UNTIL=20261125"), DAY).done
    assert finish(Task("Broken", due=DAY, rrule="FREQ=SOMETIMES"), DAY).done
    assert finish(Task("Never again", due=DAY, rrule="FREQ=YEARLY;BYMONTH=2;BYMONTHDAY=30"), DAY).done


def test_steps_go_with_their_task():
    tasks = [
        Task("Second", uid="2", parent="t", order=2),
        Task("Trip", uid="t"),
        Task("First", uid="1", parent="t", order=1),
        Task("Of a step", uid="3", parent="2", order=9),
        Task("Its task is gone", uid="4", parent="nowhere"),
    ]
    found = with_steps(tasks)
    assert [t.title for t in found] == ["Trip", "Its task is gone"]
    assert [s.title for s in found[0].steps] == ["First", "Second", "Of a step"]
    assert [(s.order, s.parent) for s in numbered(found[0].steps, "t")] == [(1, "t"), (2, "t"), (3, "2")]


def test_tasks_in_a_circle_arent_lost():
    circle = [Task("A", uid="a", parent="b"), Task("B", uid="b", parent="a"), Task("C", uid="c", parent="c")]
    found = with_steps(circle)
    assert {t.title for t in found} | {s.title for t in found for s in t.steps} == {"A", "B", "C"}
