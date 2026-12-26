# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Undo in the window: what happens to the change when it can't be undone."""

from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

import din.application  # noqa: F401  (loads the UI files)
from din.model.eds import ChangedError
from din.model.history import LIMIT, History
from din.model.models import Event, Occurrence
from din.window import Drop, Window

from gi.repository import GLib, Gtk  # isort: skip

if not Gtk.init_check():
    pytest.skip("needs a display", allow_module_level=True)


@pytest.mark.parametrize("error", [None, GLib.Error("The disk is full")])
def test_an_undo_that_fails_can_be_tried_again(tmp_path, error):
    history, told = History(tmp_path / "history.json"), []
    history.record("Move “Dentist”", [("work", "uid", ["BEGIN:VEVENT"])])
    [entry] = history.undo
    window = SimpleNamespace(
        history=history,
        backend=SimpleNamespace(
            plan_restore_all=lambda snapshots, *_how: snapshots,
            run=lambda _op, done: done(None if error else ["now"], error),
        ),
        toast=told.append,
        _swapping=False,
        _swaps=[],
        _drops=[],
        _dismiss_undo=lambda: None,
        _update_actions=lambda: None,
    )
    Window._swap(window, history.undo, history.redo)
    if error:
        assert history.undo == [entry] and not history.redo and len(told) == 1
    else:
        assert not history.undo and history.redo == [(entry[0], ["now"], entry[2])] and not told


class Undoing:
    """A window whose changes in the calendars in broken can't be undone. Answers come later."""

    def __init__(self, tmp_path, changes: list[tuple[str, str]], broken: set[str]):
        self.history, self.broken, self.waiting = History(tmp_path / "history.json"), broken, []
        self._swapping, self._swaps, self._drops = False, [], []
        for label, calendar in changes:
            self.history.record(label, [(calendar, label, [])])
        self.backend = SimpleNamespace(
            plan_restore_all=lambda snapshots, *_how: snapshots,
            run=lambda snapshots, done: self.waiting.append((snapshots, done)),
        )
        self.toast = lambda _text: None
        self._dismiss_undo = self._update_actions = lambda: None

    def _swap(self, *how) -> None:
        Window._swap(self, *how)

    def undo(self, times: int = 1) -> None:
        for _n in range(times):
            self._swap(self.history.undo, self.history.redo)
        while self.waiting:
            snapshots, done = self.waiting.pop(0)
            bad = any(calendar in self.broken for calendar, *_event in snapshots)
            done(None if bad else snapshots, GLib.Error("The server doesn't answer") if bad else None)

    @property
    def left(self) -> list[str]:
        return [label for label, *_rest in self.history.undo]


def test_quick_undos_wait_for_each_other(tmp_path):
    window = Undoing(tmp_path, [("one", "good"), ("two", "good"), ("three", "good")], set())
    window._swap(window.history.undo, window.history.redo)
    window._swap(window.history.undo, window.history.redo)
    assert len(window.waiting) == 1
    window.undo(0)
    assert window.left == ["one"] and [label for label, *_rest in window.history.redo] == ["three", "two"]


def test_quick_undos_that_fail_keep_their_order(tmp_path):
    window = Undoing(tmp_path, [("one", "bad"), ("two", "bad"), ("three", "bad")], {"bad"})
    window.undo(2)
    assert window.left == ["one", "two", "three"] and not window.history.redo


def test_a_calendar_that_cant_be_changed_doesnt_hold_up_undoing_the_others(tmp_path):
    changes = [("good 1", "good"), ("good 2", "good"), ("bad 1", "bad"), ("bad 2", "bad")]
    window = Undoing(tmp_path, changes, {"bad"})
    window.undo()
    assert window.left[-1] == "bad 2"  # tried again first
    window.undo()
    assert window.left == ["good 1", "bad 1", "bad 2", "good 2"]
    window.undo()
    assert window.left == ["good 1", "bad 1", "bad 2"]
    window.undo()
    assert window.left == ["bad 1", "bad 2", "good 1"]
    window.undo()
    window.broken.clear()
    window.undo(2)
    assert window.left == []


def test_two_calendars_that_cant_be_changed_dont_either(tmp_path):
    changes = [("a", "well"), ("b", "one"), ("c", "well"), ("d", "two")]
    window = Undoing(tmp_path, changes, broken={"one", "two"})
    window.undo(8)
    assert sorted(window.left) == ["b", "d"]
    window.broken = {"two"}  # one answers again
    window.undo(4)
    assert window.left == ["d"]


def test_undos_asked_for_beyond_the_last_are_forgotten(tmp_path):
    window = Undoing(tmp_path, [("a", "x"), ("b", "x")], broken=set())
    window.undo(6)
    for label in "cde":
        window.history.record(label, [("x", label, [])])
    window.undo()
    assert window.left == ["c", "d"]


