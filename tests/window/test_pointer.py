# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Dragging in the views: events, their edges, empty places and boxes."""

from datetime import date, datetime, time, timedelta

import pytest

import din.application  # noqa: F401  (loads the UI files)
from din.widgets.canvas import ALT, CONTROL

from gi.repository import Gdk  # isort: skip

DAY, HOUR = timedelta(days=1), timedelta(hours=1)
MONDAY = date.today() - timedelta(days=date.today().weekday()) + timedelta(days=7)
TEN = datetime.combine(MONDAY + DAY, time(10))  # a Tuesday: in the middle of every week
NONE = Gdk.ModifierType(0)


def box_of(canvas, title: str) -> tuple:
    """Where an event was drawn."""
    for *box, kind, payload in canvas._hits.items:
        occ = payload[0] if isinstance(payload, tuple) else payload
        if kind == "occ" and occ.event.title == title:
            return tuple(box)
    raise AssertionError(f"{title} isn’t shown")


class Pointer:
    def __init__(self, din, canvas):
        self.din, self.canvas = din, canvas

    def drag(self, x: float, y: float, dx: float, dy: float, held=NONE, drop: bool = True) -> None:
        self.canvas._held = held
        self.canvas._on_drag_begin(None, x, y)
        for part in (0.5, 1):
            self.canvas._drag_to(dx * part, dy * part)
        if drop:
            self.canvas._on_drag_end(None, dx, dy)
            self.canvas._held = NONE
            self.din.settle()
            self.din.pause(0.2)


@pytest.fixture
def week(din):
    din.window.stack.set_visible_child_name("week")
    din.window.go_to(TEN.date())
    din.pause(0.5)
    din.window.view().reveal(TEN + 3 * HOUR)
    din.add("Lunch", TEN)
    din.window.select_none()
    din.pause(0.4)
    return Pointer(din, din.window.view().grid)


def sizes(din) -> tuple[float, float]:
    """How wide a day is, and how high an hour."""
    view = din.window.view()
    return view.col_width(view.grid.get_width()), view.metrics().hour_h


def test_to_another_day_and_time(din, week):
    day, hour = sizes(din)
    x, y, w, h = box_of(week.canvas, "Lunch")
    week.drag(x + w / 2, y + h / 2, day, hour)
    assert din.shown() == [("Lunch", TEN + DAY + HOUR)]
    din.do("undo")
    din.settle()
    assert din.shown() == [("Lunch", TEN)]


def test_a_copy_with_alt(din, week):
    day, _hour = sizes(din)
    x, y, w, h = box_of(week.canvas, "Lunch")
    week.drag(x + w / 2, y + h / 2, day, 0, ALT)
    assert din.shown() == [("Lunch", TEN), ("Lunch", TEN + DAY)]


@pytest.mark.parametrize("edge", ["start", "end"])
def test_by_its_edge(din, week, edge):
    _day, hour = sizes(din)
    x, y, w, h = box_of(week.canvas, "Lunch")
    if edge == "start":
        week.drag(x + w / 2, y + 2, 0, -hour)
    else:
        week.drag(x + w / 2, y + h - 2, 0, hour)
    [occ] = din.pick("Lunch")
    assert (occ.start, occ.end) == ((TEN - HOUR, TEN + HOUR) if edge == "start" else (TEN, TEN + 2 * HOUR))


def test_escape_puts_it_back(din, week):
    x, y, w, h = box_of(week.canvas, "Lunch")
    week.drag(x + w / 2, y + h / 2, *sizes(din), drop=False)
    assert week.canvas.dragging
    din.do("select-none")
    week.canvas._on_drag_end(None, *sizes(din))
    din.settle()
    assert din.shown() == [("Lunch", TEN)] and not week.canvas.dragging


def test_over_an_empty_place_makes_an_event(din, week):
    day, hour = sizes(din)
    x, y, w, h = box_of(week.canvas, "Lunch")
    week.drag(x + w / 2 + day, y + 2, 0, 1.6 * hour)
    form = din.window.get_visible_dialog()
    form.title_row.set_text("Trip")
    form._save()
    din.settle()
    [occ] = din.pick("Trip")
    snap = timedelta(minutes=din.window.config["snap-minutes"])
    assert occ.start == TEN + DAY and abs(occ.end - occ.start - 1.6 * HOUR) <= snap


def test_a_box_selects_what_it_touches(din, week):
    day, hour = sizes(din)
    din.add("Walk", TEN + DAY)
    din.add("Late", TEN + 2 * DAY)
    din.window.select_none()
    din.pause(0.4)
    x, y, w, h = box_of(week.canvas, "Lunch")
    week.drag(x + 1, y - 20, day + w / 2, 40, CONTROL)
    assert sorted(o.event.title for o in din.window.selection) == ["Lunch", "Walk"]


def test_in_the_month(din):
    din.window.stack.set_visible_child_name("month")
    din.window.go_to(TEN.date())
    din.add("Lunch", TEN)
    din.window.select_none()
    din.pause(0.5)
    canvas = din.window.view()
    canvas = getattr(canvas, "grid", canvas)
    x, y, w, h = box_of(canvas, "Lunch")
    Pointer(din, canvas).drag(x + w / 2, y + h / 2, w + 8, 0)
    assert din.shown() == [("Lunch", TEN + DAY)]


def test_a_click_shows_the_event(din, week):
    x, y, w, h = box_of(week.canvas, "Lunch")
    week.canvas.on_click(x + w / 2, y + h / 2)
    popover = din.window._event_popover
    assert popover is not None
    from gi.repository import Gtk

    assert din.find(popover, Gtk.Label, lambda label: label.get_label() == "Lunch")
    popover.popdown()
    din.wait(lambda: din.window._event_popover is None)
    week.canvas.on_double(x + w / 2, y + h / 2)
    assert din.window.get_visible_dialog().title_row.get_text() == "Lunch"


def test_a_drag_is_drawn_only_where_it_would_land_somewhere_new(din, week, monkeypatch):
    drawn = []
    monkeypatch.setattr(week.canvas, "show_drag", lambda: drawn.append(1))
    x, y, w, h = box_of(week.canvas, "Lunch")
    _day, hour = sizes(din)
    week.canvas._on_drag_begin(None, x + w / 2, y + h / 2)
    week.canvas._drag_to(0, hour)
    before = len(drawn)
    for more in range(1, 4):
        week.canvas._drag_to(0, hour + more / 10)
    assert before and len(drawn) == before
    week.canvas._drag_to(0, 2 * hour)
    assert len(drawn) == before + 1
    week.canvas.cancel_drag()
