# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Moving a repeating event, tried with many random series: nothing may be lost, doubled
or brought back. (DIN_FUZZ: how many; DIN_FUZZ_SEED: other ones.)"""

import os
import random
from datetime import datetime, timedelta
from types import SimpleNamespace

import gi

gi.require_version("ICalGLib", "3.0")
from gi.repository import ICalGLib as I

from din.model import ical
from din.model.eds import Backend, _keep_exdates
from din.model.models import Event, Freq, Occurrence

FUZZ = int(os.environ.get("DIN_FUZZ", 300))
SEED = int(os.environ.get("DIN_FUZZ_SEED", 11))
SPAN = (datetime(2024, 1, 1), datetime(2032, 1, 1))
ZONES = [None, "America/Toronto", "Europe/London", "Asia/Kolkata", "Australia/Lord_Howe", "Asia/Tokyo"]


def series(pick: random.Random) -> Event:
    all_day = pick.random() < 0.2
    start = datetime(2026, 1, 1) + timedelta(days=pick.randint(0, 700))
    if not all_day:
        start += timedelta(minutes=15 * pick.randint(16, 80))  # clear of daylight saving's missing hour
    length = timedelta(days=1) if all_day else timedelta(minutes=30)
    ev = Event("Series", start, start + length, all_day=all_day, tzid=None if all_day else pick.choice(ZONES))
    own = start if all_day else ical.to_zone(start, ev.tzid or ical.local_tzid())
    ev.freq = pick.choice([Freq.DAILY, Freq.WEEKLY, Freq.WEEKLY, Freq.MONTHLY])
    ev.count = pick.randint(2, 12)
    if ev.freq == Freq.WEEKLY:
        ev.byday = [(d, 0) for d in {own.weekday(), *pick.sample(range(7), pick.randint(0, 2))}]
    elif ev.freq == Freq.MONTHLY:
        nth = (own.day - 1) // 7 + 1
        if own.day <= 28 and pick.random() < 0.5:
            ev.bymonthday = own.day
        elif nth <= 4:
            ev.byday = [(own.weekday(), nth)]
        else:
            ev.freq = Freq.DAILY
    return ev


def shown(comp: I.Component) -> list[datetime]:
    return sorted(start for start, *_rest in ical.instances(comp, *SPAN, ical.builtin_zone))


def test_moving_all_keeps_every_occurrence():
    """As many occurrences as before, the moved one where it was put, and the deleted
    ones still gone."""
    pick = random.Random(SEED)
    moved = 0
    for _n in range(FUZZ):
        ev = series(pick)
        comp = ical.component_from_event(ev)
        all_of = ical.instances(comp, *SPAN, ical.builtin_zone)
        assert len(all_of) == ev.count, (ev.rule(), ev.start)
        gone = pick.sample(range(1, len(all_of)), pick.randint(0, min(3, len(all_of) - 1)))
        for i in gone:
            rid = all_of[i][2]
            comp.add_property(I.Property.new_exdate(rid))
            if not rid.is_date() and rid.get_timezone() and not rid.is_utc():
                prop = list(ical.properties(comp, I.PropertyKind.EXDATE_PROPERTY))[-1]
                if not prop.get_first_parameter(I.ParameterKind.TZID_PARAMETER):
                    zone = ical.plain_tzid(rid.get_timezone().get_tzid())
                    prop.add_parameter(I.Parameter.new_tzid(zone))
        before = shown(comp)
        assert len(before) == ev.count - len(gone), "the test's own deletions"
        master = ical.event_from_component(comp, ical.builtin_zone)
        start = pick.choice(before)
        rid = next(r for s, _e, r, _k in all_of if s == start)
        occ = Occurrence(master, start, start + ev.duration, rid=rid)
        days = pick.randint(-6, 6)
        by = timedelta(days=days, minutes=0 if ev.all_day else 15 * pick.randint(-8, 8))
        edited = master.clone(start=start + by, end=start + by + ev.duration)
        own = edited.start if ev.all_day else ical.to_zone(edited.start, ev.tzid or ical.local_tzid())
        if not ev.all_day and own.hour < 4:
            continue  # may not exist, or happen twice, when the clocks change
        if ev.freq == Freq.MONTHLY:
            if own.day > 28 or (own.month != start.month):
                continue  # the 31st, or another month: there isn't one in each month
        Backend._move_series(SimpleNamespace(series=lambda _o, m=master: m), occ, edited, whole=True)
        new = ical.component_from_event(edited, comp)
        _keep_exdates(comp, new, ical.builtin_zone)
        after = shown(new)
        what = (SEED, _n, ev.rule(), ev.tzid, ev.start, "moved", start, by, new.as_ical_string())
        assert start + by in after, what
        assert len(after) == len(before), what
        if ev.freq != Freq.MONTHLY and ev.tzid in (None, "America/Toronto"):
            assert after == [s + by for s in before], what
        moved += 1
    assert moved > FUZZ * 0.7


def test_split_keeps_every_occurrence():
    """This and following: the new part has exactly the occurrences from there on."""
    pick = random.Random(SEED + 1)
    for _n in range(FUZZ):
        ev = series(pick)
        comp = ical.component_from_event(ev)
        all_of = ical.instances(comp, *SPAN, ical.builtin_zone)
        if len(all_of) < 3:
            continue
        at = pick.randint(1, len(all_of) - 1)
        start, _end, rid, _key = all_of[at]
        master = ical.event_from_component(comp, ical.builtin_zone)
        edited = master.clone(start=start, end=start + ev.duration, title="New")
        part = ical.component_from_event(edited, comp)
        ical.set_recurrence_id(part, rid)
        future = ical.split_series(part, rid, comp, ical.builtin_zone)
        what = (SEED, _n, ev.rule(), ev.tzid, ev.start, at, future.as_ical_string())
        assert shown(future) == [s for s, *_r in all_of[at:]], what
        assert future.get_uid() != comp.get_uid()
