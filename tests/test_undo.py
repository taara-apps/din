# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Undo in the window: what happens to the change when it can't be undone."""

from types import SimpleNamespace

import pytest

import din.application  # noqa: F401  (loads the UI files)
from din.model.history import History
from din.window import Window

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
        _dismiss_undo=lambda: None,
        _update_actions=lambda: None,
    )
    Window._swap(window, history.undo, history.redo)
    if error:
        assert history.undo == [entry] and not history.redo and len(told) == 1
    else:
        assert not history.undo and history.redo == [(entry[0], ["now"], entry[2])] and not told
