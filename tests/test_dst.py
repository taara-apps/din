# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Daylight saving changes: events keep their wall-clock time in their own zone,
and show at the right local time when the zones change on different days.

The computer's zone is set to America/Toronto for these tests (DST 2026: starts
8 March, ends 1 November; London: 29 March and 25 October)."""

import os
import time
from datetime import datetime, timedelta

import gi
import pytest

gi.require_version("ICalGLib", "3.0")
from gi.repository import GLib
from gi.repository import ICalGLib as I

from din.model import ical
from din.model.models import Event, Freq


@pytest.fixture(autouse=True)
def toronto(monkeypatch):
    monkeypatch.setenv("TZ", "America/Toronto")
    time.tzset()
    if GLib.TimeZone.new_local().get_identifier() != "America/Toronto":
        pytest.skip("GLib doesn't follow TZ here")
    yield
    monkeypatch.delenv("TZ")
    time.tzset()


def starts(comp, first, last):
    return [s for s, _e, _rid, _key in ical.expand(comp, first, last, ical.builtin_zone)]


def test_weekly_series_keeps_its_time_across_the_autumn_change():
    comp = ical.component_from_event(
        Event("Yoga", datetime(2026, 10, 19, 9), datetime(2026, 10, 19, 10), freq=Freq.WEEKLY, count=4)
    )
    assert [
        s.strftime("%m-%d %H:%M") for s in starts(comp, datetime(2026, 10, 1), datetime(2026, 12, 1))
    ] == ["10-19 09:00", "10-26 09:00", "11-02 09:00", "11-09 09:00"]


def test_weekly_series_keeps_its_time_across_the_spring_change():
    comp = ical.component_from_event(
        Event("Yoga", datetime(2026, 3, 2, 9), datetime(2026, 3, 2, 10), freq=Freq.WEEKLY, count=3)
    )
    assert [s.strftime("%m-%d %H:%M") for s in starts(comp, datetime(2026, 2, 1), datetime(2026, 4, 1))] == [
        "03-02 09:00",
        "03-09 09:00",
        "03-16 09:00",
    ]


def test_other_zone_series_moves_when_only_one_zone_changed():
    """09:00 in London is 04:00 in Toronto, except the week London is already
    back on winter time and Toronto isn't yet: then it's 05:00."""
    comp = ical.component_from_event(
        Event(
            "Call",
            datetime(2026, 10, 19, 4),
            datetime(2026, 10, 19, 5),
            freq=Freq.WEEKLY,
            count=3,
            tzid="Europe/London",
        )
    )
    start, tzid = ical.prop_time(comp, I.PropertyKind.DTSTART_PROPERTY, ical.builtin_zone)
    assert ical.plain_tzid(tzid) == "Europe/London" and (start.get_hour(), start.get_minute()) == (9, 0)
    assert [
        s.strftime("%m-%d %H:%M") for s in starts(comp, datetime(2026, 10, 1), datetime(2026, 12, 1))
    ] == ["10-19 04:00", "10-26 05:00", "11-02 04:00"]


def test_all_day_events_ignore_daylight_saving():
    comp = ical.component_from_event(
        Event("Holiday", datetime(2026, 11, 1), datetime(2026, 11, 2), all_day=True, freq=Freq.DAILY, count=2)
    )
    found = starts(comp, datetime(2026, 10, 30), datetime(2026, 11, 5))
    assert found == [datetime(2026, 11, 1), datetime(2026, 11, 2)]


def test_time_that_does_not_exist_is_kept_stable():
    """02:30 on 8 March doesn't exist in Toronto (clocks jump from 02:00 to 03:00).
    Saving and reading it again must not drift each time."""
    ev = Event("Early", datetime(2026, 3, 8, 2, 30), datetime(2026, 3, 8, 3, 30))
    once = ical.event_from_component(
        I.Component.new_from_string(ical.component_from_event(ev).as_ical_string()), ical.builtin_zone
    )
    twice = ical.event_from_component(
        I.Component.new_from_string(ical.component_from_event(once).as_ical_string()), ical.builtin_zone
    )
    assert (twice.start, twice.end) == (once.start, once.end)
    assert once.start.date() == datetime(2026, 3, 8).date()


def test_repeated_hour_is_read_once():
    """01:30 on 1 November happens twice in Toronto; an event then reads as one
    instant and keeps its one-hour length."""
    ev = Event("Late", datetime(2026, 11, 1, 1, 30), datetime(2026, 11, 1, 2, 30))
    back = ical.event_from_component(
        I.Component.new_from_string(ical.component_from_event(ev).as_ical_string()), ical.builtin_zone
    )
    assert back.start == datetime(2026, 11, 1, 1, 30)
    assert back.end - back.start in (timedelta(hours=1), timedelta(hours=2))


def test_converting_between_zones_across_the_change():
    assert ical.from_zone(datetime(2026, 10, 26, 9), "Europe/London") == datetime(2026, 10, 26, 5)
    assert ical.from_zone(datetime(2026, 11, 2, 9), "Europe/London") == datetime(2026, 11, 2, 4)
    assert ical.to_zone(datetime(2026, 10, 26, 5), "Europe/London") == datetime(2026, 10, 26, 9)


@pytest.mark.skipif(not os.path.exists("/usr/share/zoneinfo/Asia/Kolkata"), reason="no zoneinfo")
def test_zone_without_daylight_saving():
    assert ical.from_zone(datetime(2026, 11, 2, 9), "Asia/Kolkata") == datetime(2026, 11, 1, 22, 30)