def test_what_happens_while_an_undo_is_being_written(tmp_path):
    """Deleted for good stays deleted, an old redo doesn't outlive a new change, and an
    undo that fails goes back to its place, also when there are too many to keep."""
    history = History(tmp_path / "history.json")
    for n in range(LIMIT):
        history.record(str(n), [("x", str(n), [])])
    history.take(history.undo)
    history.forget({("x", str(LIMIT - 1)), ("x", "3")}, set())
    history.put_back()
    assert [label for label, *_rest in history.undo] == [str(n) for n in range(LIMIT - 1) if n != 3]
    history.take(history.undo)
    for n in range(3):
        history.record(f"new {n}", [("x", "new", [])])
    history.put_back()
    assert [label for label, *_rest in history.undo][-4:] == [str(LIMIT - 2), "new 0", "new 1", "new 2"]
    history.take(history.undo)
    history.forget({("x", "new")}, set())
    history.done(history.redo, [("x", "new", ["BEGIN:VEVENT"])])
    assert not history.redo
    history.take(history.undo)
    history.done(history.redo, [("x", "y", [])])
    history.take(history.redo)
    history.record("change", [("x", "z", [])])
    history.put_back()
    assert not history.redo


def test_a_redo_can_be_undone_when_something_else_changed_meanwhile(tmp_path):
    history = History(tmp_path / "undo.json")
    history.record("A", [("work", "a", ["old"])])
    history.take(history.undo)
    history.done(history.redo, [("work", "a", ["new"])])
    history.take(history.redo)
    history.record("B", [("work", "b", ["old"])])
    history.done(history.undo, [("work", "a", ["old"])])
    assert [label for label, *_rest in history.undo] == ["B", "A"] and not history.redo


def test_changes_of_the_same_calendar_are_never_undone_out_of_order(tmp_path):
    window = Undoing(tmp_path, [("old", "good"), ("new", "bad")], {"bad"})
    window.history.undo.insert(1, ("moved", [("good", "x", []), ("bad", "x", [])], []))
    window.undo(3)
    assert window.left == ["old", "moved", "new"]


# -- what was dropped, until its calendar has it ------------------------------------------


NOON = datetime(2026, 5, 4, 12)
HOUR = timedelta(hours=1)


def lunch(start: datetime, calendar: str = "evolution") -> Occurrence:
    event = Event("Lunch", start, start + HOUR, calendar=calendar, uid="lunch")
    return Occurrence(event, event.start, event.end)


def dropped(calendar: str) -> Drop:
    return Drop(None, lunch(NOON, calendar), saved=True)


class Dragging:
    """A window with an event at 12 that's dragged about. Its calendar takes a while."""

    _with_drops, _is_waiting, _has = Window._with_drops, Window._is_waiting, Window._has
    _forget_drops, _settled = Window._forget_drops, Window._settled

    def __init__(self):
        self.there = lunch(NOON)  # what the calendar has
        self.backend = SimpleNamespace(
            reported=set(),
            calendar=lambda uid: SimpleNamespace(uid=uid, items={self.there.event.uid: {}}),
            occurrences=lambda start, end, _cals: [
                o for o in [self.there] if o.start < end and o.end > start
            ],
        )
        self.refresh = self._refresh_lists = lambda *_args: None
        self._drops: list[Drop] = []

    def drag(self, *hours: int) -> None:
        """From where it's shown to these hours, one after the other, all written at once."""
        for hour in hours:
            [start] = self.shown()
            to = lunch(NOON.replace(hour=hour))
            self._drops.append(Drop(lunch(start).key, to, saved=True, drag=len(self._drops) + 1))

    def report(self, hour: int | None = None, calendar: str = "evolution") -> None:
        if hour is not None:
            self.there = lunch(NOON.replace(hour=hour))
        self.backend.reported = {calendar}
        Window._on_backend_changed(self)

    def shown(self) -> list[datetime]:
        return [o.start for o in self._with_drops([self.there], NOON - 12 * HOUR, NOON + 12 * HOUR)]

    @property
    def hours(self) -> list[int]:
        return [start.hour for start in self.shown()]


@pytest.mark.parametrize("way", [(13, 14), (13, 12), (13, 12, 13), (13, 14, 12, 15)])
def test_an_event_dragged_twice_quickly_is_shown_once_where_it_was_dropped_last(way):
    window = Dragging()
    window.drag(*way)
    assert window.hours == [way[-1]]
    for hour in way:  # the calendar reports the changes one by one
        window.report(hour)
        assert window.hours == [way[-1]]
    assert not window._drops


def test_a_dropped_event_stays_when_its_calendar_reports_something_else_first():
    window = Dragging()
    window.drag(15)
    window.report()
    window.report(calendar="another")
    assert window.hours == [15] and window._drops
    window.report(15)
    assert window.hours == [15] and not window._drops


def test_a_drop_its_calendar_reports_before_the_write_ends_is_over_once_its_saved():
    """Or undoing it at once would leave it where it was dropped."""
    window = Dragging()
    window.drag(15)
    [drop] = window._drops
    drop.saved = False
    window.report(15)
    assert window._drops == [drop]
    Window._saved_drops(window, [drop])
    assert not window._drops
    window.report(12)
    assert window.hours == [12]


