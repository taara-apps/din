# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Changing events in the window: the clipboard, several at once, repeating ones, the arrow
keys and Recently Deleted. Each ends with Undo, which puts everything back."""

from datetime import date, datetime, time, timedelta
from pathlib import Path

import pytest

import din.application  # noqa: F401  (loads the UI files)
from din.model.models import Event, Freq, Scope

from gi.repository import Gdk, GLib  # isort: skip

DAY = timedelta(days=1)
TEN = datetime.combine(date.today() + DAY, time(10))


def undo(din) -> None:
    din.do("undo")
    din.settle()


def test_copy_and_paste_at_another_time(din):
    din.add("Lunch", TEN)
    din.pick("Lunch")
    din.do("copy")
    din.says("“Lunch” copied")
    din.window.select(None, TEN + DAY + timedelta(hours=2))
    din.do("paste")
    din.settle()
    assert din.window.history.undo[-1][0] == "Paste “Lunch”"
    assert din.shown() == [("Lunch", TEN), ("Lunch", TEN + DAY + timedelta(hours=2))]
    undo(din)
    assert din.shown() == [("Lunch", TEN)]


def test_cut_and_paste_leaves_nothing_in_recently_deleted(din):
    din.add("Lunch", TEN)
    before = len(din.window.trash.shown())
    din.pick("Lunch")
    din.do("cut")
    din.settle()
    assert din.shown() == [] and len(din.window.trash.shown()) == before + 1
    din.window.select(None, (TEN + DAY).date())  # on a day: at the time it had
    din.do("paste")
    din.settle()
    assert din.shown() == [("Lunch", TEN + DAY)] and len(din.window.trash.shown()) == before


def test_a_repeating_event_is_copied_whole_and_cut_one_at_a_time(din):
    later = TEN + 20 * DAY
    din.add("Standup", TEN, freq=Freq.DAILY, until=(TEN + 3 * DAY).date())
    din.pick("Standup", nth=1)
    din.do("cut")
    din.settle()
    din.window.select(None, later)
    din.do("paste")
    din.settle()
    once = [("Standup", TEN + n * DAY) for n in (0, 2, 3)] + [("Standup", later)]
    assert din.shown() == once
    undo(din)
    din.pick("Standup", nth=1)
    din.do("copy")
    din.window.select(None, later)
    din.do("paste")
    din.settle()
    copies = [start for _title, start in din.shown() if start >= later]
    assert copies == [later + n * DAY for n in range(len(copies))]
    assert len(copies) > 10  # pasted after its last day, it has none


def test_one_of_a_repeating_event_among_others(din):
    din.add("Lunch", TEN)
    din.add("Standup", TEN, freq=Freq.DAILY, count=3)
    din.pick("Lunch", "Standup")
    din.do("delete")
    din.settle()
    din.says("2 events deleted")
    assert din.shown() == [("Standup", TEN + DAY), ("Standup", TEN + 2 * DAY)]
    undo(din)
    assert len(din.shown()) == 4


def test_what_cant_be_deleted_isnt_in_recently_deleted(din):
    din.add("Lunch", TEN)
    before = din.window.trash.shown()
    din.pick("Lunch")
    din.folder.chmod(0o500)
    din.do("delete")
    din.settle()
    din.says("Couldn’t delete “Lunch”")
    assert din.shown() == [("Lunch", TEN)] and din.window.trash.shown() == before


def test_a_message_says_moved_or_changed(din):
    din.add("Lunch", TEN)
    [occ] = din.pick("Lunch")
    hour = timedelta(hours=1)
    din.window.apply_changes([(occ, occ.start + hour, occ.end + hour)])
    din.says("“Lunch” moved")
    din.settle()
    [occ] = din.pick("Lunch")
    din.window.apply_changes([(occ, occ.start, occ.end + hour)], moved=False)
    din.says("“Lunch” changed")
    din.settle()
    [occ] = din.pick("Lunch")
    assert (occ.start, occ.end) == (TEN + hour, TEN + 3 * hour)


def test_several_at_once(din):
    din.add("One", TEN)
    din.add("Two", TEN + timedelta(minutes=95), 30)
    both = [("One", TEN), ("Two", TEN + timedelta(minutes=95))]
    din.pick("One", "Two")
    din.do("align-starts")
    din.settle()
    assert din.window.history.undo[-1][0] == "Change “Two”"  # One is where it was
    assert sorted(din.shown()) == [("One", TEN), ("Two", TEN)]
    undo(din)
    din.pick("One", "Two")
    din.do("duplicate")
    din.settle()
    assert din.shown() == [both[0], both[0], both[1], both[1]]
    undo(din)
    din.pick("One", "Two")
    din.do("delete")
    din.settle()
    assert din.shown() == []
    din.press("_Undo")
    assert din.shown() == both


def test_moved_to_another_calendar(din, other):
    din.add("Review", TEN)
    [occ] = din.pick("Review")
    din.do("move-to-calendar", GLib.Variant("s", other))
    din.settle()
    [moved] = din.pick("Review")
    assert (moved.event.calendar, moved.event.uid) == (other, occ.event.uid)
    undo(din)
    [back] = din.pick("Review")
    assert back.event.calendar == occ.event.calendar


@pytest.mark.parametrize(
    ("scope", "left"),
    [(Scope.THIS, [0, 1, 3, 4]), (Scope.FUTURE, [0, 1]), (Scope.ALL, []), ("cancel", [0, 1, 2, 3, 4])],
)
def test_deleting_a_repeating_event(din, scope, left):
    din.add("Standup", TEN, freq=Freq.DAILY, count=5)
    din.pick("Standup", nth=2)
    din.do("delete")
    din.answer(scope)
    assert din.shown() == [("Standup", TEN + n * DAY) for n in left]
    if scope != "cancel":
        undo(din)
        assert len(din.shown()) == 5


@pytest.mark.parametrize(
    ("scope", "moved"), [(Scope.THIS, [2]), (Scope.FUTURE, [2, 3, 4]), (Scope.ALL, range(5)), ("cancel", [])]
)
def test_moving_a_repeating_event(din, scope, moved):
    """One hour later, as when it's dropped there."""
    hour = timedelta(hours=1)
    din.add("Standup", TEN, freq=Freq.DAILY, count=5)
    [occ] = din.pick("Standup", nth=2)
    din.window.apply_changes([(occ, occ.start + hour, occ.end + hour)])
    din.answer(scope)
    assert [start for _t, start in din.shown()] == [TEN + n * DAY + hour * (n in moved) for n in range(5)]
    if scope != "cancel":
        undo(din)
        assert [start for _t, start in din.shown()] == [TEN + n * DAY for n in range(5)]


