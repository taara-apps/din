# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Integration tests for the backend: Din's own calendar files and Evolution's
calendars, through the same code. Run via tests/run-eds-tests.sh."""

import os
import random
import re
import threading
from dataclasses import replace
from datetime import date, datetime, timedelta
from pathlib import Path
from time import sleep
from types import SimpleNamespace

import pytest

if not os.environ.get("DIN_EDS_TEST"):
    pytest.skip("needs a private EDS session: run tests/run-eds-tests.sh", allow_module_level=True)

from din.model import ical
from din.model.eds import SHARED_PREFIX, Backend, ChangedError, LocalCalendar, TimeIndex
from din.model.models import Attendee, Event, Freq, Scope, Task, days_covered

from gi.repository import ECal, Gio, GLib  # isort: skip  (din.model.eds asks for the right versions)
from gi.repository import ICalGLib as I  # isort: skip

RANGE = (datetime(2026, 9, 1), datetime(2026, 12, 1))


def pump(backend, until, timeout=6.0):
    """Run the main loop until until() is true (view updates are async)."""
    deadline = GLib.get_monotonic_time() + int(timeout * 1e6)
    ctx = GLib.MainContext.default()
    wake = GLib.timeout_add(50, lambda: True)  # iteration() must not wait for an event forever
    while not until() and GLib.get_monotonic_time() < deadline:
        ctx.iteration(True)
    GLib.source_remove(wake)
    assert until(), "timed out waiting for the calendar service"


def settle(backend, until, timeout=4.0):
    """Like pump, but leaves it to the caller to compare what's there in the end."""
    deadline = GLib.get_monotonic_time() + int(timeout * 1e6)
    wake = GLib.timeout_add(50, lambda: True)  # iteration() must not wait for an event forever
    while not until() and GLib.get_monotonic_time() < deadline:
        GLib.MainContext.default().iteration(True)
    GLib.source_remove(wake)


@pytest.fixture(scope="module")
def backend():
    backend = Backend()
    # Or a calendar added now could be taken for one from before, and copied into Din's files.
    pump(backend, lambda: not backend.starting)
    return backend


@pytest.fixture(params=["file", "eds"])
def kind(request):
    """Every calendar test runs twice: on one of Din's own files, and on an
    Evolution calendar (like an online account's)."""
    return request.param


def new_calendar(backend, kind, name, color):
    add = backend.add_local_calendar if kind == "file" else backend.add_eds_calendar
    cal = backend.connect_calendar_sync(add(name, color))
    assert isinstance(cal, LocalCalendar) == (kind == "file")
    return cal


@pytest.fixture
def cal(backend, kind, request):
    return new_calendar(backend, kind, request.node.name[:40], "#3584e4")


def occs(backend, cal, title=None):
    out = backend.occurrences(*RANGE, calendars=[cal])
    return [o for o in out if title is None or o.event.title.startswith(title)]


def test_create_and_read(backend, cal):
    backend.create(
        cal.uid, Event("Lunch", datetime(2026, 9, 24, 12), datetime(2026, 9, 24, 13), reminders=[10])
    )
    pump(backend, lambda: occs(backend, cal))
    [o] = occs(backend, cal)
    assert (o.event.title, o.start, o.event.reminders, o.color) == (
        "Lunch",
        datetime(2026, 9, 24, 12),
        [10],
        "#3584e4",
    )


@pytest.mark.parametrize("kind", ["eds"], indirect=True)
@pytest.mark.parametrize("answers", [2, 99])
def test_a_calendar_evolution_hears_of_late(backend, kind, monkeypatch, answers):
    """The part of Evolution that opens calendars can be behind on one that was just added."""
    left, real, name = [answers], ECal.Client.connect_finish, f"Late {answers}"

    def late(result):
        client = real(result)
        if left[0] and client.get_source().get_display_name() == name:
            left[0] -= 1
            raise GLib.Error("No such source", "g-io-error-quark", int(Gio.IOErrorEnum.NOT_FOUND))
        return client

    monkeypatch.setattr("din.model.eds.CONNECT_AGAIN_MS", 10)
    monkeypatch.setattr(ECal.Client, "connect_finish", staticmethod(late))
    uid = backend.add_eds_calendar(name, "#3584e4")
    if answers < 99:
        cal = backend.connect_calendar_sync(uid)
        assert cal and not cal.error
    else:  # it doesn't try forever, and says what's wrong
        pump(backend, lambda: (cal := backend.calendar(uid)) and cal.error)
        assert answers - left[0] == 5


def standup(backend, cal):
    backend.create(
        cal.uid,
        Event(
            "Standup",
            datetime(2026, 9, 21, 9),
            datetime(2026, 9, 21, 9, 30),
            freq=Freq.WEEKLY,
            byday=[(0, 0), (2, 0), (4, 0)],
            count=10,
        ),
    )
    pump(backend, lambda: len(occs(backend, cal)) == 10)
    return occs(backend, cal)


def test_a_bad_event_doesnt_hide_the_others(tmp_path):
    """Events Din can't read stay in the file; the rest of the calendar works."""
    event = "BEGIN:VEVENT\r\nUID:{}\r\nSUMMARY:{}\r\nDTSTART:{}\r\nEND:VEVENT\r\n"
    folder = Path(GLib.get_user_data_dir()) / "din" / "calendars"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "hostile.ics"
    path.write_text(
        "BEGIN:VCALENDAR\r\nVERSION:2.0\r\n"
        + event.format("a", "Bad", "00000101T000000")
        + event.format("b", "Endless", "19700101T000000\r\nRRULE:FREQ=SECONDLY")
        + event.format("c", "Good", "20260924T120000")
        + "END:VCALENDAR\r\n"
    )
    backend = Backend()
    pump(backend, lambda: any(c.name == "hostile" for c in backend.calendars.values()))
    cal = next(c for c in backend.calendars.values() if c.name == "hostile")
    assert [o.event.title for o in occs(backend, cal)] == ["Good"]
    backend.create(cal.uid, Event("New", datetime(2026, 9, 25, 12), datetime(2026, 9, 25, 13)))
    pump(backend, lambda: occs(backend, cal, "New"))
    assert "SUMMARY:Bad" in path.read_text()
    # Nor is it lost where Din copies events: exporting, and importing that again.
    text = backend.export_text([cal])
    assert all(f"SUMMARY:{title}" in text for title in ("Bad", "Endless", "Good", "New"))
    plan = backend.plan_import(cal.uid, text)
    assert plan.replaced == 4
    assert any("SUMMARY:Bad" in t for _cal, _uid, texts in plan.snapshots for t in texts)


def test_a_bug_while_writing_is_still_reported(backend):
    """The caller always hears back, or the window would wait forever."""
    answers = []

    def broken():
        raise RuntimeError("a bug")

    backend.run([broken], lambda *args: answers.append(args))
    pump(backend, lambda: answers)
    assert isinstance(answers[0][-1], GLib.Error)


def test_edit_only_this_occurrence(backend, cal):
    o = standup(backend, cal)[1]  # Wed Sep 23
    edited = o.event.clone(
        title="Standup (moved)", start=o.start + timedelta(hours=1), end=o.end + timedelta(hours=1)
    )
    backend.save(o, edited, Scope.THIS)
    pump(backend, lambda: occs(backend, cal, "Standup (moved)"))
    all_ = occs(backend, cal)
    assert len(all_) == 10
    moved = [x for x in all_ if x.event.title == "Standup (moved)"]
    assert [x.start for x in moved] == [datetime(2026, 9, 23, 10)]
    assert datetime(2026, 9, 23, 9) not in [x.start for x in all_]


def test_this_and_following(backend, cal):
    o = standup(backend, cal)[6]  # Mon Oct 5
    backend.save(o, o.event.clone(title="Standup v2"), Scope.FUTURE)
    # Two steps (the new series is added before the old one is cut short): wait for both.
    pump(backend, lambda: occs(backend, cal, "Standup v2") and len(occs(backend, cal)) == 10)
    titles = [x.event.title for x in occs(backend, cal)]
    assert titles.count("Standup") == 6 and titles.count("Standup v2") == 4


def test_edit_all_shifts_series(backend, cal):
    o = standup(backend, cal)[2]
    edited = o.event.clone(start=o.start + timedelta(minutes=30), end=o.end + timedelta(minutes=30))
    backend.save(o, edited, Scope.ALL)
    pump(backend, lambda: occs(backend, cal)[0].start.minute == 30)
    assert all(x.start.minute == 30 for x in occs(backend, cal))


@pytest.mark.parametrize("scope", [Scope.THIS, Scope.FUTURE, Scope.ALL])
def test_start_earlier_and_undo(backend, cal, kind, scope):
    """Dragging the top edge of an event that repeats: it starts earlier and ends when it
    did, for what was chosen. Occurrences deleted before stay deleted, one edited before
    isn't doubled, and Undo brings everything back."""
    standup(backend, cal)
    for i in (1, 6):
        n = len(occs(backend, cal))
        backend.remove(occs(backend, cal)[i], Scope.THIS)
        pump(backend, lambda n=n: len(occs(backend, cal)) == n - 1)
    if kind == "file":  # (Evolution drops or doubles these by itself)
        o = occs(backend, cal)[2]
        backend.save(o, o.event.clone(title="Edited", start=o.start, end=o.end), Scope.THIS)
        pump(backend, lambda: occs(backend, cal, "Edited"))
    before = [(o.start, o.end) for o in occs(backend, cal)]
    assert len(before) == 8
    o = occs(backend, cal)[3]
    snap = backend.snapshot(cal.uid, o.event.uid)
    edited = o.event.clone(start=o.start - timedelta(hours=1), end=o.end)  # as Window.move_occurrence
    edited.set_rule(backend.series(o).rule())
    edited.uid, edited.raw = o.event.uid, o.event.raw
    added = backend.save(o, edited, scope)
    chosen = {Scope.THIS: [3], Scope.FUTURE: range(3, 8), Scope.ALL: range(8)}[scope]
    if kind == "file" and scope == Scope.ALL:
        chosen = [i for i in chosen if i != 2]  # edited on its own: it keeps its time
    after = [(s - timedelta(hours=1) if i in chosen else s, e) for i, (s, e) in enumerate(before)]

    def times():
        return [(x.start, x.end) for x in occs(backend, cal)]

    settle(backend, lambda: times() == after)
    assert times() == after
    assert bool(added) == (scope == Scope.FUTURE)
    backend.restore(snap)
    if added:
        backend.restore((cal.uid, added, []))
    settle(backend, lambda: times() == before)
    assert times() == before


@pytest.mark.parametrize("nth", [0, 4])
def test_delete_this_and_following_and_undo(backend, cal, nth):
    """From the first one on it's the whole series, and nothing of it stays in the file."""
    standup(backend, cal)
    before = [o.start for o in occs(backend, cal)]
    o = occs(backend, cal)[nth]
    assert backend.is_first(o) == (nth == 0)
    snap = backend.snapshot(cal.uid, o.event.uid)
    backend.plan_remove(o, Scope.FUTURE)()
    settle(backend, lambda: [x.start for x in occs(backend, cal)] == before[:nth])
    assert [x.start for x in occs(backend, cal)] == before[:nth]
    assert bool(backend.snapshot(cal.uid, o.event.uid)[2]) == (nth > 0)
    backend.restore(snap)
    settle(backend, lambda: [x.start for x in occs(backend, cal)] == before)
    assert [x.start for x in occs(backend, cal)] == before


def move(backend, cal, o, days, scope, calendar=None):
    """As Window.move_occurrence, waiting until the calendar has settled."""
    by = timedelta(days=days)
    edited = o.event.clone(start=o.start + by, end=o.end + by, calendar=calendar or cal.uid)
    edited.set_rule(backend.series(o).rule())
    edited.uid, edited.raw = o.event.uid, o.event.raw
    added = backend.save(o, edited, scope)
    settle(backend, lambda: False, timeout=0.4)
    return added


@pytest.mark.parametrize("by", [1, -1])
def test_weekly_series_to_another_weekday(backend, cal, by):
    """Every Monday, Wednesday and Friday, dragged one day over: the others follow, and
    no stray occurrence is left behind."""
    standup(backend, cal)
    before = [o.start for o in occs(backend, cal)]
    move(backend, cal, occs(backend, cal)[4], by, Scope.FUTURE)
    shift = timedelta(days=by)
    assert [o.start for o in occs(backend, cal)] == before[:4] + [s + shift for s in before[4:]]
    for o in occs(backend, cal)[::-1]:
        if o.start >= before[4] + shift:
            backend.remove(o, Scope.ALL)
            settle(backend, lambda: len(occs(backend, cal)) == 4)
            break
    move(backend, cal, occs(backend, cal)[2], by, Scope.ALL)
    assert [o.start for o in occs(backend, cal)] == [s + shift for s in before[:4]]


