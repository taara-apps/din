# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Countdowns: which events, how many days, and what happens when they move."""

from datetime import date, datetime

import pytest

gi = pytest.importorskip("gi")
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from din.model.models import Event, Occurrence
from din.widgets.countdowns import Countdowns, days_left, left_text

NOW = datetime(2026, 11, 25, 14, 0)


def occ(title, start, end=None):
    ev = Event(title, start, end or start, calendar="c", uid=title)
    return Occurrence(ev, ev.start, ev.end)


class Calendars:
    def __init__(self, *occs):
        self.there = {(o.event.calendar, o.event.uid): o for o in occs}

    def next_time(self, calendar, uid, now):
        return self.there.get((calendar, uid))


def test_days_are_calendar_days():
    late = datetime(2026, 11, 26, 0, 30)
    assert days_left(occ("x", late), date(2026, 11, 25)) == 1
    assert days_left(occ("x", datetime(2027, 1, 1)), date(2026, 11, 25)) == 37


def test_an_event_going_on_is_today():
    assert days_left(occ("x", datetime(2026, 11, 20)), date(2026, 11, 25)) == 0
    assert left_text(0) == "Today" and left_text(1) == "1 day" and left_text(6) == "6 days"


def test_soonest_first_and_missing_ones_are_kept():
    near, far = occ("near", datetime(2026, 12, 1)), occ("far", datetime(2027, 3, 1))
    calendars = Calendars(far, near)
    countdowns = Countdowns({"countdowns": []}, calendars)
    for title in ("far", "gone", "near"):
        countdowns.set(("c", title), True)
    assert [o.event.title for o in countdowns.shown(NOW)] == ["near", "far"]
    calendars.there["c", "gone"] = occ("gone", datetime(2026, 11, 27))  # deleted, then undone
    assert [o.event.title for o in countdowns.shown(NOW)] == ["gone", "near", "far"]


def test_on_and_off_and_never_twice():
    config = {"countdowns": []}
    countdowns = Countdowns(config, Calendars())
    countdowns.set(("c", "a"), True)
    countdowns.set(("c", "a"), True)
    assert config["countdowns"] == [("c", "a")] and countdowns.has(("c", "a"))
    countdowns.set(("c", "a"), False)
    assert config["countdowns"] == []


def test_follows_a_move_only_when_counted():
    config = {"countdowns": [("c", "a")]}
    countdowns = Countdowns(config, Calendars())
    countdowns.follow(("c", "a"), [("other", "a")])
    countdowns.follow(("c", "b"), [("other", "b")])
    assert config["countdowns"] == [("c", "a"), ("other", "a")]
