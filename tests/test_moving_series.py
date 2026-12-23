# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Moving a repeating event, tried with many random series: nothing may be lost, doubled
or brought back. (DIN_FUZZ: how many; DIN_FUZZ_SEED: other ones.)"""

import os
import random
import time
from datetime import datetime, timedelta
from types import SimpleNamespace

import gi
import pytest

gi.require_version("ICalGLib", "3.0")
from gi.repository import ICalGLib as I

from din.model import ical
from din.model.eds import Backend, _keep_exdates
from din.model.localstore import LocalStore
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
        was = start if ev.all_day else ical.to_zone(start, ev.tzid or ical.local_tzid())
        own = edited.start if ev.all_day else ical.to_zone(edited.start, ev.tzid or ical.local_tzid())
        if not ev.all_day and own.hour < 4:
            continue  # may not exist, or happen twice, when the clocks change
        Backend._move_series(SimpleNamespace(series=lambda _o, m=master: m), occ, edited, whole=True)
        new = ical.component_from_event(edited, comp)
        _keep_exdates(comp, new, ical.builtin_zone)
        after = shown(new)
        what = (SEED, _n, ev.rule(), ev.tzid, ev.start, "moved", start, by, new.as_ical_string())
        assert start + by in after, what
        skips = ev.freq == Freq.MONTHLY and (edited.bymonthday or 0) > 28  # no 30th in February
        assert skips or len(after) == len(before), what
        if ev.freq == Freq.MONTHLY and own.date() != was.date():
            kinds = {d if ev.all_day else ical.to_zone(d, ev.tzid or ical.local_tzid()) for d in after}
            assert all(edited.day_in(d.year, d.month) == d.date() for d in kinds), what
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


def moved(ev: Event, frm: datetime, to: datetime, gone: list[datetime] = ()) -> tuple[list[str], str]:
    """Move the occurrence at frm to the time to, for all: the dates shown after that."""
    comp = ical.component_from_event(ev)
    for d in gone:
        comp.add_property(I.Property.new_exdate(ical.make_time(d, None)))
    rid = next(r for s, _e, r, _k in ical.instances(comp, *SPAN, ical.builtin_zone) if s == frm)
    master = ical.event_from_component(comp, ical.builtin_zone)
    edited = master.clone(start=to, end=to + ev.duration)
    occ = Occurrence(master, frm, frm + ev.duration, rid=rid)
    Backend._move_series(SimpleNamespace(series=lambda _o: master), occ, edited, whole=True)
    new = ical.component_from_event(edited, comp)
    _keep_exdates(comp, new, ical.builtin_zone)
    return [f"{d:%y-%m-%d}" for d in shown(new)], new.as_ical_string()


def monthly(start: datetime, count: int = 5, **rule) -> Event:
    return Event("M", start, start + timedelta(hours=1), freq=Freq.MONTHLY, count=count, **rule)


@pytest.mark.parametrize("rule", [{"bymonthday": 1}, {}])
def test_from_the_first_to_the_last_day_of_the_month_before(rule):
    ev = monthly(datetime(2026, 3, 1, 9), **rule)
    got, text = moved(ev, datetime(2026, 4, 1, 9), datetime(2026, 3, 31, 9), [datetime(2026, 5, 1, 9)])
    assert got == ["26-02-28", "26-03-31", "26-05-31", "26-06-30"], text


@pytest.mark.parametrize("rule", [{"bymonthday": 28}, {}])
def test_to_a_day_february_doesnt_have(rule):
    ev = monthly(datetime(2026, 2, 28, 9), 4, **rule)
    got, text = moved(ev, datetime(2026, 3, 28, 9), datetime(2026, 3, 31, 9))
    assert got == ["26-02-28", "26-03-31", "26-04-30", "26-05-31"], text
    got, text = moved(ev, datetime(2026, 3, 28, 9), datetime(2026, 3, 30, 9))
    assert got == ["26-03-30", "26-04-30", "26-05-30", "26-06-30"], text


def test_every_year_whatever_leap_years_do():
    start = datetime(2024, 3, 1, 9)
    ev = Event("Y", start, start + timedelta(hours=1), freq=Freq.YEARLY, count=5)
    gone = [datetime(2028, 3, 1, 9)]
    got, text = moved(ev, datetime(2027, 3, 1, 9), datetime(2027, 2, 27, 9), gone)
    assert got == ["24-02-27", "25-02-27", "26-02-27", "27-02-27"], text


@pytest.mark.parametrize("scope", ["all", "future"])
def test_moving_a_series_with_broken_details(tmp_path, scope):
    """Dates that can't be read, or are at the end of time, in a file from elsewhere: the
    series still moves, and what can't be moved stays as it was."""
    odd = [
        "EXDATE:00000000T000000",
        "EXDATE:99991231T235900",
        "EXDATE:junk",
        "EXDATE;TZID=No/Where:20260112T090000",
    ]
    event = (
        "BEGIN:VEVENT\r\nUID:u\r\nDTSTART:20260105T090000\r\nDTEND:20260105T100000\r\n{}\r\nEND:VEVENT\r\n"
    )
    text = "BEGIN:VCALENDAR\r\nVERSION:2.0\r\n" + event.format(
        "\r\n".join(["RRULE:FREQ=WEEKLY;COUNT=8", *odd])
    )
    for rid in ("99991231T235900", "00000000T000000", "junk"):
        text += event.format(f"SUMMARY:Edited\r\nRECURRENCE-ID:{rid}")
    text += "END:VCALENDAR\r\n"
    store = LocalStore(tmp_path)
    path = store.create("a", "A", "#000000")
    path.write_text(text)
    client = store.open(path)
    comps = [c for c in client.file.items() if ical.is_recurring(c)]
    assert len(comps) == 1
    master = ical.event_from_component(comps[0], ical.builtin_zone)
    cal = SimpleNamespace(
        uid="a",
        client=client,
        email="",
        resolve_zone=ical.builtin_zone,
        components=lambda _uid: client.file.items(),
    )
    backend = Backend.__new__(Backend)
    backend.calendars = {"a": cal}
    backend.series = lambda _o: master
    backend.batch = lambda _uids: client.batch()
    backend._add_zones = lambda *_a: None
    master.calendar = "a"
    start, end, rid, _key = ical.instances(comps[0], *SPAN, ical.builtin_zone)[2]
    edited = master.clone(start=start + timedelta(days=1), end=end + timedelta(days=1))
    backend.plan_save(Occurrence(master, start, end, rid=rid), edited, scope)()
    saved = store.open(path).file.items()
    dates = [f"{d:%m-%d}" for c in saved if ical.is_recurring(c) for d in shown(c)]
    assert f"{start + timedelta(days=1):%m-%d}" in dates and len(dates) >= 7


def test_a_huge_list_of_deleted_occurrences_moves_quickly():
    ev = Event("D", datetime(2026, 1, 1, 9), datetime(2026, 1, 1, 10), freq=Freq.DAILY)
    comp = ical.component_from_event(ev)
    text = comp.as_ical_string()
    exdates = "".join(
        f"EXDATE:{datetime(2026, 1, 2, 9) + timedelta(days=n):%Y%m%dT%H%M%S}\r\n" for n in range(20000)
    )
    comp = I.Component.new_from_string(text.replace("END:VEVENT", exdates + "END:VEVENT"))
    edited = ical.event_from_component(comp, ical.builtin_zone).clone(
        start=datetime(2026, 1, 1, 8), end=datetime(2026, 1, 1, 9)
    )
    edited.set_rule(ev.rule())
    began = time.perf_counter()
    new = ical.component_from_event(edited, comp)
    _keep_exdates(comp, new, ical.builtin_zone)
    took = time.perf_counter() - began
    print(f"20,000 deleted occurrences: {took * 1000:.0f} ms")
    assert took < 6 and new.count_properties(I.PropertyKind.EXDATE_PROPERTY) == 20000