def test_the_arrow_keys_move_and_resize(din):
    din.window.go_to(TEN.date())
    din.window.stack.set_visible_child_name("day")
    din.pause(0.4)
    din.add("Lunch", TEN)
    din.pick("Lunch")
    grid = din.window.view().grid
    snap = timedelta(minutes=din.window.config["snap-minutes"])
    assert grid._on_key(Gdk.KEY_Down, Gdk.ModifierType(0)) and grid._on_key(Gdk.KEY_Down, Gdk.ModifierType(0))
    assert grid._on_key(Gdk.KEY_Down, Gdk.ModifierType.CONTROL_MASK)
    din.pause(1.2)
    din.settle()
    [occ] = din.pick("Lunch")
    assert (occ.start, occ.end) == (TEN + 2 * snap, TEN + timedelta(hours=1) + 3 * snap)
    grid._on_key(Gdk.KEY_Down, Gdk.ModifierType(0))
    din.do("select-none")  # Escape, before it's saved
    din.pause(1.2)
    assert din.shown() == [("Lunch", TEN + 2 * snap)]


def test_resizing_what_the_arrow_keys_moved_out_of_sight(din):
    din.window.go_to(TEN.date())
    din.window.stack.set_visible_child_name("day")
    din.pause(0.4)
    din.add("Lunch", TEN)
    din.pick("Lunch")
    grid = din.window.view().grid
    assert grid._on_key(Gdk.KEY_Left, Gdk.ModifierType(0))
    assert not grid._on_key(Gdk.KEY_Down, Gdk.ModifierType.CONTROL_MASK)  # it's on another day now
    din.settle()
    assert din.shown() == [("Lunch", TEN - DAY)]


