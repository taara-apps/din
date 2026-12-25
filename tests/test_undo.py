# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Undo in the window: what happens to the change when it can't be undone."""

from datetime import datetime
from types import SimpleNamespace

import pytest

import din.application  # noqa: F401  (loads the UI files)
from din.model.history import History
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
            plan_restore_all=lambda snapshots: snapshots,
            run=lambda _op, done: done(None if error else ["now"], error),
        ),
        toast=told.append,
        _swapping=False,
        _swaps=[],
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
        self._swapping, self._swaps = False, []
        for label, calendar in changes:
            self.history.record(label, [(calendar, label, [])])
        self.backend = SimpleNamespace(
            plan_restore_all=lambda snapshots: snapshots,
            run=lambda snapshots, done: self.waiting.append((snapshots, done)),
        )
        self.toast = lambda _text: None
        self._dismiss_undo = self._update_actions = lambda: None

    def _swap(self, source, target) -> None:
        Window._swap(self, source, target)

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


def test_changes_of_the_same_calendar_are_never_undone_out_of_order(tmp_path):
    window = Undoing(tmp_path, [("old", "good"), ("new", "bad")], {"bad"})
    window.history.undo.insert(1, ("moved", [("good", "x", []), ("bad", "x", [])], []))
    window.undo(3)
    assert window.left == ["old", "moved", "new"]


# -- what was dropped, until its calendar has it ------------------------------------------


def dropped(calendar: str) -> Drop:
    event = Event("Lunch", datetime(2026, 5, 4, 12), datetime(2026, 5, 4, 13), calendar=calendar)
    return Drop(None, Occurrence(event, event.start, event.end), saved=True)


def test_a_dropped_event_waits_for_its_own_calendar():
    file, evolution, unsaved = dropped("file"), dropped("evolution"), dropped("file")
    unsaved.saved = False
    window = SimpleNamespace(
        backend=SimpleNamespace(reported={"file"}),
        refresh=lambda: None,
        _refresh_lists=lambda: None,
        _drops=[file, evolution, unsaved],
    )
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
