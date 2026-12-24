# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Steps of tasks, and tasks that repeat. A step is a task of its own in the file, with
the task it belongs to as its parent, as other apps store them too."""

from __future__ import annotations

import re
import uuid
from collections.abc import Iterable
from dataclasses import replace
from datetime import date, datetime

from gi.repository import ICalGLib as I

from . import ical
from .models import Task

MAX_TRIES = 5000  # occurrences looked at to find the next one


def with_steps(tasks: Iterable[Task]) -> list[Task]:
    """The tasks that aren't steps of another, each with its steps (steps of steps too)."""
    tasks = list(tasks)
    by_uid = {task.uid: task for task in tasks}

    def top(task: Task) -> Task:
        seen = {task.uid}
        while (parent := by_uid.get(task.parent)) is not None and parent.uid not in seen:
            seen.add(parent.uid)
            task = parent
        return by_uid[min(seen)] if task.parent in seen else task  # in a circle: one of them

    out = {task.uid: replace(task, steps=[]) for task in tasks if top(task) is task}
    for task in tasks:
        if task.uid not in out:
            out[top(task).uid].steps.append(task)
    for task in out.values():
        task.steps.sort(key=lambda step: step.order)
    return list(out.values())


def numbered(steps: Iterable[Task], parent: str) -> list[Task]:
    """The steps in their order, ready to store. Ones with a parent of their own keep it."""
    return [
        replace(step, order=i, parent=step.parent or parent, uid=step.uid or str(uuid.uuid4()))
        for i, step in enumerate(steps, 1)
    ]


def next_due(task: Task, today: date) -> tuple[date | datetime, int] | None:
    """When a repeating task is due after this time, not before today, and how many times
    further that is. None if this was the last time."""
    timed = isinstance(task.due, datetime)
    start = ical.make_time(task.due, None) if timed else ical.make_date(task.due)
    try:
        times = I.RecurIterator.new(I.Recurrence.new_from_string(task.rrule), start)
    except TypeError:
        return None
    for n in range(MAX_TRIES):
        t = times.next() if times else None
        if t is None or t.is_null_time():
            return None
        due = date(t.get_year(), t.get_month(), t.get_day())
        day = due
        if timed:
            due = datetime(*(due.year, due.month, due.day), t.get_hour(), t.get_minute())
        if due > task.due and day >= today:
            return due, n
    return None


def finish(task: Task, today: date) -> Task:
    """Done: or, if it repeats, due again, with its steps still to do."""
    if task.rrule and task.due is not None and (found := next_due(task, today)):
        due, further = found
        rule = re.sub(r"COUNT=(\d+)", lambda m: f"COUNT={max(1, int(m[1]) - further)}", task.rrule)
        return replace(task, due=due, rrule=rule, steps=[replace(step, done=False) for step in task.steps])
    return replace(task, done=True)
