# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Swiping to the next or previous page: what's a swipe, and that it turns one page."""

from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

import din.application  # noqa: F401  (loads the UI files)
from din.model.models import Event, Occurrence
from din.widgets.agenda import AgendaView
from din.widgets.swipe import DECIDE, SCREEN, Swipe

from gi.repository import Adw, Gdk, Gtk  # isort: skip

if not Gtk.init_check():
    pytest.skip("needs a display", allow_module_level=True)
Adw.init()


def moves(*steps: tuple[float, float]) -> list[int]:
    swipe = Swipe(SCREEN)
    return [turned for step in steps if (turned := swipe.by(*step))]


@pytest.mark.parametrize("way", [1, -1])
def test_a_swipe_turns_one_page_however_long_it_is(way):
    assert moves(*[(way * 10, 0)] * 100) == [way]


def test_going_back_in_the_same_swipe_doesnt_turn_back():
    assert moves(*[(10, 0)] * 10, *[(-10, 0)] * 40) == [1]


def test_a_short_one_does_nothing():
    assert moves((DECIDE, 0), (SCREEN - DECIDE - 1, 0)) == []


def test_scrolling_that_drifts_sideways_stays_scrolling():
    assert moves((2, 20), *[(30, 0)] * 20) == []
    assert moves(*[(10, 10)] * 50) == []


def test_a_swipe_that_drifts_up_or_down_stays_a_swipe():
    assert moves((20, 2), *[(10, 15)] * 10) == [1]


def test_the_next_one_starts_over():
    swipe = Swipe(SCREEN)
    assert swipe.to(-SCREEN, 0) == -1 and swipe.sideways
    swipe.begin()
    assert not swipe.sideways and swipe.to(0, 200) == 0 and not swipe.sideways
    swipe.begin()
    assert swipe.to(SCREEN, 0) == 1


def test_holding_an_event_in_the_agenda_opens_its_menu_like_a_right_click():
    asked = []
    host = SimpleNamespace(
        new_event=lambda: None,
        select=lambda occ, _day: asked.append(occ.event.title),
        show_context_menu=lambda widget, x, y: asked.append((widget, x, y)),
        place_warning=lambda _occ: None,
        spoken_event=lambda _occ: "Lunch",
        backend=SimpleNamespace(calendar=lambda _uid: None),
    )
    start = datetime(2026, 5, 4, 12)
    event = Event("Lunch", start, start + timedelta(hours=1))
    row = AgendaView(host)._row(Occurrence(event, event.start, event.end), start.date())
    controllers = list(row.observe_controllers())
    [hold] = [c for c in controllers if isinstance(c, Gtk.GestureLongPress)]
    [click] = [c for c in controllers if isinstance(c, Gtk.GestureClick)]
    hold.emit("pressed", 5, 6)
    assert asked == ["Lunch", (row, 5, 6)] and hold.get_touch_only()
    click.emit("pressed", 1, 7, 8)
    assert asked[2:] == ["Lunch", (row, 7, 8)] and click.get_button() == Gdk.BUTTON_SECONDARY
