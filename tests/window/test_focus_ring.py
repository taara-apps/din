# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""The outline around the half hour the arrow keys are at."""

from datetime import date, datetime, time, timedelta

import pytest

import din.application  # noqa: F401  (loads the UI files)
from din.widgets import timegrid

TEN = datetime.combine(date.today(), time(10))


@pytest.fixture
def rings(din, monkeypatch):
    """How many outlines the week draws, each time it is drawn."""
    drawn = []
    ring = timegrid.focus_ring
    monkeypatch.setattr(timegrid, "focus_ring", lambda *args: (drawn.append(args), ring(*args)))
    for part in (timegrid._Grid, timegrid._Header):  # a hidden desktop's window is never the active one
        monkeypatch.setattr(part, "has_focus", lambda self: self.is_focus())
    din.window.stack.set_visible_child_name("week")
    din.window.go_today()
    din.pause(0.5)
    din.window.set_focus_visible(True)

    def now() -> int:
        din.window.view().grab_focus()
        din.window.set_focus_visible(True)
        din.settle()
        drawn.clear()
        din.window.view().grid.queue_draw()
        din.window.view().header.queue_draw()
        din.pause(0.1)
        return len(drawn)

    now.drawn = drawn
    return now


@pytest.mark.parametrize("all_day", [False, True])
def test_not_over_the_event_just_added(din, rings, all_day):
    din.window.select(None, TEN.date() if all_day else TEN)
    assert rings() == 1 or all_day  # a day's outline shows while the all-day events have focus
    din.window.create_event(TEN, TEN + timedelta(minutes=75), all_day)
    form = din.window.get_visible_dialog()
    form.title_row.set_text("test01")
    din.pause(0.3)
    rings.drawn.clear()
    form._save()
    din.wait(lambda: din.window.selection)
    din.window.set_focus_visible(True)
    din.pause(0.5)
    assert [o.event.title for o in din.window.selection] == ["test01"]
    assert not rings.drawn  # nor for a moment, while it's being saved
    assert rings() == 0


def test_back_when_nothing_is_selected(din, rings):
    din.window.select(None, TEN)
    din.window.create_event(TEN, TEN + timedelta(minutes=75), False)
    din.window.get_visible_dialog().title_row.set_text("test01")
    din.window.get_visible_dialog()._save()
    din.wait(lambda: din.window.selection)
    din.settle()
    din.window.select_none()
    assert rings() == 1


def test_the_all_day_events_have_one_of_their_own(din, rings):
    din.add("Fair", TEN.replace(hour=0), 24 * 60, all_day=True)
    din.window.select(None, TEN.date())
    header = din.window.view().header

    def drawn() -> int:
        header.grab_focus()
        din.window.set_focus_visible(True)
        din.settle()
        rings.drawn.clear()
        header.queue_draw()
        din.pause(0.1)
        return len(rings.drawn)

    assert drawn() == 1
    din.pick("Fair")
    assert drawn() == 0
