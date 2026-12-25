# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Tasks shown among the events, and typing a date in Go to Date."""

from datetime import date, datetime

import pytest

from din.model.models import Task, TaskMark


@pytest.mark.parametrize("due", [date(2026, 12, 23), datetime(2026, 12, 23, 17, 0)])
def test_a_task_shows_all_day_when_due_and_cannot_be_changed_as_an_event(due):
    task = Task("Book flights", due=due, uid="t1", list="todo")
    mark = TaskMark(task)
    assert mark.is_banner and mark.start == datetime(2026, 12, 23) and mark.end == datetime(2026, 12, 24)
    assert mark.event.readonly and mark.event.calendar is None  # no calendar to write it to
    assert mark.task is task and not mark.is_instance


def test_a_task_with_a_time_can_show_at_that_time():
    due = datetime(2026, 12, 23, 17, 20)
    mark = TaskMark(Task("Book flights", due=due, uid="t1", list="todo"), at_time=True)
    assert not mark.is_banner and mark.start == due and mark.end == datetime(2026, 12, 23, 17, 50)
    assert mark.event.readonly


def test_a_task_without_a_time_stays_with_the_all_day_events():
    assert TaskMark(Task("Pay rent", due=date(2026, 12, 23), uid="t1"), at_time=True).is_banner


def test_a_task_due_late_stays_on_its_day():
    mark = TaskMark(Task("Lights off", due=datetime(2026, 12, 23, 23, 45), uid="t1"), at_time=True)
    assert mark.end == datetime(2026, 12, 24)


@pytest.mark.parametrize(
    ("text", "day"),
    [
        ("december 3", date(2026, 12, 3)),  # the nearest, not next year's
        ("january 5", date(2027, 1, 5)),
        ("december 3 2027", date(2027, 12, 3)),
        ("tomorrow", date(2026, 12, 24)),
        ("lunch", None),
        ("", None),
    ],
)
def test_go_to_date_understands(text, day):
    from din.widgets.gotodate import parse_date

    assert parse_date(text, datetime(2026, 12, 23, 10)) == day