def test_two_of_the_same_series_moved_this_time_in_one_step(backend, cal):
    """Several events dragged together: planned before either is written, as the window
    does it. The second must not undo the first, and undoing puts both back."""
    standup(backend, cal)
    before = occs(backend, cal)
    snapshot = backend.snapshot(cal.uid, before[1].event.uid)
    ops = []
    for o in (before[1], before[3]):
        edited = o.event.clone(start=o.start + timedelta(hours=2), end=o.end + timedelta(hours=2))
        edited.set_rule(backend.series(o).rule())
        edited.uid, edited.raw = o.event.uid, o.event.raw
        ops.append(backend.plan_save(o, edited, Scope.THIS))
    with backend.batch([cal.uid]):
        for op in ops:
            op()
    expected = [o.start + timedelta(hours=2 if i in (1, 3) else 0) for i, o in enumerate(before)]
    settle(backend, lambda: [o.start for o in occs(backend, cal)] == expected)
    assert [o.start for o in occs(backend, cal)] == expected
    backend.plan_restore_all([snapshot])()
    settle(backend, lambda: [o.start for o in occs(backend, cal)] == [o.start for o in before])
    assert [o.start for o in occs(backend, cal)] == [o.start for o in before]


def test_monthly_series_to_another_day(backend, cal, kind):
    """The second Wednesday becomes the third Thursday, also for the deleted and the edited one."""
    start = datetime(2026, 9, 9, 9)
    rule = {"freq": Freq.MONTHLY, "byday": [(2, 2)], "until": date(2027, 2, 28)}
    backend.create(cal.uid, Event("Review", start, start + timedelta(hours=1), **rule))
    span = (datetime(2026, 9, 1), datetime(2027, 4, 1))

    def shown():
        return backend.occurrences(*span, calendars=[cal])

    settle(backend, lambda: len(shown()) == 6)
    backend.remove(shown()[2], Scope.THIS)  # 11 November
    settle(backend, lambda: len(shown()) == 5)
    if kind == "file":
        o = shown()[2]  # 9 December
        backend.save(o, o.event.clone(title="Edited", start=o.start, end=o.end), Scope.THIS)
        settle(backend, lambda: any(x.event.title == "Edited" for x in shown()))
    move(backend, cal, shown()[1], 1, Scope.ALL)  # 14 October to the 15th
    december = "12-09" if kind == "file" else "12-17"  # edited on its own: it stays
    assert [o.start.strftime("%m-%d") for o in shown()] == ["09-17", "10-15", december, "01-21", "02-18"]


def test_series_to_another_calendar_and_day(backend, cal, kind):
    if kind != "file":
        pytest.skip("Evolution's calendars place edited occurrences by themselves")
    other = new_calendar(backend, "file", "Other", "#3584e4")
    standup(backend, cal)
    backend.remove(occs(backend, cal)[1], Scope.THIS)
    settle(backend, lambda: len(occs(backend, cal)) == 9)
    o = occs(backend, cal)[2]
    backend.save(o, o.event.clone(title="Edited", start=o.start, end=o.end), Scope.THIS)
    settle(backend, lambda: occs(backend, cal, "Edited"))
    before = [o.start for o in occs(backend, cal)]
    move(backend, cal, occs(backend, cal)[3], 1, Scope.ALL, calendar=other.uid)
    after = [s if i == 2 else s + timedelta(days=1) for i, s in enumerate(before)]
    assert occs(backend, cal) == [] and [o.start for o in occs(backend, other)] == after


@pytest.fixture
def one_different(backend, cal):
    """A weekly meeting, whose second time is in another room, longer and an hour later."""
    start = datetime(2026, 10, 15, 10)
    meeting = Event("Standup", start, start + timedelta(hours=1), location="Room 4", notes="Agenda")
    meeting.reminders = [10]
    meeting.attendees = [Attendee("sam@example.com", "Sam")]
    backend.create(cal.uid, meeting.set_rule({"freq": Freq.WEEKLY, "count": 5}))
    settle(backend, lambda: len(occs(backend, cal)) == 5)
    o = occs(backend, cal)[1]
    edited = o.event.clone(title="With Ana", location="Room 9", notes="", reminders=[], attendees=[])
    edited.start, edited.end = o.start + timedelta(hours=1), o.end + timedelta(hours=2)
    backend.save(o, edited, Scope.THIS)
    settle(backend, lambda: occs(backend, cal, "With Ana"))
    return occs(backend, cal, "With Ana")[0]


def details(o):
    ev = o.event.load_people()
    return (f"{o.start:%m-%d %H:%M}", f"{o.end:%H:%M}", ev.title, ev.location), (
        *(ev.notes, ev.reminders, [a.email for a in ev.attendees]),
    )


SAID = ("Agenda", [10], ["sam@example.com"])  # by the others


def with_changes(backend, o, changes):
    edited = o.event.clone(**{"start": o.start, "end": o.end} | changes)
    edited.calendar = changes.get("calendar", o.event.calendar)
    edited.set_rule(backend.series(o).rule())
    edited.uid, edited.raw = o.event.uid, o.event.raw
    return edited


def change(backend, o, scope, **changes):
    return backend.save(o, with_changes(backend, o, changes), scope)


def test_a_different_one_moved_with_all_others(backend, cal, one_different):
    """They move as far as it did, and stay as they are otherwise. So does it."""
    hour = timedelta(hours=1)
    o = one_different
    change(backend, o, Scope.ALL, start=o.start + hour, end=o.end + hour)
    settle(backend, lambda: [x.start.hour for x in occs(backend, cal)] == [11, 12, 11, 11, 11])
    first, different, *rest = [details(x) for x in occs(backend, cal)]
    assert first == (("10-15 11:00", "12:00", "Standup", "Room 4"), SAID)
    assert different == (("10-22 12:00", "14:00", "With Ana", "Room 9"), ("", [], []))
    assert [x[0][0] for x in rest] == ["10-29 11:00", "11-05 11:00", "11-12 11:00"]
    assert {(x[0][2:], str(x[1])) for x in rest} == {(("Standup", "Room 4"), str(SAID))}


def test_a_different_one_renamed_with_all_others(backend, cal, one_different):
    """Only the name was changed, so only that changes for the others."""
    change(backend, one_different, Scope.ALL, title="Sync")
    settle(backend, lambda: len(occs(backend, cal, "Sync")) == 5)
    first, different, *rest = [details(x) for x in occs(backend, cal)]
    assert first == (("10-15 10:00", "11:00", "Sync", "Room 4"), SAID)
    assert different == (("10-22 11:00", "13:00", "Sync", "Room 9"), ("", [], []))
    assert {(x[0][0][6:], *x[0][1:], str(x[1])) for x in rest} == {
        ("10:00", "11:00", "Sync", "Room 4", str(SAID))
    }


def test_a_different_one_changed_with_the_following(backend, cal, one_different):
    change(backend, one_different, Scope.FUTURE, title="Sync")
    settle(backend, lambda: len(occs(backend, cal, "Sync")) == 4 and len(occs(backend, cal)) == 5)
    first, different, *rest = [details(x) for x in occs(backend, cal)]
    assert first == (("10-15 10:00", "11:00", "Standup", "Room 4"), SAID)
    assert different == (("10-22 11:00", "13:00", "Sync", "Room 9"), ("", [], []))
    assert [x[0][0] for x in rest] == ["10-29 10:00", "11-05 10:00", "11-12 10:00"]
    assert {(*x[0][1:], str(x[1])) for x in rest} == {("11:00", "Sync", "Room 4", str(SAID))}


def test_a_different_one_made_all_day_with_all_others(backend, cal, one_different):
    start = datetime(2026, 10, 23)  # and a day later
    change(
        *(backend, one_different, Scope.ALL),
        **{"start": start, "end": start + timedelta(days=1), "all_day": True, "tzid": None},
    )
    settle(backend, lambda: [x.event.all_day for x in occs(backend, cal)] == [True] * 5)
    found = [(f"{x.start:%m-%d}", x.end - x.start, x.event.title) for x in occs(backend, cal)]
    day = timedelta(days=1)
    assert found == [
        *(("10-16", day, "Standup"), ("10-23", day, "With Ana"), ("10-30", day, "Standup")),
        *(("11-06", day, "Standup"), ("11-13", day, "Standup")),
    ]


def test_a_different_one_to_another_calendar(backend, cal, kind, one_different):
    other = new_calendar(backend, "file", "Another", "#3584e4")
    before = [details(x) for x in occs(backend, cal)]
    change(backend, one_different, Scope.ALL, calendar=other.uid)
    settle(backend, lambda: len(occs(backend, other)) == 5 and not occs(backend, cal))
    assert occs(backend, cal) == [] and [details(x) for x in occs(backend, other)] == before


def planned(backend, o, scope, **changes):
    """change(), but not written yet."""
    return backend.plan_save(o, with_changes(backend, o, changes), scope)


@pytest.mark.parametrize("away", [False, True])
def test_a_change_still_being_written_is_kept_when_all_change(backend, cal, one_different, away):
    """The disk or a server is slow: another one was changed on its own just before, and
    that isn't stored yet when all of them are changed, or moved to another calendar."""
    there = new_calendar(backend, "file", "Another", "#3584e4") if away else cal
    first = planned(backend, occs(backend, cal)[3], Scope.THIS, title="Mine")
    then = planned(backend, one_different, Scope.ALL, location="Room 1", calendar=there.uid)
    first()
    then()
    settle(backend, lambda: occs(backend, there, "Mine") and len(occs(backend, there, "With Ana")) == 1)
    titles = ["Standup", "With Ana", "Standup", "Mine", "Standup"]
    assert [x.event.title for x in occs(backend, there)] == titles


def test_all_moved_from_another_than_the_different_one(backend, cal, one_different):
    """The different one still takes the place of its own: it doesn't show beside it."""
    o, hour = occs(backend, cal)[3], timedelta(hours=1)
    change(backend, o, Scope.ALL, start=o.start + hour, end=o.end + hour)
    settle(backend, lambda: [x.start.hour for x in occs(backend, cal)] == [11] * 5)
    days = [f"{x.start:%m-%d %H} {x.event.title}" for x in occs(backend, cal)]
    assert days[:2] == ["10-15 11 Standup", "10-22 11 With Ana"] and len(days) == 5


@pytest.mark.parametrize("away", [False, True])
@pytest.mark.parametrize("nth", [0, 1])
@pytest.mark.parametrize("later", [0, 2])
def test_all_changed_twice_before_the_first_is_stored(backend, cal, one_different, away, nth, later):
    """The first one moved the series, so the second finds the different one elsewhere."""
    there, hour = new_calendar(backend, "file", "Another", "#3584e4") if away else cal, timedelta(hours=1)
    o, different = occs(backend, cal)[nth], one_different
    first = planned(backend, o, Scope.ALL, start=o.start + hour, end=o.end + hour)
    times = {"start": different.start + later * hour, "end": different.end + later * hour}
    then = planned(backend, different, Scope.ALL, location="Room 1", calendar=there.uid, **times)
    first()
    then()
    expected = [(10 + later, "Standup"), (11 + later, "With Ana"), *[(10 + later, "Standup")] * 3]
    settle(backend, lambda: [(x.start.hour, x.event.title) for x in occs(backend, there)] == expected)
    assert [(x.start.hour, x.event.title) for x in occs(backend, there)] == expected


@pytest.fixture
def named_in_utc(backend, cal):
    """A weekly meeting at 10 in Toronto. Another app changed its second time, and wrote in
    UTC which one that is."""
    made = []
    for more in (
        "SUMMARY:Standup\nDTSTART;TZID=America/Toronto:20261015T100000\n"
        "DTEND;TZID=America/Toronto:20261015T110000\nRRULE:FREQ=WEEKLY;COUNT=5\n",
        "SUMMARY:With Ana\nRECURRENCE-ID:20261022T140000Z\n"
        "DTSTART;TZID=America/Toronto:20261022T110000\nDTEND;TZID=America/Toronto:20261022T120000\n",
    ):
        made.append(I.Component.new_from_string(f"BEGIN:VEVENT\nUID:utc\n{more}END:VEVENT\n"))
    cal.client.add_timezone_sync(I.Timezone.get_builtin_timezone("America/Toronto"), None)
    backend._put(cal.client, made)
    settle(backend, lambda: len(occs(backend, cal)) == 5 and occs(backend, cal, "With Ana"))
    return occs(backend, cal, "With Ana")[0]


@pytest.mark.parametrize("scope", [Scope.THIS, Scope.ALL, Scope.FUTURE])
@pytest.mark.parametrize("later", [0, 1])
def test_one_named_in_utc_still_takes_its_place(backend, cal, named_in_utc, scope, later):
    """Otherwise both would show. The others stay at 10, or 11, when the clocks change."""
    o, hour = named_in_utc, timedelta(hours=later)
    change(backend, o, scope, title="Sync", start=o.start + hour, end=o.end + hour)
    n = {Scope.THIS: 1, Scope.ALL: 5, Scope.FUTURE: 4}[scope]
    settle(backend, lambda: len(occs(backend, cal, "Sync")) == n and len(occs(backend, cal)) == 5)
    days = ["10-15", "10-22", "10-29", "11-05", "11-12"]
    assert [f"{x.start:%m-%d}" for x in occs(backend, cal)] == days
    before, after = 10 + (later if scope == Scope.ALL else 0), 10 + (later if scope != Scope.THIS else 0)
    assert [x.start.hour for x in occs(backend, cal)] == [before, 11 + later, after, after, after]


