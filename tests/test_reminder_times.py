# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Reminders at a time of your own: how they count back, and what they say."""

from datetime import datetime, time

from din.widgets.editor import reminder_label, reminder_minutes

DAYS, WEEKS, HOURS = 2, 3, 1


def test_days_before_at_a_time_of_that_day():
    start = datetime(2026, 11, 29, 15)
    minutes = reminder_minutes(start, 3, DAYS, time(9))
    assert minutes == 3 * 1440 + 6 * 60  # three days earlier, and six hours before 3 PM
    assert reminder_minutes(start, 3, DAYS, time(18)) == 3 * 1440 - 3 * 60
    assert reminder_minutes(start, 1, WEEKS, time(15)) == 7 * 1440


def test_hours_count_from_the_start():
    assert reminder_minutes(datetime(2026, 11, 29, 15), 30, HOURS, time(9)) == 1800


def test_all_day_events_count_from_midnight():
    start = datetime(2026, 11, 29)
    assert reminder_minutes(start, 1, DAYS, time(9)) == 900


def test_labels_say_the_day_and_time():
    start = datetime(2026, 11, 29)
    label = reminder_label(900, start)
    assert label.startswith("1 day before") and "9" in label
    assert reminder_label(1440, start) == "1 day before"
    assert reminder_label(90) == "90 minutes before"
    assert reminder_label(90, datetime(2026, 11, 29, 15)) == "90 minutes before"