def test_restored_from_recently_deleted(din):
    din.add("Lunch", TEN)
    din.pick("Lunch")
    din.do("delete")
    din.settle()
    entry = din.window.trash.shown()[0]
    din.do("recently-deleted")
    din.window.deleted.restore(entry, "Lunch")
    din.settle()
    assert din.shown() == [("Lunch", TEN)] and entry not in din.window.trash.shown()
    undo(din)
    assert din.shown() == [] and entry.id in {e.id for e in din.window.trash.shown()}


@pytest.mark.parametrize("all_day", [False, True], ids=["timed", "all day"])
@pytest.mark.parametrize(
    "day, rule",
    [
        (15, {"bymonthday": 15}),
        (15, {}),  # RRULE:FREQ=MONTHLY: the day it starts
        (15, {"bymonthday": 15, "interval": 2, "count": 6}),
        (15, {"bymonthday": 15, "until": date(2027, 12, 15)}),
        (16, {"byday": [(4, 3)]}),  # the third Friday
        (30, {"byday": [(4, -1)]}),  # the last
    ],
    ids=["day", "plain", "count", "until", "third", "last"],
)
def test_a_monthly_event_opens_in_the_form(din, day, rule, all_day):
    start = datetime(2026, 10, day, 0 if all_day else 10)
    end = start + (DAY if all_day else timedelta(hours=1))
    event = Event("Rent", start, end, all_day=all_day, freq=Freq.MONTHLY, **rule)
    event.calendar = din.window.default_calendar()
    din.window.add_events([event], "Add")
    din.settle()
    shown = lambda: [  # noqa: E731
        (o.event.title, o.start) for o in din.backend.occurrences(start, start + timedelta(days=200))
    ]
    before = shown()
    assert len(before) > 2
    occ = din.backend.occurrences(start, start + timedelta(days=200))[1]  # on another day of the month
    din.window.edit_occurrence(occ)
    form = din.window.get_visible_dialog()
    assert form is not None and form.monthly_row.get_visible()
    assert form._rule() == form._initial_rule
    form.title_row.set_text("New rent")
    form._save()
    if din.window.get_visible_dialog():  # this one, or all of them?
        din.answer(Scope.ALL)
    din.settle()
    assert shown() == [("New rent", at) for _title, at in before]


def test_editing_in_the_form(din):
    din.add("Lunch", TEN, location="Main St")
    din.pick("Lunch")
    din.do("edit")
    form = din.window.get_visible_dialog()
    assert form.location_row.get_text() == "Main St"
    form.title_row.set_text("Late lunch")
    form._save()
    din.settle()
    [occ] = din.pick("Late lunch")
    assert (occ.start, occ.event.location) == (TEN, "Main St")


def test_an_outlook_event_keeps_its_time_zone(din):
    """The form shows the time there, as its calendar has the zone: no computer knows the name."""
    text = (Path(__file__).parents[1] / "data" / "outlook.ics").read_text()
    text = text.replace("-0400", "+0200").replace("-0500", "+0100")  # not the tests' own time
    backend, calendar = din.backend, din.window.default_calendar()
    backend.import_text(calendar, text)
    day = datetime(2026, 10, 15)
    found = lambda: [o for o in backend.occurrences(day, day + DAY) if not o.event.all_day]  # noqa: E731
    din.wait(found)
    [occ] = found()
    assert occ.start == day.replace(hour=8)

    def written() -> list[str]:
        [comp] = backend.calendars[calendar].components(occ.event.uid)
        return [line for line in comp.as_ical_string().split("\r\n") if line.startswith(("DTSTART", "DTEND"))]

    before = written()
    assert before[0] == "DTSTART;TZID=Eastern Standard Time:20261015T140000"
    din.window.edit_occurrence(occ)
    form = din.window.get_visible_dialog()
    assert (form._start_time.get_time(), form._end_time.get_time()) == (time(14), time(15))
    form.title_row.set_text("Renamed")
    form._save()
    din.settle()
    [occ] = found()
    assert (occ.event.title, occ.start) == ("Renamed", day.replace(hour=8))
    assert written() == before

    din.window.edit_occurrence(occ)
    form = din.window.get_visible_dialog()
    form._start_time.set_time(time(16))
    form._save()
    din.settle()
    [occ] = found()
    assert occ.start == day.replace(hour=10)
    assert written()[0] == "DTSTART;TZID=Eastern Standard Time:20261015T160000"
