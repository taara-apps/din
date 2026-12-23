# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Copy My Free Times: the gaps between events."""

from datetime import date, datetime, time, timedelta

from din.model.freetimes import free_times, next_days

DAY = date(2026, 11, 26)
NINE, FIVE = time(9), time(17)
HOUR = timedelta(hours=1)


def at(hour, minute=0, day=26):
    return datetime(2026, 11, day, hour, minute)


def gaps(busy, least=HOUR, room=timedelta()):
    return free_times(busy, [DAY], NINE, FIVE, least, room)[DAY]


def test_between_events_on_the_half_hour():
    busy = [(at(13), at(14)), (at(9), at(9, 15))]
    assert gaps(busy) == [(at(9, 30), at(13)), (at(14), at(17))]


def test_a_free_day_and_a_full_one():
    assert gaps([]) == [(at(9), at(17))]
    assert gaps([(at(8), at(18))]) == []
    assert gaps([(at(9, 0, 25), at(18, 0, 27))]) == []  # over several days


def test_too_short_is_left_out():
    busy = [(at(9), at(12)), (at(12, 30), at(16))]
    assert gaps(busy) == [(at(16), at(17))]
    assert gaps(busy, least=timedelta(minutes=30)) == [(at(12), at(12, 30)), (at(16), at(17))]


def test_overlapping_and_outside_the_hours():
    busy = [(at(7), at(8)), (at(10), at(12)), (at(10, 30), at(11)), (at(18), at(19))]
    assert gaps(busy) == [(at(9), at(10)), (at(12), at(17))]


def test_room_around_events():
    assert gaps([(at(12), at(13))], room=timedelta(minutes=15)) == [(at(9), at(11, 30)), (at(13, 30), at(17))]


def test_workdays_skip_the_weekend():
    assert [d.day for d in next_days(date(2026, 11, 25), 3, True)] == [26, 27, 30]
    assert [d.day for d in next_days(date(2026, 11, 25), 3, False)] == [26, 27, 28]


def test_a_day_there_has_one_line(monkeypatch):
    """Two days here can be the same day somewhere else."""
    from din.widgets import freetimes

    monkeypatch.setattr(freetimes.ical, "to_zone", lambda at, _tzid: at + timedelta(hours=14))
    free = {
        DAY: [(at(9), at(9, 30)), (at(14), at(17))],
        date(2026, 11, 27): [(at(9, 0, 27), at(9, 30, 27))],
    }
    lines = freetimes.as_text(free, "Asia/Tokyo").splitlines()
    assert "Tokyo" in lines[0]
    assert len(lines) == 4  # the greeting, an empty line, and two days