def test_one_of_a_series_in_utc_is_changed(backend, cal):
    start = datetime(2026, 10, 15, 10)
    meeting = Event("Standup", start, start + timedelta(hours=1), tzid="UTC")
    backend.create(cal.uid, meeting.set_rule({"freq": Freq.WEEKLY, "count": 3}))
    settle(backend, lambda: len(occs(backend, cal)) == 3)
    change(backend, occs(backend, cal)[1], Scope.THIS, title="With Ana")
    settle(backend, lambda: occs(backend, cal, "With Ana"))
    assert [x.event.title for x in occs(backend, cal)] == ["Standup", "With Ana", "Standup"]


@pytest.mark.parametrize("scope", [Scope.ALL, Scope.FUTURE])
def test_all_day_ones_stay_on_their_day_when_one_with_a_time_moves(backend, cal, scope):
    start, day, hour = datetime(2026, 10, 15), timedelta(days=1), timedelta(hours=1)
    off = Event("Off", start, start + day, all_day=True)
    backend.create(cal.uid, off.set_rule({"freq": Freq.WEEKLY, "count": 4}))
    settle(backend, lambda: len(occs(backend, cal)) == 4)
    o, at = occs(backend, cal)[1], datetime(2026, 10, 22, 14)
    change(backend, o, Scope.THIS, title="Half", all_day=False, start=at, end=at + hour)
    settle(backend, lambda: occs(backend, cal, "Half"))
    o = occs(backend, cal, "Half")[0]
    change(backend, o, scope, start=o.start - hour, end=o.end - hour)
    times = ["10-15 00", "10-22 13", "10-29 00", "11-05 00"]
    settle(backend, lambda: sorted(f"{x.start:%m-%d %H}" for x in occs(backend, cal)) == times)
    assert sorted(f"{x.start:%m-%d %H}" for x in occs(backend, cal)) == times


def test_all_day_and_back_keeps_deleted_occurrences(backend, cal):
    standup(backend, cal)
    backend.remove(occs(backend, cal)[1], Scope.THIS)
    pump(backend, lambda: len(occs(backend, cal)) == 9)
    days = [o.start.date() for o in occs(backend, cal)]
    for all_day in (True, False):
        o = occs(backend, cal)[2]
        start = datetime.combine(o.start.date(), datetime.min.time()) + timedelta(hours=0 if all_day else 14)
        end = start + (timedelta(days=1) if all_day else timedelta(hours=1))
        edited = o.event.clone(start=start, end=end, all_day=all_day, tzid=None)
        edited.set_rule(backend.series(o).rule())
        backend.save(o, edited, Scope.ALL)
        settle(backend, lambda a=all_day: {x.event.all_day for x in occs(backend, cal)} == {a})
        assert [x.start.date() for x in occs(backend, cal)] == days


def test_delete_one_occurrence_then_undo(backend, cal):
    all_ = standup(backend, cal)
    snap = backend.snapshot(cal.uid, all_[0].event.uid)
    backend.remove(all_[3], Scope.THIS)
    pump(backend, lambda: len(occs(backend, cal)) == 9)
    backend.restore(snap)
    pump(backend, lambda: len(occs(backend, cal)) == 10)


def deleted(backend, occ, scope):
    """Delete occ as the window does: kept first."""
    kept = backend.plan_keep(occ, scope)()
    backend.remove(occ, scope)
    return kept


def undelete(backend, entry, calendar_uid=None):
    op, snapshots = backend.plan_undelete(entry, calendar_uid or entry.calendar)
    op()
    return snapshots


def days(backend, cal):
    return [(o.start.day, o.event.title) for o in occs(backend, cal)]


def test_undo_right_after_a_change_can_be_redone(backend, cal):
    """Before the calendar reported the change: what counts is what's stored."""
    [occ, *_rest] = standup(backend, cal)
    snap = backend.snapshot(cal.uid, occ.event.uid)
    backend.remove(occ, Scope.ALL)
    [before] = backend.plan_restore_all([snap])()  # undo; nothing was shown in between
    assert before == (cal.uid, occ.event.uid, [])
    pump(backend, lambda: len(occs(backend, cal)) == 10)
    [after] = backend.plan_restore_all([before])()  # redo
    settle(backend, lambda: not occs(backend, cal))
    assert occs(backend, cal) == [] and after[2]


def test_undo_leaves_what_changed_since(backend, cal):
    [occ, *_rest] = standup(backend, cal)
    before, left = [backend.snapshot(cal.uid, occ.event.uid)], {}
    backend.save(occ, occ.event.clone(title="Standup 2", start=occ.start, end=occ.end), Scope.ALL)
    backend.note(before, left)
    pump(backend, lambda: {o.event.title for o in occs(backend, cal)} == {"Standup 2"})
    now = backend.plan_restore_all(before, left, anyway=False)()  # as Din left it
    pump(backend, lambda: {o.event.title for o in occs(backend, cal)} == {"Standup"})
    [occ, *_rest] = occs(backend, cal)
    backend.save(occ, occ.event.clone(title="Standup 3", start=occ.start, end=occ.end), Scope.ALL)
    with pytest.raises(ChangedError):
        backend.plan_restore_all(now, left, anyway=False)()
    pump(backend, lambda: {o.event.title for o in occs(backend, cal)} == {"Standup 3"})


def test_restore_a_whole_series_with_its_changed_occurrence(backend, cal):
    series = standup(backend, cal)
    backend.save(
        series[2],
        series[2].event.clone(title="Standup, long", start=series[2].start, end=series[2].end),
        Scope.THIS,
    )
    pump(backend, lambda: occs(backend, cal, "Standup, long"))
    before = days(backend, cal)
    entry = deleted(backend, occs(backend, cal)[4], Scope.ALL)
    pump(backend, lambda: not occs(backend, cal))
    snapshots = undelete(backend, entry)
    pump(backend, lambda: len(occs(backend, cal)) == 10)
    assert days(backend, cal) == before
    with pytest.raises(FileExistsError):  # it's there: never over it
        backend.plan_undelete(entry, cal.uid)
    backend.restore(snapshots[0])  # undoing the restore
    pump(backend, lambda: not occs(backend, cal))


@pytest.mark.parametrize("changed", [False, True])
def test_restore_this_occurrence_keeps_later_changes(backend, cal, changed):
    series = standup(backend, cal)
    if changed:
        one = series[1].event.clone(title="Standup, short", start=series[1].start, end=series[1].end)
        backend.save(series[1], one, Scope.THIS)
        pump(backend, lambda: occs(backend, cal, "Standup, short"))
    entry = deleted(backend, occs(backend, cal)[1], Scope.THIS)
    pump(backend, lambda: len(occs(backend, cal)) == 9)
    now = occs(backend, cal)[3]  # the series is renamed after that
    backend.save(now, backend.series(now).clone(title="Standup!", start=now.start, end=now.end), Scope.ALL)
    pump(backend, lambda: len(occs(backend, cal, "Standup!")) == 9)
    [snapshot] = undelete(backend, entry)
    want = [
        (21, "Standup!"),
        (23, "Standup, short" if changed else "Standup!"),
        (25, "Standup!"),
    ]
    pump(backend, lambda: len(occs(backend, cal)) == 10 and days(backend, cal)[:3] == want)
    assert len({o.event.uid for o in occs(backend, cal)}) == 1  # still one series
    backend.restore(snapshot)
    pump(backend, lambda: len(occs(backend, cal)) == 9)


def test_restore_an_occurrence_whose_series_is_gone(backend, cal):
    series = standup(backend, cal)
    entry = deleted(backend, series[1], Scope.THIS)
    pump(backend, lambda: len(occs(backend, cal)) == 9)
    backend.remove(occs(backend, cal)[0], Scope.ALL)
    pump(backend, lambda: not occs(backend, cal))
    undelete(backend, entry)
    pump(backend, lambda: occs(backend, cal))
    [one] = occs(backend, cal)
    assert (one.start, one.end) == (datetime(2026, 9, 23, 9), datetime(2026, 9, 23, 9, 30))
    assert not one.event.is_recurring and one.event.uid != entry.uid


def test_restore_an_occurrence_the_rule_has_no_place_for(backend, cal):
    """The series moved to other days since: it comes back on its own."""
    series = standup(backend, cal)
    entry = deleted(backend, series[1], Scope.THIS)
    pump(backend, lambda: len(occs(backend, cal)) == 9)
    first = occs(backend, cal)[0]
    edited = backend.series(first).clone(
        byday=[(1, 0)], start=first.start + timedelta(days=1), end=first.end + timedelta(days=1)
    )
    backend.save(first, edited, Scope.ALL)
    pump(backend, lambda: all(o.start.weekday() == 1 for o in occs(backend, cal)))
    n = len(occs(backend, cal))
    undelete(backend, entry)
    pump(backend, lambda: len(occs(backend, cal)) == n + 1)
    assert datetime(2026, 9, 23, 9) in [o.start for o in occs(backend, cal)]


def test_restore_this_and_following(backend, cal):
    series = standup(backend, cal)
    late = series[6].event.clone(title="Standup, late", start=series[6].start, end=series[6].end)
    backend.save(series[6], late, Scope.THIS)
    pump(backend, lambda: occs(backend, cal, "Standup, late"))
    before = days(backend, cal)
    entry = deleted(backend, occs(backend, cal)[4], Scope.FUTURE)
    pump(backend, lambda: len(occs(backend, cal)) == 4)
    [snapshot] = undelete(backend, entry)
    pump(backend, lambda: len(occs(backend, cal)) == 10)
    assert days(backend, cal) == before
    backend.restore(snapshot)
    pump(backend, lambda: len(occs(backend, cal)) == 4)


def test_following_from_a_changed_occurrence_keeps_the_rule(backend, cal):
    series = standup(backend, cal)
    moved = series[4].event.clone(
        title="Moved", start=series[4].start + timedelta(hours=5), end=series[4].end + timedelta(hours=5)
    )
    backend.save(series[4], moved, Scope.THIS)
    pump(backend, lambda: occs(backend, cal, "Moved"))
    before = days(backend, cal)
    times = [o.start for o in occs(backend, cal)]
    entry = deleted(backend, occs(backend, cal, "Moved")[0], Scope.FUTURE)
    pump(backend, lambda: len(occs(backend, cal)) == 4)
    undelete(backend, entry)
    pump(backend, lambda: len(occs(backend, cal)) == 10)
    assert days(backend, cal) == before and [o.start for o in occs(backend, cal)] == times


def test_restore_in_another_calendar_with_its_own_time_zone(backend, cal, kind):
    text = """BEGIN:VCALENDAR\r
VERSION:2.0\r
BEGIN:VTIMEZONE\r
TZID:Office Time\r
BEGIN:STANDARD\r
DTSTART:19700101T000000\r
TZOFFSETFROM:+0300\r
TZOFFSETTO:+0300\r
END:STANDARD\r
END:VTIMEZONE\r
BEGIN:VEVENT\r
UID:office\r
SUMMARY:Office\r
X-KEEP:me\r
DTSTART;TZID=Office Time:20260924T120000\r
DTEND;TZID=Office Time:20260924T130000\r
END:VEVENT\r
END:VCALENDAR\r
"""
    backend.import_text(cal.uid, text)
    pump(backend, lambda: occs(backend, cal))
    [occ] = occs(backend, cal)
    entry = deleted(backend, occ, Scope.ALL)
    other = new_calendar(backend, kind, "Other", "#e01b24")
    undelete(backend, entry, other.uid)
    pump(backend, lambda: occs(backend, other))
    [back] = occs(backend, other)
    assert back.start == occ.start
    assert "X-KEEP:me" in back.event.raw.as_ical_string()


def test_restore_a_task(backend):
    tasks = backend.connect_calendar_sync(backend.add_local_calendar("Errands", "#3a944a", kind="tasks"))
    uid = backend.plan_create_task(tasks.uid, Task("Buy milk", due=date(2026, 9, 24)))()
    find = lambda: [t for t in backend.tasks() if t.uid == uid]  # noqa: E731
    pump(backend, find)
    [task] = find()
    entry = backend.plan_keep_task(task)()
    backend.plan_remove_task(task)()
    pump(backend, lambda: not find())
    undelete(backend, entry)
    pump(backend, find)
    assert (find()[0].title, find()[0].due) == ("Buy milk", date(2026, 9, 24))


def test_move_to_other_calendar(backend, cal, kind):
    other = new_calendar(backend, kind, "Other", "#e62d42")
    backend.create(cal.uid, Event("Dentist", datetime(2026, 10, 1, 8), datetime(2026, 10, 1, 9)))
    pump(backend, lambda: occs(backend, cal))
    o = occs(backend, cal)[0]
    backend.save(o, o.event.clone(calendar=other.uid), Scope.ALL)
    pump(backend, lambda: not occs(backend, cal) and occs(backend, other))
    assert occs(backend, other)[0].color == "#e62d42"


def test_export_import_roundtrip(backend, cal):
    standup(backend, cal)
    text = backend.export_text([cal])
    target = new_calendar(backend, "file", "Imported", "#9141ac")
    assert backend.import_text(target.uid, text) == 1
    pump(backend, lambda: len(occs(backend, target)) == 10)


