# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""How times are written in the views, and how many weeks a month takes."""

from datetime import date, datetime

import gi
import pytest

gi.require_version("Gtk", "4.0")

from din.widgets import draw


def at(hour, minute=0, day=9) -> datetime:
    return datetime(2026, 11, day, hour, minute)


@pytest.mark.parametrize(
    ("start", "end", "parts"),
    [
        (at(9), at(9, 15), ["9:00 – ", "9:15", "AM"]),
        (at(11, 30), at(13), ["11:30", "AM", " – ", "1:00", "PM"]),
        (at(12), at(13, 15), ["12:00 – ", "1:15", "PM"]),
        (at(0), at(0, 30), ["12:00 – ", "12:30", "AM"]),
        (at(23), at(1, day=10), ["11:00", "PM", " – ", "1:00", "AM"]),
        (at(9), at(10, day=10), ["9:00", "AM", " – ", "10:00", "AM"]),  # another day: both in full
    ],
)
def test_time_range_12h(monkeypatch, start, end, parts):
    """AM or PM is said once when it's the same for both."""
    monkeypatch.setattr(draw, "uses_12h_clock", lambda: True)
    text = draw.fmt_time_range(start, end)
    rest = text
    for part in parts:
        assert part in rest, text
        rest = rest.split(part, 1)[1]
    assert text.count("M") == sum(p in ("AM", "PM") for p in parts)


def test_time_range_24h(monkeypatch):
    monkeypatch.setattr(draw, "uses_12h_clock", lambda: False)
    assert draw.fmt_time_range(at(9), at(14, 30)) == "09:00 – 14:30"


def test_chosen_time_format(monkeypatch):
    """The choice in Preferences wins over the system's, and views hear of a change once."""
    heard = []
    monkeypatch.setattr(draw, "_clock_listeners", [lambda: heard.append(draw.fmt_time(at(15)))])
    monkeypatch.setattr(draw, "_time_format", None)
    monkeypatch.setattr(draw, "_clock", lambda: {"12h": True})
    draw.set_time_format("auto")
    draw.set_time_format("12h")
    assert not heard
    draw.set_time_format("24h")
    draw.set_time_format("24h")
    assert heard == ["15:00"]
    draw.set_time_format("auto")
    assert heard[0] == "15:00" and heard[1].endswith("PM") and len(heard) == 2


@pytest.mark.parametrize(
    ("month", "monday", "sunday"),
    [
        (date(2026, 2, 1), 5, 4),  # 28 days from a Sunday
        (date(2027, 2, 1), 4, 5),  # 28 days from a Monday
        (date(2026, 8, 1), 6, 6),  # 31 days from a Saturday
        (date(2026, 11, 15), 6, 5),  # any day of the month will do
    ],
)
def test_month_weeks(monkeypatch, month, monday, sunday):
    monkeypatch.setattr(draw, "first_weekday", lambda: 0)
    assert draw.month_weeks(month) == monday
    monkeypatch.setattr(draw, "first_weekday", lambda: 6)
    assert draw.month_weeks(month) == sunday


def test_a_day_of_another_year_says_which():
    """A yearly task is due again on the same day of the next one."""
    today = date.today()
    assert str(today.year + 1) in draw.relative_day(date(today.year + 1, 12, 26))
    far = date(today.year, 1 if today.month > 6 else 12, 9)
    assert str(today.year) not in draw.relative_day(far)