def test_undoing_a_drag_before_the_calendar_reports_it_puts_the_event_back(tmp_path):
    window, undoing = Dragging(), Undoing(tmp_path, [("Move", "evolution")], set())
    window.drag(15)
    undoing._drops = window._drops
    undoing.undo()
    window._drops = undoing._drops
    assert window.hours == [12] and not window._drops


def test_a_dropped_event_that_was_changed_on_the_way_is_shown_as_its_calendar_has_it():
    window = Dragging()
    window.drag(15)
    window.report(16)  # the server's own idea
    assert window.hours == [16] and not window._drops


def test_dragged_there_and_back_it_takes_only_as_long_as_the_calendar_does():
    """Not until Din stops waiting: other changes to the event would show late."""
    window = Dragging()
    window.drag(13, 12)
    window.report(12)
    chain = list(window._drops)
    window.there = lunch(NOON.replace(hour=13))  # it was only passing by
    Window._settled(window, chain)
    assert window.hours == [12] and window._drops
    window.there = lunch(NOON)
    Window._settled(window, chain)
    assert window.hours == [12] and not window._drops


def test_a_drag_back_that_isnt_saved_yet_still_counts():
    window = Dragging()
    window.drag(13, 12)
    window._drops[1].saved = False
    window.report(13)
    window.report(13)
    assert window.hours == [12] and window._drops


def test_days_of_one_series_dragged_together_all_stay():
    """Each lands where the next one was."""

    def day(n: int) -> Occurrence:
        event = Event("Lunch", NOON, NOON + HOUR, calendar="evolution", uid="lunch")
        return Occurrence(event, NOON + timedelta(days=n), NOON + timedelta(days=n) + HOUR)

    window = Dragging()
    window._drops = [Drop(day(n).key, day(n + 1), drag=1) for n in range(3)]
    shown = window._with_drops([day(n) for n in range(3)], NOON, NOON + timedelta(days=9))
    assert [o.start.day - NOON.day for o in shown] == [1, 2, 3]


def test_a_new_event_waits_until_its_calendar_has_it():
    """Reports about its other events, or by other calendars, don't count. (It may not be
    where it was sent: a server can change it.)"""
    items = {"file": {}, "evolution": {}}
    file, evolution, unsaved = dropped("file"), dropped("evolution"), dropped("file")
    unsaved.saved = False
    window = SimpleNamespace(
        backend=SimpleNamespace(
            reported={"file"},
            calendar=lambda uid: SimpleNamespace(uid=uid, items=items[uid]),
            occurrences=lambda *_args: [],
        ),
        refresh=lambda: None,
        _refresh_lists=lambda: None,
        _drops=[file, evolution, unsaved],
    )
    window._has = lambda drop: Window._has(window, drop)
    window._is_waiting = lambda drop: Window._is_waiting(window, drop)
    file.uid = evolution.uid = "new"
    Window._on_backend_changed(window)
    assert window._drops == [file, evolution, unsaved]
    items["file"]["new"] = items["evolution"]["new"] = {}
    Window._on_backend_changed(window)
    assert window._drops == [evolution, unsaved]


def test_a_copy_of_an_event_that_cant_be_changed_waits_for_the_calendar_its_in():
    drop = dropped("read only")
    copy = drop.shown.event.clone()
    window = SimpleNamespace(
        backend=SimpleNamespace(
            calendar=lambda uid: SimpleNamespace(readonly=uid == "read only"),
            plan_create=lambda _calendar, _event: None,
        ),
        config={},
        default_calendar=lambda: "mine",
        refresh=lambda: None,
        _write=lambda _ops, _label, _snapshots, created, **_more: created(["new uid"]),
    )
    Window.add_events(window, [copy], "Copy", drops=[drop])
    assert (drop.shown.event.calendar, drop.shown.event.uid) == ("mine", "new uid")


def test_a_change_made_elsewhere_isnt_undone_unasked(tmp_path):
    """The entry stays the newest one, however often it's tried."""
    window = Undoing(tmp_path, [("one", "a"), ("two", "b")], set())
    asked = []
    window.toast = lambda text, again, button: asked.append((text, again, button))
    for _n in range(2):
        window._swap(window.history.undo, window.history.redo)
        window._swap(window.history.undo, window.history.redo)  # pressed twice: the older one waits too
        window.waiting.pop()[1](None, ChangedError("It has changed since"))
        assert window.left == ["one", "two"] and not window.history.redo and not window.waiting
    text, again, button = asked[-1]
    assert "changed" in text and button == "_Undo Anyway"
    again()
    window.undo(0)
    assert window.left == ["one"] and [label for label, *_rest in window.history.redo] == ["two"]
    asked[0][1]()  # an older message's button: what it was about is undone already
    assert window.left == ["one"] and not window.waiting


def test_how_events_were_left_is_kept_with_the_history(tmp_path):
    history = History(tmp_path / "history.json")
    history.left |= {"work/uid": "abc", "work/other": "def"}
    history.record("Move", [("work", "uid", [])])
    assert History(tmp_path / "history.json").left == {"work/uid": "abc"}  # what can be undone