def _ics(numbers, edited=False) -> str:
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//test//EN"]
    for n in numbers:
        day = datetime(2026, 9, 1) + timedelta(hours=n)
        lines += [
            "BEGIN:VEVENT",
            f"UID:bulk-{n}",
            f"SUMMARY:Bulk {n}",
            "DTSTAMP:20260101T000000Z",
            f"DTSTART:{day:%Y%m%dT%H%M%S}",
            f"DTEND:{day + timedelta(minutes=30):%Y%m%dT%H%M%S}",
            "END:VEVENT",
        ]
    lines += [
        "BEGIN:VEVENT",
        "UID:bulk-weekly",
        "SUMMARY:Weekly",
        "DTSTAMP:20260101T000000Z",
        "DTSTART:20260901T080000",
        "DTEND:20260901T090000",
        "RRULE:FREQ=WEEKLY;COUNT=4",
        "END:VEVENT",
    ]
    if edited:  # the second one moved to the afternoon
        lines += [
            "BEGIN:VEVENT",
            "UID:bulk-weekly",
            "SUMMARY:Weekly (moved)",
            "DTSTAMP:20260101T000000Z",
            "RECURRENCE-ID:20260908T080000",
            "DTSTART:20260908T150000",
            "DTEND:20260908T160000",
            "END:VEVENT",
        ]
    return "\r\n".join(lines + ["END:VCALENDAR", ""])


def test_next_time(backend, cal):
    now = datetime(2026, 11, 25, 14, 0)
    add = [
        Event("Over", datetime(2026, 11, 1, 9), datetime(2026, 11, 1, 10)),
        Event("On now", datetime(2026, 11, 25, 13), datetime(2026, 11, 25, 15)),
        Event("Leap day", datetime(2024, 2, 29), datetime(2024, 3, 1), all_day=True, freq=Freq.YEARLY),
        Event("Next New Year", datetime(2020, 1, 1), datetime(2020, 1, 2), all_day=True, freq=Freq.YEARLY),
    ]
    uids = [backend.plan_create(cal.uid, ev)() for ev in add]
    pump(backend, lambda: all(uid in cal.items for uid in uids))
    found = [backend.next_time(cal.uid, uid, now) for uid in uids]
    assert found[0] is None
    assert [o.start for o in found[1:]] == [add[1].start, datetime(2028, 2, 29), datetime(2027, 1, 1)]
    assert backend.next_time(cal.uid, "gone", now) is None
    assert backend.next_time("gone", uids[1], now) is None


def test_import_many_and_again(backend, cal):
    assert backend.import_text(cal.uid, _ics(range(450), edited=True)) == 451
    pump(backend, lambda: any(o.event.title == "Weekly (moved)" for o in occs(backend, cal)))
    weekly = [(o.event.title, o.start) for o in occs(backend, cal) if "Weekly" in o.event.title]
    # The edited instance (in floating time, as some apps export) replaces the original.
    assert weekly == [
        ("Weekly", datetime(2026, 9, 1, 8)),
        ("Weekly (moved)", datetime(2026, 9, 8, 15)),
        ("Weekly", datetime(2026, 9, 15, 8)),
        ("Weekly", datetime(2026, 9, 22, 8)),
    ]
    assert len(occs(backend, cal)) == 454
    # Importing again, with some new events: nothing doubles, the new ones arrive.
    assert backend.import_text(cal.uid, _ics(range(400, 500))) == 101
    pump(backend, lambda: len(occs(backend, cal)) == 504)
    titles = [o.event.title for o in occs(backend, cal)]
    assert len(titles) == 504 and titles.count("Bulk 420") == 1


def test_calendars_shown_again_at_once_stay_shown(backend):
    """What Evolution says of hiding them comes after they're shown again."""
    cals = [new_calendar(backend, "eds", f"Again {n}", "#3584e4") for n in range(15)]
    for cal in cals:
        backend.set_visible(cal, False)
        sleep(0.001)
        backend.set_visible(cal, True)
        backend.set_color(cal, "#e01b24")
    pump(backend, lambda: not backend._source_changes)
    assert [(cal.visible, cal.color) for cal in cals] == [(True, "#e01b24")] * 15


def test_a_second_change_is_written_at_once(backend, monkeypatch):
    """Din may quit right after it."""
    cal, written = new_calendar(backend, "eds", "Twice", "#3584e4"), []
    real = type(cal.source).write
    monkeypatch.setattr(
        type(cal.source), "write", lambda source, *args: (written.append(cal.color), real(source, *args))
    )
    backend.set_visible(cal, False)
    backend.set_color(cal, "#e01b24")
    assert written == ["#3584e4", "#e01b24"]
    pump(backend, lambda: not backend._source_changes)
    assert not cal.visible and cal.color == "#e01b24"


def test_hidden_calendar_is_skipped(backend, cal):
    backend.create(cal.uid, Event("Secret", datetime(2026, 9, 24, 12), datetime(2026, 9, 24, 13)))
    pump(backend, lambda: occs(backend, cal))
    backend.set_visible(cal, False)
    assert not [
        o for o in backend.occurrences(*RANGE) if o.event.title == "Secret" and o.event.calendar == cal.uid
    ]
    backend.set_visible(cal, True)
    # Evolution's word that it was hidden can come after it's shown again, for a moment:
    # what counts is how it is once Din has stopped looking after it.
    pump(backend, lambda: cal.uid not in backend._source_changes)
    assert [o for o in backend.occurrences(*RANGE) if o.event.calendar == cal.uid]


class FakeApp:
    def __init__(self):
        self.sent = []

    def send_notification(self, nid, note):
        self.sent.append(nid)

    def withdraw_notification(self, nid):
        pass


def test_reminders_fire_and_catch_up(backend, cal, tmp_path, monkeypatch):
    from din import reminders
    from din.config import Config

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    now = datetime.now().replace(second=0, microsecond=0)
    # Due now, and one that came due an hour ago while "Din was closed".
    backend.create(
        cal.uid, Event("Soon", now + timedelta(minutes=10), now + timedelta(minutes=40), reminders=[10])
    )
    backend.create(cal.uid, Event("Earlier", now - timedelta(minutes=30), now, reminders=[30]))
    pump(
        backend,
        lambda: (
            len(backend.occurrences(now - timedelta(days=1), now + timedelta(days=1), calendars=[cal])) == 2
        ),
    )
    config = Config()
    config["reminders-checked"] = (now - timedelta(hours=2)).isoformat()
    app = FakeApp()
    service = reminders.ReminderService(app, backend, config)
    service._ready = True
    service.desktop._evolution = False
    due = service.check()
    assert sorted(o.event.title for o in due if o.event.calendar == cal.uid) == ["Earlier", "Soon"]
    assert service.check() == []  # nothing fires twice


def test_subscribe_keeps_encoded_link(backend):
    url = "https://example.com/cal/en.usa%23holiday%40group/basic.ics?a=1%202"
    uid = backend.subscribe(url, "Encoded", "#3584e4")
    from gi.repository import EDataServer as E

    pump(backend, lambda: backend.registry.ref_source(uid) is not None)  # saved in the background
    source = backend.registry.ref_source(uid)
    webdav = source.get_extension(E.SOURCE_EXTENSION_WEBDAV_BACKEND)
    assert webdav.dup_uri().to_string() == url  # no "#", no ":80"


@pytest.mark.parametrize("kind", ["eds"], indirect=True)
def test_no_long_wait_for_a_server(backend, cal, monkeypatch):
    """Without internet, a subscription's stored events are shown soon, not after half a minute."""
    waits = []
    monkeypatch.setattr(ECal.Client, "connect", lambda _source, _type, seconds, *_more: waits.append(seconds))
    backend._connect(cal)
    assert len(waits) == 1 and 0 < waits[0] <= 5


@pytest.mark.parametrize("kind", ["eds"], indirect=True)
def test_events_can_be_changed_once_the_server_said_so(backend, cal, monkeypatch):
    with monkeypatch.context() as before:
        before.setattr(type(cal.client), "is_readonly", lambda _client: True)
        backend.create(cal.uid, Event("Lunch", datetime(2026, 9, 24, 12), datetime(2026, 9, 24, 13)))
        pump(backend, lambda: occs(backend, cal))
        assert occs(backend, cal)[0].event.readonly
    cal.client.notify("readonly")
    settle(backend, lambda: not occs(backend, cal)[0].event.readonly)
    [lunch] = occs(backend, cal)
    assert lunch.event.title == "Lunch" and not lunch.event.readonly


OFFICE = """BEGIN:VTIMEZONE
TZID:Office Time
BEGIN:STANDARD
DTSTART:19701101T020000
TZOFFSETFROM:+0300
TZOFFSETTO:+0300
END:STANDARD
END:VTIMEZONE"""


@pytest.mark.parametrize("kind", ["eds"], indirect=True)
def test_events_wait_for_their_own_time_zone_and_din_doesnt(backend, cal, monkeypatch):
    """Evolution can take half a minute to tell it, while it waits for a server."""
    zone, asked = I.Timezone.new(), []
    assert zone.set_component(I.Component.new_from_string(OFFICE))
    client = SimpleNamespace(
        is_readonly=lambda: False,
        get_timezone=lambda tzid, _stop, then, *data: asked.append((tzid, then, data)),
        get_timezone_finish=lambda _result: (True, zone),
    )
    monkeypatch.setattr(cal, "client", client)

    def comp(uid, tzid, title):
        return I.Component.new_from_string(
            f"BEGIN:VEVENT\nUID:{uid}\nSUMMARY:{title}\nDTSTART;TZID={tzid}:20260924T120000\n"
            f"DTEND;TZID={tzid}:20260924T130000\nEND:VEVENT"
        )

    known, theirs, gone = comp("a", "Europe/Berlin", "Known"), comp("b", "Office Time", "Old"), "c"
    backend._came(cal, [known, theirs, comp(gone, "Office Time", "Gone")])
    assert [o.event.title for o in occs(backend, cal)] == ["Known"] and [a[0] for a in asked] == [
        "Office Time"
    ]
    backend._came(cal, [comp("b", "Office Time", "New")])  # changed, and another deleted, meanwhile
    backend._forget(cal, [SimpleNamespace(get_uid=lambda: gone, get_rid=lambda: None)])
    assert len(asked) == 1
    [(_tzid, then, data)] = asked
    then(client, None, *data)
    assert sorted(o.event.title for o in occs(backend, cal)) == ["Known", "New"] and not cal.held
    [new] = occs(backend, cal, "New")
    assert new.start == ical.from_zone(datetime(2026, 9, 24, 9), "UTC")  # three hours ahead of it
    backend._came(cal, [comp("d", "Office Time", "Later")])
    assert occs(backend, cal, "Later") and len(asked) == 1  # it's known now


def test_tasks(backend):
    from datetime import date as d

    from din.model.models import Task

    uid = backend.add_local_calendar("Chores", "#3a944a", kind="tasks")
    tl = backend.connect_calendar_sync(uid)
    assert tl.kind == "tasks" and tl in backend.writable_task_lists()
    task_uid = backend.plan_create_task(uid, Task("Buy milk", due=d(2026, 9, 25)))()
    pump(backend, lambda: any(t.uid == task_uid for t in backend.tasks()))
    task = next(t for t in backend.tasks() if t.uid == task_uid)
    snap = backend.snapshot(uid, task_uid)
    task.done = True
    backend.plan_save_task(task)()
    pump(backend, lambda: next(t for t in backend.tasks() if t.uid == task_uid).done)
    assert backend.tasks()[-1].uid == task_uid  # finished tasks sort last
    backend.plan_remove_task(task)()
    pump(backend, lambda: not any(t.uid == task_uid for t in backend.tasks()))
    backend.restore(snap)  # undo brings back the unfinished task
    pump(backend, lambda: any(t.uid == task_uid and not t.done for t in backend.tasks()))


def test_steps_and_undo(backend):
    from din.model.models import Task

    lists = [backend.add_local_calendar(n, "#3a944a", kind="tasks") for n in ("One", "Two")]
    one, two = lists
    pump(backend, lambda: all(backend.calendar(u).loaded for u in lists))
    assert one not in backend.calendars  # a list, not a calendar
    find = lambda: next((t for t in backend.tasks() if t.uid == uid), None)  # noqa: E731
    uid = backend.plan_create_task(one, Task("Trip", steps=[Task("Passport"), Task("Fares")]))()
    pump(backend, lambda: find() and len(find().steps) == 2)
    trip = find()
    assert [s.title for s in trip.steps] == ["Passport", "Fares"]
    trip = replace(trip, steps=[replace(trip.steps[1], done=True), Task("Hotel", uid="hotel")])
    before = backend.task_snapshots(trip)
    backend.plan_save_task(trip)()
    pump(backend, lambda: [(s.title, s.done) for s in find().steps] == [("Fares", True), ("Hotel", False)])
    redo = backend.plan_restore_all(before)()
    pump(backend, lambda: [s.title for s in find().steps] == ["Passport", "Fares"])
    backend.plan_restore_all(redo)()
    pump(backend, lambda: [s.title for s in find().steps] == ["Fares", "Hotel"])
    moved = replace(find(), new_list=two)
    backend.plan_save_task(moved)()
    pump(backend, lambda: find() and find().list == two and len(find().steps) == 2)
    assert not backend.calendar(one).items
    kept = backend.plan_keep_task(find())()
    backend.plan_remove_task(find())()
    pump(backend, lambda: not backend.calendar(two).items)
    op, snaps = backend.plan_undelete(kept, two)
    op()
    pump(backend, lambda: find() and [s.title for s in find().steps] == ["Fares", "Hotel"])
    assert {s[1] for s in snaps} == {uid, *(s.uid for s in find().steps)}
    # The file says what it is, so it's a list again next time (and in backups).
    again = Backend(local_root=backend.local.root)
    pump(again, lambda: not again.starting)
    assert two in again.task_lists and [t.title for t in again.tasks() if t.list == two] == ["Trip"]
    again.backups.make()
    assert again.backups.list()[0].task_lists >= 2


