# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""What the task dialog and the sidebar say about a task."""

from datetime import date, datetime

from din.model.models import Task
from din.widgets.draw import set_time_format
from din.widgets.tasks import due_reminder_text, repeat_text, row_text


def test_rules_from_other_apps_are_recognised():
    assert repeat_text("FREQ=WEEKLY") == "Every week"
    assert repeat_text("INTERVAL=1;FREQ=weekly") == "Every week"
    assert repeat_text("BYDAY=MO,TU,WE,TH,FR;FREQ=WEEKLY;WKST=MO") == "Every weekday"
    assert repeat_text("FREQ=MONTHLY;BYDAY=2TU") == "Repeats"


def test_reminders_for_a_day_or_a_time(request):
    set_time_format("12h")
    request.addfinalizer(lambda: set_time_format("system"))
    assert due_reminder_text(None, True) == "When it’s due"
    assert due_reminder_text(0, True) == "At the time it’s due"
    assert due_reminder_text(-540, False).startswith("On the day, 9")
    assert due_reminder_text(900, False).startswith("1 day before, 9")


def test_under_the_title():
    task = Task("Trip", due=date.today(), rrule="FREQ=YEARLY", steps=[Task("a", done=True), Task("b")])
    assert row_text(task) == "Due today · Every year · 1 of 2 steps"
    assert row_text(Task("Someday")) == ""
    done = Task("Done", due=datetime.now(), done=True, rrule="FREQ=DAILY")
    assert row_text(done).startswith("Due today at") and "Every" not in row_text(done)
