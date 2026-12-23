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