# -- Din's own files, the import's undo and the one-time copy from Evolution -----------


def test_import_replacing_an_event_can_be_undone(backend, cal):
    backend.create(cal.uid, Event("Original", datetime(2026, 9, 24, 12), datetime(2026, 9, 24, 13)))
    pump(backend, lambda: occs(backend, cal))
    [o] = occs(backend, cal)
    new_event = "\r\n".join(
        [
            "BEGIN:VEVENT",
            "UID:added-by-import",
            "SUMMARY:Added",
            "DTSTAMP:20260101T000000Z",
            "DTSTART:20260925T080000",
            "DTEND:20260925T090000",
            "END:VEVENT",
            "END:VCALENDAR",
        ]
    )
    newer = backend.export_text([cal]).replace("SUMMARY:Original", "SUMMARY:From backup")
    newer = newer.replace("END:VCALENDAR", new_event)
    plan = backend.plan_import(cal.uid, newer)
    assert plan.replaced == 1
    assert plan() == 2
    pump(backend, lambda: {x.event.title for x in occs(backend, cal)} == {"From backup", "Added"})
    backend.plan_restore_all(plan.snapshots)()
    pump(backend, lambda: [x.event.title for x in occs(backend, cal)] == ["Original"])
    assert occs(backend, cal)[0].event.uid == o.event.uid


def test_own_calendar_is_a_file_with_a_backup(backend):
    cal = new_calendar(backend, "file", "On Disk", "#3a944a")
    assert cal.path.parent == backend.local.calendars and cal.path.exists()
    backend.create(cal.uid, Event("One", datetime(2026, 9, 24, 12), datetime(2026, 9, 24, 13)))
    backend.create(cal.uid, Event("Two", datetime(2026, 9, 25, 12), datetime(2026, 9, 25, 13)))
    pump(backend, lambda: len(occs(backend, cal)) == 2)
    text = cal.path.read_text()
    assert "X-WR-CALNAME:On Disk" in text and "SUMMARY:Two" in text
    backup = (backend.local.backups / cal.path.name).read_text()
    assert "SUMMARY:One" in backup and "SUMMARY:Two" not in backup  # the version before
    backend.set_visible(cal, False)
    backend.rename_calendar(cal, "Renamed")
    pump(backend, lambda: "X-WR-CALNAME:Renamed" in cal.path.read_text())
    backend.remove_calendar(cal)
    pump(backend, lambda: not cal.path.exists())
    assert cal.uid not in backend.calendars
    assert any(p.name.startswith(cal.uid) for p in (backend.local.backups / "removed").iterdir())


def test_evolution_calendars_are_copied_once(backend, tmp_path):
    old = new_calendar(backend, "eds", "Old Personal", "#e66100")
    backend.create(
        old.uid, Event("Kept", datetime(2026, 9, 24, 12), datetime(2026, 9, 24, 13), tzid="Europe/London")
    )
    pump(backend, lambda: occs(backend, old))
    backend.set_visible(old, False)

    fresh = Backend(local_root=tmp_path / "din")
    pump(fresh, lambda: isinstance(fresh.calendars.get(old.uid), LocalCalendar) and not fresh._migrating)
    copy = fresh.calendars[old.uid]
    assert (copy.name, copy.color, copy.visible) == ("Old Personal", "#e66100", False)
    assert [o.event.title for o in fresh.occurrences(*RANGE, calendars=[copy])] == ["Kept"]
    text = copy.path.read_text()
    assert "TZID:Europe/London" in text and "freeassociation" not in text
    # Evolution's copy is kept, but turned off, so GNOME doesn't show it or remind of it twice.
    pump(fresh, lambda: not fresh.registry.ref_source(old.uid).get_enabled())
    pump(fresh, lambda: old.uid in fresh.local.state["turned-off"])
    pump(
        fresh,
        lambda: (
            fresh.local.state_path.exists() and '"migration-done": true' in fresh.local.state_path.read_text()
        ),
    )

    # Later calendars made in Evolution aren't copied: they show from Evolution.
    later = fresh.add_eds_calendar("Made Later", "#3584e4")
    pump(fresh, lambda: later in fresh.calendars and fresh.calendars[later].loaded)
    assert not isinstance(fresh.calendars[later], LocalCalendar)
    # Starting again copies nothing twice.
    again = Backend(local_root=tmp_path / "din")
    pump(again, lambda: again._local_ready and old.uid in again.calendars)
    assert isinstance(again.calendars[old.uid], LocalCalendar)
    assert sorted(p.name for p in again.local.paths()) == sorted(p.name for p in fresh.local.paths())


def test_shared_calendars_are_never_copied(backend, tmp_path):
    """The copy from Evolution runs again when one of its calendars couldn't be read. By
    then Evolution also lists Din's own calendars: copying those would double them."""
    root = tmp_path / "din"
    first = Backend(local_root=root, share=True)
    uid = first.add_local_calendar("Mine", "#3584e4")
    pump(first, lambda: first.registry and first.registry.ref_source(SHARED_PREFIX + uid))
    pump(first, lambda: not first.starting and first._pending == 0)
    first.local.load_state()
    first.local.state["migration-done"] = False  # one failed
    first.local.save_state()

    again = Backend(local_root=root, share=True)
    pump(again, lambda: again.local.state["migration-done"] and not again._migrating)
    assert [c.name for c in again.calendars.values()].count("Mine") == 1
    assert not any(p.name.startswith(SHARED_PREFIX) for p in again.local.paths())
    assert again.registry.ref_source(SHARED_PREFIX + uid).get_enabled()
    again.set_sharing(False)


def test_a_first_calendar_when_there_is_none(tmp_path, monkeypatch):
    """Nothing to add events to (no Evolution, or its calendar can't be read): Din makes
    a calendar, once. After that, removing the last one is respected."""
    root = tmp_path / "din"
    fresh = Backend(local_root=root)
    assert not fresh.ensure_calendar("My Calendar")  # still loading
    monkeypatch.setattr(type(fresh), "writable_calendars", lambda b: [])
    pump(fresh, lambda: fresh.ensure_calendar("My Calendar"))
    made = [c for c in fresh.calendars.values() if c.name == "My Calendar" and isinstance(c, LocalCalendar)]
    assert len(made) == 1
    pump(fresh, lambda: fresh.calendars[made[0].uid].loaded and fresh.local.state_path.exists())
    pump(fresh, lambda: '"has-calendar": true' in fresh.local.state_path.read_text())
    n = len(fresh.local.paths())
    again = Backend(local_root=root)
    pump(again, lambda: again.ensure_calendar("My Calendar"))
    assert len(again.local.paths()) == n


def test_import_reports_progress_and_stops_between_batches(backend, cal):
    plan = backend.plan_import(cal.uid, _ics(range(450)))
    seen = []

    def progress(done, total):
        seen.append((done, total))
        plan.stop.set()  # Stop, pressed after the first batch

    plan.progress = progress
    assert plan.total == 451
    assert plan() == 200  # only the first batch went in
    assert seen == [(200, 451)]
    pump(backend, lambda: len(occs(backend, cal)) == 200)


def test_gnome_alarms_only_cover_evolution_calendars(backend, cal, kind, tmp_path, monkeypatch):
    """GNOME's alarm daemon reminds of Evolution's calendars only: Din reminds of
    its own files even while the daemon runs."""
    from din import reminders
    from din.config import Config

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    now = datetime.now().replace(second=0, microsecond=0)
    backend.create(
        cal.uid, Event("Mine", now + timedelta(minutes=10), now + timedelta(minutes=40), reminders=[10])
    )
    pump(backend, lambda: occs_between(backend, cal, now))
    config = Config()
    config["reminders-checked"] = (now - timedelta(minutes=5)).isoformat()
    service = reminders.ReminderService(FakeApp(), backend, config)
    service._ready = service.desktop._evolution = True
    fired = [o.event.title for o in service.check() if o.event.calendar == cal.uid]
    assert fired == (["Mine"] if kind == "file" else [])


def occs_between(backend, cal, now):
    return backend.occurrences(now - timedelta(days=1), now + timedelta(days=1), calendars=[cal])


def test_changes_by_other_programs_show_up(backend):
    """A sync tool adds an event to one of Din's files, and a new calendar file:
    both show without Din writing anything."""
    cal = new_calendar(backend, "file", "Synced", "#3584e4")
    backend.create(cal.uid, Event("Here", datetime(2026, 9, 24, 12), datetime(2026, 9, 24, 13)))
    pump(backend, lambda: occs(backend, cal))
    text = cal.path.read_text()
    added = "\r\n".join(
        [
            "BEGIN:VEVENT",
            "UID:from-phone",
            "SUMMARY:From phone",
            "DTSTAMP:20260101T000000Z",
            "DTSTART:20260925T080000",
            "DTEND:20260925T090000",
            "END:VEVENT",
            "END:VCALENDAR",
        ]
    )
    cal.path.write_text(text.replace("END:VCALENDAR", added))
    pump(backend, lambda: "From phone" in [o.event.title for o in occs(backend, cal)])

    other = backend.local.calendars / "from-another-app.ics"
    other.write_text(
        "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//x//EN\r\nX-WR-CALNAME:Shared\r\nEND:VCALENDAR\r\n"
    )
    pump(backend, lambda: "from-another-app" in backend.calendars)
    assert backend.calendars["from-another-app"].name == "Shared"
    other.unlink()
    pump(backend, lambda: "from-another-app" not in backend.calendars)


def test_times_follow_the_display_zone(backend, cal):
    """Preferences can show times in another zone than the computer's: events keep
    their own zone and show at that zone's clock time, one-off and repeating alike."""
    london_nine = datetime(2026, 11, 2, 9)
    one_off = Event("London call", london_nine, london_nine + timedelta(hours=1), tzid="Europe/London")
    weekly = Event(
        "London standup",
        london_nine,
        london_nine + timedelta(minutes=15),
        tzid="Europe/London",
        freq=Freq.WEEKLY,
        count=2,
    )
    try:
        ical.set_display_zone("Europe/London")
        backend.create(cal.uid, one_off)
        backend.create(cal.uid, weekly)
        pump(backend, lambda: len(occs(backend, cal, "London")) == 3)
        assert {o.start for o in occs(backend, cal, "London")} == {
            london_nine,
            london_nine + timedelta(days=7),
        }
        ical.set_display_zone("Asia/Tokyo")  # 9:00 in London is 18:00 in Tokyo in November
        assert {o.start for o in occs(backend, cal, "London")} == {
            datetime(2026, 11, 2, 18),
            datetime(2026, 11, 9, 18),
        }
    finally:
        ical.set_display_zone(None)


def test_din_calendars_are_shared_with_gnome(tmp_path):
    """With sharing on, each of Din's files is also an Evolution calendar kept in
    that file: GNOME Calendar and the top bar see it, GNOME's alarm daemon reminds
    of it (so Din doesn't), and what GNOME Calendar adds lands in Din's file."""
    from gi.repository import ECal as EC

    shared = Backend(local_root=tmp_path / "din", share=True)
    pump(shared, lambda: shared._local_ready and shared._registry_settled)  # (the copying can go on)
    cal = new_calendar(shared, "file", "Shared", "#3584e4")
    uid = "din-" + cal.uid
    pump(shared, lambda: shared.registry.ref_source(uid) is not None)
    source = shared.registry.ref_source(uid)
    local = source.get_extension("Local Backend")
    assert local.get_custom_file().get_path() == str(cal.path) and source.get_display_name() == "Shared"
    assert uid not in shared.calendars and shared.shared(cal)  # shown once in Din

    # GNOME Calendar adds an event through Evolution: it lands in Din's file.
    box = {}  # connected asynchronously, as GNOME Calendar does (a blocking connect waits out its timeout)
    EC.Client.connect(
        source, EC.ClientSourceType.EVENTS, 30, None, lambda _s, r: box.update(c=EC.Client.connect_finish(r))
    )
    pump(shared, lambda: "c" in box)
    client = box["c"]
    comp = ical.component_from_event(
        Event("From GNOME", datetime(2026, 9, 24, 12), datetime(2026, 9, 24, 13))
    )
    client.create_object_sync(comp, EC.OperationFlags.NONE, None)
    pump(shared, lambda: "From GNOME" in [o.event.title for o in occs(shared, cal)])

    # Din's changes reach GNOME: the name, and removing the calendar.
    shared.rename_calendar(cal, "Renamed")
    pump(shared, lambda: shared.registry.ref_source(uid).get_display_name() == "Renamed")
    shared.set_sharing(False)
    pump(shared, lambda: shared.registry.ref_source(uid) is None)
    assert not shared.shared(cal)


def test_sharing_a_calendar_twice_at_once_registers_it_once(tmp_path, capfd):
    """As at startup, when Evolution answers while Din is still offering the calendar."""
    shared = Backend(local_root=tmp_path / "din", share=True)
    pump(shared, lambda: shared._local_ready and shared._registry_settled)
    cal = new_calendar(shared, "file", "Twice", "#3584e4")
    shared._share_one(cal)
    shared.rename_calendar(cal, "Renamed meanwhile")
    shared._share_one(cal)
    source = lambda: shared.registry.ref_source("din-" + cal.uid)  # noqa: E731
    pump(shared, lambda: source() is not None and source().get_display_name() == "Renamed meanwhile")
    pump(shared, lambda: not shared._being_shared)
    assert "couldn't add" not in capfd.readouterr().err


def test_several_changes_write_each_file_once(backend, monkeypatch):
    """Moving and deleting events save a calendar file once, and all or nothing."""
    old, new = (new_calendar(backend, "file", name, "#3584e4") for name in ("Batch old", "Batch new"))
    at = datetime(2026, 9, 24, 12)
    for i in range(3):
        backend.create(old.uid, Event(f"E{i}", at, at + timedelta(hours=1)))
    pump(backend, lambda: len(occs(backend, old)) == 3)
    saved = []
    save = type(old.client.file).save
    monkeypatch.setattr(type(old.client.file), "save", lambda f: (saved.append(f.id), save(f)))

    first, *rest = occs(backend, old)
    moved = first.event.clone()
    moved.calendar, moved.uid, moved.raw = new.uid, first.event.uid, first.event.raw
    backend.save(first, moved, Scope.ALL)
    assert saved == [new.uid, old.uid]  # in its new place before it leaves the old one
    pump(backend, lambda: len(occs(backend, new)) == 1 and len(occs(backend, old)) == 2)

    saved.clear()
    ops = [backend.plan_remove(o, Scope.ALL) for o in rest]
    before = old.path.read_bytes()
    with pytest.raises(RuntimeError), backend.batch([old.uid]):
        ops[0]()
        raise RuntimeError("the second one fails")
    assert not saved and old.path.read_bytes() == before
    with backend.batch([old.uid]):
        for op in ops:
            op()
    assert saved == [old.uid]
    pump(backend, lambda: not occs(backend, old))


def test_restore_a_backup(tmp_path):
    fresh = Backend(local_root=tmp_path / "din")
    pump(fresh, lambda: not fresh.starting)
    home, work = (fresh.add_local_calendar(n, "#3584e4") for n in ("Home", "Work"))
    pump(fresh, lambda: all(u in fresh.calendars and fresh.calendars[u].loaded for u in (home, work)))
    start = datetime(2026, 11, 25, 9)
    uid = fresh.create(home, Event("Kept", start, start + timedelta(hours=1)))
    pump(fresh, lambda: uid in fresh.calendars[home].items)
    backup = fresh.backups.make()
    fresh.create(home, Event("Added since", start, start + timedelta(hours=1)))
    fresh.remove(next(o for o in occs(fresh, fresh.calendars[home], "Kept")), Scope.ALL)
    fresh.remove_calendar(fresh.calendars[work])
    pump(fresh, lambda: work not in fresh.calendars and uid not in fresh.calendars[home].items)
    said = []
    fresh.restore_backup(backup, lambda names, error: said.append((sorted(names or []), error)))
    pump(fresh, lambda: work in fresh.calendars and uid in fresh.calendars[home].items and said)
    assert said == [(sorted([f"{home}.ics", f"{work}.ics"]), None)]
    assert [o.event.title for o in occs(fresh, fresh.calendars[home])] == ["Kept"]
    # What was there before is a backup too, and the calendar can be written to again.
    assert len(fresh.backups.list()) == 2
    fresh.create(home, Event("After", start, start + timedelta(hours=1)))
    pump(fresh, lambda: len(occs(fresh, fresh.calendars[home])) == 2)


def test_starting_fresh_makes_a_calendar(backend, tmp_path):
    """Also when GNOME Calendar has some: they're left out."""
    theirs = backend.add_eds_calendar("Theirs", "#3584e4")
    pump(backend, lambda: theirs in backend.calendars)
    fresh = Backend(local_root=tmp_path / "din", ask=True)
    made = []
    fresh.connect("notify::busy", lambda *_a: made or not fresh.ensure_calendar("Personal") or made.append(1))
    pump(fresh, lambda: fresh.settled and theirs in fresh.calendars and fresh.calendars[theirs].client)
    fresh.begin([])
    pump(fresh, lambda: made and [c.name for c in fresh.writable_calendars()] == ["Personal"])


def test_the_first_start_asks(backend, tmp_path):
    """Nothing is copied until the welcome page is answered, and what was left out stays out."""
    keep, leave = (backend.add_eds_calendar(n, "#3584e4") for n in ("Bring", "Leave"))
    pump(backend, lambda: {keep, leave} <= backend.calendars.keys())
    root = tmp_path / "din"
    fresh = Backend(local_root=root, ask=True)
    pump(fresh, lambda: fresh.settled and fresh._local_ready)
    assert fresh.asking and fresh.starting and not fresh.ensure_calendar("Personal")
    assert {keep, leave} <= {s.get_uid() for s in fresh.others_calendars()}
    fresh.begin([keep])
    pump(fresh, lambda: isinstance(fresh.calendars.get(keep), LocalCalendar))
    pump(fresh, lambda: not fresh.starting and leave not in fresh.calendars)
    pump(fresh, lambda: not fresh.writing)
    again = Backend(local_root=root, ask=True)
    pump(again, lambda: not again.starting)
    assert not again.asking and leave not in again.calendars
    again.bring_over([leave])  # changed their mind
    pump(again, lambda: isinstance(again.calendars.get(leave), LocalCalendar))


def test_public_holidays(tmp_path):
    """Made on this computer, not editable, and made again when they're out of date."""
    pytest.importorskip("holidays")
    backend = Backend(tmp_path / "din")
    uid = backend.add_holidays("CA-QC", "Holidays in Quebec", "#3584e4")
    cal = backend.connect_calendar_sync(uid)
    assert cal is not None and cal.readonly and cal.backend_name == "holidays" and cal.events > 40
    assert cal not in backend.writable_calendars()
    text = cal.path.read_text("utf-8")
    assert "X-DIN-HOLIDAYS:CA-QC 20" in text
    old = "\r\n".join(line for line in text.splitlines() if "CA-QC 20" not in line)
    old = old.replace("END:VCALENDAR", "X-DIN-HOLIDAYS:CA-QC 2019/0.1\r\nEND:VCALENDAR").replace(
        "SUMMARY:", "SUMMARY:Old "
    )
    cal.path.write_text(old, "utf-8")
    again = Backend(tmp_path / "din").connect_calendar_sync(uid)
    assert again.name == "Holidays in Quebec" and again.readonly
    new = again.path.read_text("utf-8")
    assert "SUMMARY:Old" not in new and "2019/0.1" not in new and again.events == cal.events


def test_a_source_no_app_can_open_isnt_a_calendar(backend):
    """Evolution can list a source as a calendar that says no way to open it (issue #3)."""
    import gi

    gi.require_version("EDataServer", "1.2")
    from gi.repository import EDataServer as E

    pump(backend, lambda: backend.registry is not None and backend._local_ready)
    source = E.Source.new_with_uid("no-backend", None)
    source.set_display_name("Inbox")
    source.set_parent("local-stub")
    source.get_extension(E.SOURCE_EXTENSION_CALENDAR).set_backend_name("")
    backend.registry.commit_source_sync(source, None)
    try:
        pump(backend, lambda: backend.registry.ref_source("no-backend") is not None)
        assert backend.registry.ref_source("no-backend") is not None
        backend._sync_sources()
        assert "no-backend" not in backend.calendars
    finally:
        backend.registry.ref_source("no-backend").remove_sync(None)


# -- telling the views -----------------------------------------------------------------


def seen(backend, op, look):
    """Run op as the window does: what look() gives at each "changed", and when the
    write's own callback ran ("saved")."""
    log = []
    settle(backend, lambda: False, 0.3)  # nothing older is waiting
    handler = backend.connect("changed", lambda _b: log.append(look()))
    backend.run(op, lambda _result, error: log.append(error or "saved"))
    settle(backend, lambda: False, 0.6)
    backend.disconnect(handler)
    return log


def test_a_change_to_a_file_shows_as_soon_as_it_is_saved(backend, monkeypatch):
    monkeypatch.setattr("din.model.eds.GATHER_MS", 60_000)  # far longer than this test
    cal = new_calendar(backend, "file", "At once", "#3584e4")
    start = datetime(2026, 9, 21, 9)
    titles = lambda: [o.event.title for o in occs(backend, cal)]  # noqa: E731
    new = backend.plan_create(cal.uid, Event("New", start, start + timedelta(hours=1)))
    assert seen(backend, new, titles) == ["saved", ["New"]]
    [occ] = occs(backend, cal)
    change = backend.plan_save(occ, occ.event.clone(title="Changed"), Scope.ALL)
    assert seen(backend, change, titles) == ["saved", ["Changed"]]
    more = backend.plan_import(cal.uid, _ics(range(450)))
    assert seen(backend, more, lambda: len(cal.items) > 400) == ["saved", True]  # told of once


def test_a_moved_event_is_never_gone_or_there_twice(backend):
    a, b = (new_calendar(backend, "file", name, "#3584e4") for name in ("Old", "New"))
    start = datetime(2026, 9, 21, 9)
    backend.create(a.uid, Event("Moving", start, start + timedelta(hours=1)))
    pump(backend, lambda: occs(backend, a))
    [occ] = occs(backend, a)
    plan = backend.plan_save(occ, occ.event.clone(calendar=b.uid), Scope.ALL)
    log = seen(backend, plan, lambda: (len(occs(backend, a)), len(occs(backend, b))))
    assert log == ["saved", (0, 1)]


def test_each_calendar_is_reported_when_it_has_its_change(backend):
    """Dropped events in two calendars: the window shows each where it was dropped until
    its own calendar has it, and Evolution's take longer."""
    cals = [new_calendar(backend, kind, kind, "#3584e4") for kind in ("file", "eds")]
    ops = []
    for cal in cals:
        occ = dentist(backend, cal)
        ops.append(backend.plan_save(occ, occ.event.clone(title="Moved"), Scope.ALL))

    def both() -> None:
        with backend.batch([cal.uid for cal in cals]):
            for op in ops:
                op()

    def look():
        return [(cal.uid in backend.reported, bool(occs(backend, cal, "Moved"))) for cal in cals]

    log = seen(backend, both, look)
    assert log[0] == "saved" and log[1] == [(True, True), (False, False)]
    assert (True, True) in [entry[1] for entry in log[2:]]
    assert all(told <= there for entry in log[1:] for told, there in entry)


# -- moving between Evolution's calendars and Din's own files ---------------------------------


class Refusing:
    """An Evolution calendar that takes nothing out any more after the first few, like a
    server that stopped answering. did: it was taken out all the same. online: Evolution
    can't tell, it still has its copy."""

    def __init__(self, client, after=0, did=False, online=False):
        self._client, self._after, self._did = client, after, did
        if online:
            from gi.repository import EDataServer as E

            source = E.Source.new_with_uid("a-server", None)
            source.get_extension(E.SOURCE_EXTENSION_CALENDAR).set_backend_name("caldav")
            self.get_source = lambda: source

    def __getattr__(self, name):
        return getattr(self._client, name)

    def remove_object_sync(self, *args):
        self._after -= 1
        if self._after >= 0 or self._did:
            self._client.remove_object_sync(*args)
        if self._after < 0:
            raise GLib.Error("The server doesn't answer")


def cant_save(monkeypatch, cal):
    """Its file can't be written, as on a full disk."""
    from din.model import localstore

    write = localstore.atomic_write

    def full(path, *args, **kwargs):
        if path == cal.path:
            raise OSError(28, "No space left on device")
        return write(path, *args, **kwargs)

    monkeypatch.setattr(localstore, "atomic_write", full)


def stored(backend, *cals):
    """The UIDs each calendar really has now: Evolution's own answer, and the file."""
    out = []
    for cal in cals:
        if isinstance(cal, LocalCalendar):
            comps = ical.parse_calendar(cal.path.read_text())[0] if cal.kind == "events" else []
            text = cal.path.read_text()
            uids = {c.get_uid() for c in comps} or set(re.findall(r"^UID:(.+?)\r?$", text, re.M))
        else:
            uids = {c.get_uid() for c in cal.client.get_object_list_sync("#t", None)[1]}
        out.append(uids)
    return out


def dentist(backend, cal):
    start = datetime(2026, 9, 21, 9)
    backend.create(cal.uid, Event("Dentist", start, start + timedelta(hours=1)))
    pump(backend, lambda: occs(backend, cal))
    return occs(backend, cal)[0]


def moving(backend, a, b):
    """An event in a, the operation that moves it to b, and what undoing that needs."""
    occ = dentist(backend, a)
    undo = [backend.snapshot(a.uid, occ.event.uid), (b.uid, occ.event.uid, [])]
    return occ.event.uid, backend.plan_save(occ, occ.event.clone(calendar=b.uid), Scope.ALL), undo


def test_an_event_that_cant_be_saved_in_its_new_calendar_stays_in_the_old(backend, kind, monkeypatch):
    a, b = new_calendar(backend, kind, "From", "#3584e4"), new_calendar(backend, "file", "To", "#3584e4")
    uid, move, _undo = moving(backend, a, b)
    cant_save(monkeypatch, b)
    with pytest.raises(OSError):
        move()
    assert stored(backend, a, b) == [{uid}, set()]


def test_an_event_its_calendar_doesnt_let_go_stays_there_only(backend):
    a, b = new_calendar(backend, "eds", "From", "#3584e4"), new_calendar(backend, "file", "To", "#3584e4")
    uid, move, _undo = moving(backend, a, b)
    a.client = Refusing(a.client)
    with pytest.raises(GLib.Error):
        move()
    assert stored(backend, a, b) == [{uid}, set()]


def test_an_event_let_go_with_an_error_is_kept_in_its_new_calendar(backend):
    """A server can stop answering right after doing it."""
    a, b = new_calendar(backend, "eds", "From", "#3584e4"), new_calendar(backend, "file", "To", "#3584e4")
    uid, move, _undo = moving(backend, a, b)
    a.client = Refusing(a.client, did=True)
    move()
    assert stored(backend, a, b) == [set(), {uid}]


def test_an_event_a_server_may_have_let_go_is_kept_in_its_new_calendar(backend):
    """Its answer didn't arrive, and Evolution's copy has it until the next sync."""
    a, b = new_calendar(backend, "eds", "From", "#3584e4"), new_calendar(backend, "file", "To", "#3584e4")
    uid, move, _undo = moving(backend, a, b)
    a.client = Refusing(a.client, online=True)
    with pytest.raises(GLib.Error):
        move()
    assert stored(backend, a, b) == [{uid}, {uid}]


@pytest.mark.parametrize("to", ["file", "eds"])
def test_an_event_left_in_both_calendars_can_be_moved_again(backend, to):
    a, b = new_calendar(backend, "eds", "From", "#3584e4"), new_calendar(backend, to, "To", "#3584e4")
    uid, move, _undo = moving(backend, a, b)
    a.client, client = Refusing(a.client, online=True), a.client
    with pytest.raises(GLib.Error):
        move()
    a.client = client
    pump(backend, lambda: occs(backend, a) and occs(backend, b))
    [occ] = occs(backend, a)
    undo = [backend.snapshot(a.uid, uid), backend.snapshot(b.uid, uid)]
    assert undo[1][2]
    backend.plan_save(occ, occ.event.clone(calendar=b.uid, title="Dentist again"), Scope.ALL)()
    assert stored(backend, a, b) == [set(), {uid}]
    [moved] = backend._stored(b.client, uid)
    assert moved.get_summary() == "Dentist again"
    backend.plan_restore_all(undo)()  # as it was: in both
    assert stored(backend, a, b) == [{uid}, {uid}]
    assert backend._stored(b.client, uid)[0].get_summary() == "Dentist"


@pytest.fixture
def on_a_server(monkeypatch):
    """Evolution's calendars as if they were on a server."""
    monkeypatch.setattr("din.model.eds._on_this_computer", lambda client: False)


class CantStore:
    """An Evolution calendar that stores nothing any more after the first few. It still
    takes events out, like a server that's full."""

    def __init__(self, client, after=0):
        self._client, self._after = client, after

    def __getattr__(self, name):
        return getattr(self._client, name)

    def _store(self, name, args):
        self._after -= 1
        if self._after < 0:
            raise GLib.Error("The server is full")
        return getattr(self._client, name)(*args)

    def create_object_sync(self, *args):
        return self._store("create_object_sync", args)

    def modify_object_sync(self, *args):
        return self._store("modify_object_sync", args)


def test_a_move_that_fails_leaves_the_copy_that_was_there(backend, on_a_server):
    """It may be another version of the event."""
    a, b = new_calendar(backend, "file", "From", "#3584e4"), new_calendar(backend, "eds", "To", "#3584e4")
    uid, move, undo = moving(backend, a, b)
    other = backend._stored(a.client, uid)[0].clone()
    other.set_summary("Another version")
    b.client.create_object_sync(other, 0, None)
    b.client, client = CantStore(b.client), b.client
    with pytest.raises(GLib.Error):
        move()
    assert stored(backend, a, b) == [{uid}, {uid}]
    assert backend._stored(client, uid)[0].get_summary() == "Another version"


def test_a_move_its_calendar_refuses_leaves_the_copy_that_was_there(backend):
    a, b = new_calendar(backend, "eds", "From", "#3584e4"), new_calendar(backend, "file", "To", "#3584e4")
    uid, move, undo = moving(backend, a, b)
    other = backend._stored(a.client, uid)[0].clone()
    other.set_summary("Another version")
    b.client.create_object_sync(other, 0, None)
    a.client = Refusing(a.client)
    with pytest.raises(GLib.Error):
        move()
    assert stored(backend, a, b) == [{uid}, {uid}]
    assert "Another version" in b.path.read_text()


def test_a_task_move_that_fails_leaves_the_copies_that_were_there(backend, on_a_server):
    a = backend.connect_calendar_sync(backend.add_local_calendar("From", "#3a944a", kind="tasks"))
    b = backend.connect_calendar_sync(backend.add_eds_calendar("To", "#3a944a", kind="tasks"))
    uid = backend.plan_create_task(a.uid, Task("Trip", steps=[Task("Passport"), Task("Fares")]))()
    find = lambda: next((t for t in backend.tasks() if t.uid == uid), None)  # noqa: E731
    pump(backend, lambda: find() and len(find().steps) == 2)
    move = backend.plan_save_task(replace(find(), new_list=b.uid))
    other = backend._stored(a.client, uid)[0].clone()
    other.set_summary("Another version")
    b.client.create_object_sync(other, 0, None)
    b.client, client = CantStore(b.client, after=2), b.client
    with pytest.raises(GLib.Error):
        move()
    left, there = stored(backend, a, b)
    assert len(left) == 3 and there == {uid}
    assert backend._stored(client, uid)[0].get_summary() == "Another version"


def test_undoing_an_edit_that_cant_be_stored_keeps_the_event(backend, on_a_server):
    """Also when nothing can be stored from then on, not even what was there."""
    a = new_calendar(backend, "eds", "Work", "#3584e4")
    occ = dentist(backend, a)
    before = backend.snapshot(a.uid, occ.event.uid)
    backend.save(occ, occ.event.clone(title="Checkup"), Scope.ALL)
    pump(backend, lambda: occs(backend, a, "Checkup"))
    a.client, client = CantStore(a.client), a.client
    with pytest.raises(GLib.Error):
        backend.restore(before)
    [kept] = backend._stored(client, occ.event.uid)
    assert kept.get_summary() == "Checkup"
    a.client = client
    backend.restore(before)
    [kept] = backend._stored(client, occ.event.uid)
    assert kept.get_summary() == "Dentist"


def test_undoing_is_sent_to_a_server_even_if_evolutions_copy_looks_right(backend, monkeypatch):
    """After an answer was lost, that copy may be out of date, and the event gone from the server."""
    a = new_calendar(backend, "eds", "Work", "#3584e4")
    as_it_is = backend.snapshot(a.uid, dentist(backend, a).event.uid)
    a.client = CantStore(a.client)
    backend.restore(as_it_is)  # on this computer there's nothing to do
    monkeypatch.setattr("din.model.eds._on_this_computer", lambda client: False)
    with pytest.raises(GLib.Error, match="The server is full"):
        backend.restore(as_it_is)


def test_undoing_works_when_a_calendar_was_removed_since(backend):
    a, b = new_calendar(backend, "file", "From", "#3584e4"), new_calendar(backend, "file", "To", "#3584e4")
    uid, move, undo = moving(backend, a, b)
    move()
    backend.calendars.pop(b.uid)
    backend.plan_restore_all(undo)()
    assert uid in a.path.read_text()


def test_a_series_put_over_its_other_version_has_only_its_own_changed_days(backend, cal):
    series = standup(backend, cal)
    before = backend.snapshot(cal.uid, series[0].event.uid)
    for n in (1, 3):
        one = series[n].event.clone(title=f"Short {n}", start=series[n].start, end=series[n].end)
        backend.save(series[n], one, Scope.THIS)
        pump(backend, lambda n=n: occs(backend, cal, f"Short {n}"))
    both = backend.snapshot(cal.uid, series[0].event.uid)
    backend.restore(before)
    pump(backend, lambda: len(occs(backend, cal)) == len(series) and not occs(backend, cal, "Short"))
    assert len(backend._stored(cal.client, before[1])) == 1
    backend.restore(both)
    pump(backend, lambda: len(occs(backend, cal, "Short")) == 2)
    assert len(occs(backend, cal)) == len(series)


def test_undoing_a_move_that_cant_be_saved_loses_nothing(backend, monkeypatch):
    a, b = new_calendar(backend, "file", "From", "#3584e4"), new_calendar(backend, "eds", "To", "#3584e4")
    uid, move, undo = moving(backend, a, b)
    move()
    pump(backend, lambda: occs(backend, b) and not occs(backend, a))
    with monkeypatch.context() as patch:
        cant_save(patch, a)
        with pytest.raises(OSError):
            backend.plan_restore_all(undo)()
    assert stored(backend, a, b) == [set(), {uid}]
    b.client, client = Refusing(b.client), b.client
    with pytest.raises(GLib.Error):
        backend.plan_restore_all(undo)()
    assert stored(backend, a, b) == [set(), {uid}]
    b.client = client
    redo = backend.plan_restore_all(undo)()
    assert stored(backend, a, b) == [{uid}, set()]
    backend.plan_restore_all(redo)()
    assert stored(backend, a, b) == [set(), {uid}]


@pytest.mark.parametrize("trouble", ["disk", "server"])
def test_a_task_that_cant_be_moved_keeps_all_its_steps(backend, monkeypatch, trouble):
    a = backend.connect_calendar_sync(backend.add_eds_calendar("From", "#3a944a", kind="tasks"))
    b = backend.connect_calendar_sync(backend.add_local_calendar("To", "#3a944a", kind="tasks"))
    uid = backend.plan_create_task(a.uid, Task("Trip", steps=[Task("Passport"), Task("Fares")]))()
    find = lambda: next((t for t in backend.tasks() if t.uid == uid), None)  # noqa: E731
    pump(backend, lambda: find() and len(find().steps) == 2)
    [everything, _none] = stored(backend, a, b)
    assert len(everything) == 3
    move = backend.plan_save_task(replace(find(), new_list=b.uid))
    if trouble == "disk":
        cant_save(monkeypatch, b)
    else:
        a.client = Refusing(a.client, after=1)  # the first of them is gone already
    with pytest.raises((OSError, GLib.Error)):
        move()
    left, moved = stored(backend, a, b)
    # Never apart: all in one list, with at worst a few steps left over in the other.
    if trouble == "disk":
        assert left == everything and not moved
    else:
        assert moved == everything and len(left) == 2
        a.client = a.client._client
        pump(backend, lambda: len(b.items) == 3 and len(a.items) == 2)
        # Its task is only in the new list now; the steps left over follow when they're moved.
        for step in [t for t in backend.tasks() if t.list == a.uid]:
            backend.plan_save_task(replace(step, new_list=b.uid))()
        assert stored(backend, a, b) == [set(), everything]


# -- the days with events --------------------------------------------------------------


def check_busy_days(backend, cal):
    """What busy_days() kept is what it would work out from nothing, and what the views
    show. Returns 2026's, to compare."""
    years = (2025, 2026, 2027)
    kept = [backend._busy_of(cal, year) for year in years]
    cal.event_days.clear()
    assert [backend._busy_of(cal, year) for year in years] == kept  # in the same order too
    for year, days in zip(years, kept, strict=True):
        want = {}
        for o in backend.occurrences(datetime(year, 1, 1), datetime(year + 1, 1, 1), calendars=[cal]):
            for d in days_covered(o.start, o.end):
                if d.year == year:
                    want.setdefault(d, []).append(o.color)
        assert {d: sorted(colors) for d, colors in days.items()} == {d: sorted(c) for d, c in want.items()}
    return kept[1]


def test_busy_days_follow_every_kind_of_change(backend, cal):
    series = standup(backend, cal)
    night = Event("Night shift", datetime(2025, 12, 1, 22), datetime(2025, 12, 2, 6), freq=Freq.DAILY)
    backend.create(cal.uid, night)
    backend.create(cal.uid, Event("Dentist", datetime(2026, 9, 21, 8), datetime(2026, 9, 21, 9)))
    pump(backend, lambda: occs(backend, cal, "Dentist") and occs(backend, cal, "Night"))
    seen_so_far = [check_busy_days(backend, cal)]

    def after(change, done):
        change()
        pump(backend, done)
        seen_so_far.append(check_busy_days(backend, cal))
        assert seen_so_far[-1] != seen_so_far[-2]

    def daily():
        return occs(backend, cal, "Standup")

    one = series[1]
    moved = one.event.clone(start=one.start + timedelta(days=1), end=one.end + timedelta(days=1))
    snapshot = backend.snapshot(cal.uid, one.event.uid)
    after(  # one occurrence, on another day and in its own color
        lambda: backend.save(one, moved.clone(title="Standup late", color="#e62d42"), Scope.THIS),
        lambda: occs(backend, cal, "Standup late"),
    )
    after(lambda: backend.remove(daily()[3], Scope.THIS), lambda: len(daily()) == 9)
    after(lambda: backend.restore(snapshot), lambda: len(daily()) == 10)
    after(lambda: backend.remove(daily()[4], Scope.FUTURE), lambda: len(daily()) == 4)
    after(lambda: backend.remove(daily()[0], Scope.ALL), lambda: not daily())
    after(
        lambda: backend.save(
            occs(backend, cal, "Night")[0],
            backend.series(occs(backend, cal, "Night")[0]).clone(freq=Freq.WEEKLY, title="Nights"),
            Scope.ALL,
        ),
        lambda: occs(backend, cal, "Nights"),
    )
    after(lambda: backend.set_color(cal, "#9141ac"), lambda: cal.color == "#9141ac")
    try:
        ical.set_display_zone("Pacific/Auckland")
        backend.busy_days(2026)  # notices, and reads every event again
        assert check_busy_days(backend, cal) != seen_so_far[-1]
    finally:
        ical.set_display_zone(None)
        backend.busy_days(2026)


def test_a_color_chosen_while_another_program_changes_the_file_is_kept(backend):
    cal = new_calendar(backend, "file", "Work", "#3584e4")
    cal.client.file.color = "#26a269"  # read from the other program's version
    writing = threading.Event()
    backend.run(writing.wait, lambda *_args: None)
    backend.set_color(cal, "#e01b24")
    backend._read_details(cal)  # its report arrives before the file has the new color
    writing.set()
    assert cal.color == "#e01b24"
    pump(backend, lambda: not backend.writing)
    assert cal.color == "#e01b24" == cal.client.file.color
    cal.client.file.color = "#26a269"
    assert backend._read_details(cal) and cal.color == "#26a269"


def test_the_dots_follow_a_color_changed_by_another_program(backend, cal, kind):
    dentist(backend, cal)
    for other in backend.calendars.values():
        if other is not cal and other.visible:
            backend.set_visible(other, False)
    day = date(2026, 9, 21)
    assert backend.busy_days(2026)[day] == ["#3584e4"]
    if kind == "file":  # the file is all another program can change
        text = cal.path.read_text()
        assert "#3584e4" in text
        cal.path.write_text(text.replace("#3584e4", "#e62d42"))
        pump(backend, lambda: cal.color == "#e62d42")
    else:
        cal._ext.set_color("#e62d42")
    assert backend.busy_days(2026)[day] == ["#e62d42"]
    assert len(cal.busy) == 1


def test_changing_one_event_works_out_only_its_own_days(backend):
    cal = new_calendar(backend, "file", "Only one", "#3584e4")
    for n in range(5):
        start = datetime(2026, 9, 1 + n, 9)
        event = Event(f"Series {n}", start, start + timedelta(hours=1), freq=Freq.WEEKLY)
        backend.create(cal.uid, event)
    pump(backend, lambda: len(cal.items) == 5)
    backend.busy_days(2026)
    [first, *_rest] = occs(backend, cal, "Series 2")
    backend.save(first, backend.series(first).clone(title="Renamed"), Scope.ALL)
    pump(backend, lambda: occs(backend, cal, "Renamed"))
    assert first.event.uid not in cal.event_days and len(cal.event_days) == 4
    backend.busy_days(2026)
    assert len(cal.event_days) == 5


def test_the_index_follows_every_change(backend):
    """Changing a few events changes the index and the busy days that are kept. They have to be
    what they'd be worked out from nothing."""
    cal = new_calendar(backend, "file", "Index", "#3584e4")
    pick = random.Random(5)

    def comp(uid: str, rid: datetime | None = None):
        start = datetime(2026, 1, 1) + timedelta(days=pick.randint(-40, 400), hours=pick.randint(0, 4))
        length = timedelta(hours=pick.choice((0, 1, 1, 1, 30, 24 * 9)))
        lines = [f"UID:{uid}", f"DTSTART:{start:%Y%m%dT%H%M%S}", f"DTEND:{start + length:%Y%m%dT%H%M%S}"]
        lines.append(f"SUMMARY:{pick.choice('abc')}")
        if pick.random() < 0.3:
            lines.append("COLOR:#e62d42")
        if rid:
            lines.append(f"RECURRENCE-ID:{rid:%Y%m%dT%H%M%S}")
        elif pick.random() < 0.3:
            lines.append("RRULE:FREQ=WEEKLY;COUNT=9")
        return I.Component.new_from_string("\r\n".join(["BEGIN:VEVENT", *lines, "END:VEVENT", ""]))

    backend._store(cal, [comp(f"e{n}") for n in range(60)])
    for _round in range(150):
        for year in (2025, 2026, 2027):
            backend.busy_days(year)
        index = cal.time_index()
        uids = [f"e{pick.randint(0, 80)}" for _ in range(pick.randint(1, 4))]
        if pick.random() < 0.3:
            backend._forget(cal, [ECal.ComponentId.new(uid, None) for uid in uids])
        else:
            rid = datetime(2026, 5, 5, 9) if pick.random() < 0.2 else None
            backend._store(cal, [comp(uid, rid) for uid in dict.fromkeys(uids)])
        assert cal.index is index  # not built again
        fresh = TimeIndex.of(cal.items)
        assert index.starts == fresh.starts == [ev.start for ev in index.events]
        for kept, want in (
            (index.events, fresh.events),
            (index.long, fresh.long),
            (index.groups, fresh.groups),
        ):
            assert sorted(map(id, kept)) == sorted(map(id, want))
        for year, (_color, days) in cal.busy.items():
            assert days == backend._busy_of(cal, year)
    backend._store(cal, [comp(f"new{n}") for n in range(60)])
    assert cal.index is None  # many: built again when it's needed


def test_busy_days_after_one_occurrence_is_reported_gone(backend):
    """Evolution can report only that an edited occurrence is gone, not its series."""
    cal = new_calendar(backend, "file", "Reported", "#3584e4")
    one = standup(backend, cal)[1]
    backend.save(one, one.event.clone(title="Late", start=one.start, end=one.end), Scope.THIS)
    pump(backend, lambda: occs(backend, cal, "Late"))
    [late] = occs(backend, cal, "Late")
    backend.save(late, late.event.clone(color="#e62d42"), Scope.THIS)
    pump(backend, lambda: occs(backend, cal, "Late")[0].color == "#e62d42")
    before = check_busy_days(backend, cal)
    rid = next(
        ical.rid_string(c.get_recurrenceid()) for c, ev in cal.items[late.event.uid].values() if ev.color
    )
    backend._forget(cal, [ECal.ComponentId.new(late.event.uid, rid)])
    after = check_busy_days(backend, cal)
    assert after != before and "#e62d42" not in after[late.start.date()]


def test_search_finds_the_next_time_of_a_repeating_event(backend, cal):
    monday = datetime(2026, 9, 21, 9)
    weekly = Event("Standup", monday, monday + timedelta(hours=1), freq="weekly")
    once = Event("Standup lunch", monday - timedelta(days=30), monday - timedelta(days=30, hours=-1))
    backend.create(cal.uid, weekly)
    backend.create(cal.uid, once)
    pump(backend, lambda: len(cal.items) == 2)

    def starts(around):
        found = backend.search("standup", around)
        return {o.event.title: o.start for o in found if o.event.calendar == cal.uid}

    assert starts(monday + timedelta(days=15)) == {
        "Standup": monday + timedelta(days=21),
        "Standup lunch": once.start,
    }
    assert starts(monday - timedelta(days=3))["Standup"] == monday


def test_the_same_account_in_gnome_is_noticed():
    from types import SimpleNamespace as Some

    def told(url, identity="Kim@Example.org", enabled=True):
        ext = Some(
            get_calendar_enabled=lambda: enabled,
            get_identity=lambda: identity,
            get_calendar_url=lambda: url,
        )
        source = Some(get_extension=lambda _name: ext, get_display_name=lambda: "Kim's")
        registry = Some(list_enabled=lambda _name: [source])
        return Backend.also_in_gnome(
            Some(registry=registry), "https://dav.example.org/kim/", "kim@example.org"
        )

    assert told("https://dav.example.org/") == told(None) == "Kim's"  # not every one says where
    assert told("https://other.example.com/") == ""  # the same address, but another server
    assert told("https://dav.example.org/", identity="sam@example.org") == told(None, enabled=False) == ""


# -- time zones that only the calendar knows: Outlook has its own names for them ----------

OUTLOOK_ZONE = """BEGIN:VTIMEZONE
TZID:W. Europe Standard Time
BEGIN:STANDARD
DTSTART:16010101T030000
TZOFFSETFROM:+0200
TZOFFSETTO:+0100
RRULE:FREQ=YEARLY;INTERVAL=1;BYDAY=-1SU;BYMONTH=10
END:STANDARD
BEGIN:DAYLIGHT
DTSTART:16010101T020000
TZOFFSETFROM:+0100
TZOFFSETTO:+0200
RRULE:FREQ=YEARLY;INTERVAL=1;BYDAY=-1SU;BYMONTH=3
END:DAYLIGHT
END:VTIMEZONE
"""
IN_ZONE = "DTSTART;TZID=W. Europe Standard Time:"


def outlook(backend, cal, rule="RRULE:FREQ=WEEKLY;COUNT=8\n", times=None):
    """A meeting at 15:00 in Berlin on Thursdays, whose clocks change before Toronto's."""
    times = times or f"{IN_ZONE}20261015T150000\nDTEND;TZID=W. Europe Standard Time:20261015T160000\n"
    text = f"BEGIN:VEVENT\nUID:outlook\nDTSTAMP:20260901T150000Z\nSUMMARY:Sync\n{times}{rule}END:VEVENT\n"
    backend.import_text(cal.uid, f"BEGIN:VCALENDAR\nVERSION:2.0\n{OUTLOOK_ZONE}{text}END:VCALENDAR\n")
    pump(backend, lambda: occs(backend, cal, "Sync"))
    return occs(backend, cal, "Sync")


def spans(backend, cal, title):
    return [(o.start, o.end) for o in occs(backend, cal, title)]


def times_of(cal, title):
    """The lines with the times of the events called title, as they're stored."""
    text = "".join(c.as_ical_string() for c in cal.components() if c.get_summary() == title)
    lines = text.replace("\r\n ", "").split("\r\n")
    return [line for line in lines if line.startswith(("DTSTART", "DTEND", "DURATION"))]


@pytest.mark.parametrize("scope", [Scope.ALL, Scope.THIS, Scope.FUTURE])
def test_renaming_keeps_a_time_zone_only_the_calendar_knows(backend, cal, scope):
    before = outlook(backend, cal)
    was = [(o.start, o.end) for o in before]
    assert len({o.start.time() for o in before}) == 2  # the clocks change a week apart
    occ = before[2]
    backend.save(occ, occ.event.clone(title="Renamed", start=occ.start, end=occ.end), scope)
    pump(backend, lambda: occs(backend, cal, "Renamed"))
    settle(backend, lambda: len(occs(backend, cal)) == len(was))
    assert sorted((o.start, o.end) for o in occs(backend, cal)) == was
    times = times_of(cal, "Renamed")
    assert times and all(";TZID=W. Europe Standard Time:" in line for line in times)


def test_moving_an_event_in_a_time_zone_only_the_calendar_knows(backend, cal):
    occ = outlook(backend, cal)[0]
    hours = timedelta(hours=2)
    backend.save(occ, occ.event.clone(title="Moved", start=occ.start + hours, end=occ.end + hours), Scope.ALL)
    pump(backend, lambda: occs(backend, cal, "Moved"))
    assert times_of(cal, "Moved")[0] == f"{IN_ZONE}20261015T170000"
    assert occs(backend, cal, "Moved")[0].start == occ.start + hours


@pytest.mark.parametrize("how", ["moved", "copied"])
def test_another_calendar_gets_the_time_zone_too(backend, cal, kind, how):
    before = outlook(backend, cal)
    was = [(o.start, o.end) for o in before]
    other = new_calendar(backend, kind, f"Zone {how}", "#e5a50a")
    if how == "moved":
        backend.save(before[0], before[0].event.clone(title="There", calendar=other.uid), Scope.ALL)
    else:
        backend.create(other.uid, before[0].event.clone(title="There"))
    pump(backend, lambda: len(occs(backend, other, "There")) == len(was))
    assert spans(backend, other, "There") == was
    assert times_of(other, "There")[0] == f"{IN_ZONE}20261015T150000"
    assert "TZID:W. Europe Standard Time" in backend.export_text([other])


@pytest.mark.parametrize(
    "times",
    [
        "DTSTART:20261015T150000\nDTEND:20261015T160000\n",  # the same time anywhere
        "DTSTART:20261015T150000Z\nDURATION:PT1H\n",
        f"{IN_ZONE}20261015T150000\nDTEND;TZID=Europe/London:20261015T170000\n",
        "DTSTART;TZID=Nowhere Time:20261015T150000\nDTEND;TZID=Nowhere Time:20261015T160000\n",
    ],
    ids=["floating", "utc", "two zones", "unknown zone"],
)
def test_renaming_leaves_the_times_as_they_were_written(backend, cal, times):
    occ = outlook(backend, cal, rule="", times=times)[0]
    was, written = (occ.start, occ.end), times_of(cal, "Sync")
    backend.save(occ, occ.event.clone(title="Renamed"), Scope.ALL)
    pump(backend, lambda: occs(backend, cal, "Renamed"))
    assert times_of(cal, "Renamed") == written
    assert spans(backend, cal, "Renamed") == [was]
