# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""What the views tell screen readers: worked out after drawing, and always the newest."""

from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

import din.application  # noqa: F401  (loads the UI files)
from din.model.models import Event, Occurrence

from gi.repository import Adw, GLib, Gtk  # isort: skip

if not Gtk.init_check():
    pytest.skip("needs a display", allow_module_level=True)
Adw.init()

from din.widgets.canvas import Canvas
from din.window import Window


@pytest.fixture
def canvas() -> Canvas:
    return Canvas(SimpleNamespace(), "Week")


def settle() -> None:
    while GLib.MainContext.default().iteration(False):
        pass


def lists(canvas: Canvas) -> list[Gtk.Widget]:
    """The lists screen readers find, one for each day."""
    return list(canvas._a11y_layer.observe_children())


def day(label: str, *events: str) -> tuple:
    return label, (10.6, 0, 100.2, 50), events


def test_nothing_is_worked_out_while_drawing(canvas):
    asked = []
    canvas.set_accessible_items(lambda: asked.append("first") or [day("Monday", "Gym")])
    canvas.set_accessible_items(
        lambda: asked.append("newest") or [day("Monday", "Gym", "Lunch"), day("Tuesday")]
    )
    assert not asked and not lists(canvas)
    settle()
    assert asked == ["newest"]  # the first was never seen
    assert [len(list(each.observe_children())) for each in lists(canvas)] == [2, 0]
    assert canvas._a11y_items == [
        ("Monday", (10, 0, 100, 50), ("Gym", "Lunch")),
        ("Tuesday", (10, 0, 100, 50), ()),
    ]


def test_only_what_changed_is_set_again(canvas):
    canvas.set_accessible_items(lambda: [day("Monday", "Gym")])
    settle()
    [before] = lists(canvas)
    canvas.set_accessible_items(lambda: [day("Monday", "Gym")])
    settle()
    assert lists(canvas) == [before]  # a screen reader may be reading it
    canvas.set_accessible_items(lambda: [day("Monday", "Gym. Closed at 9:00")])  # in the same place
    settle()
    assert lists(canvas) == [before] and canvas._a11y_items[0][2] == ("Gym. Closed at 9:00",)
    canvas.set_accessible_items(lambda: [day("Tuesday", "Lunch", "Gym"), day("Friday")])
    settle()
    assert [len(list(each.observe_children())) for each in lists(canvas)] == [2, 0]
    canvas.set_accessible_items(lambda: [day("Tuesday", "Gym")])
    settle()
    assert [len(list(each.observe_children())) for each in lists(canvas)] == [1]


def test_what_was_drawn_before_a_change_leaves_nothing_old_behind():
    """The texts of the last picture may be worked out when the event has changed already."""

    class Host:
        place_warning, spoken_event = Window.place_warning, Window.spoken_event
        _spoken_text, _forget_event_texts = Window._spoken_text, Window._forget_event_texts
        place_checker = SimpleNamespace(
            warning=lambda occ: occ.event.location and f"{occ.event.location} is closed"
        )
        backend = SimpleNamespace(calendar=lambda _uid: None)

    def at(title: str, location: str, minutes: int) -> Occurrence:
        start = datetime(2026, 3, 2, 9)
        end = start + timedelta(minutes=minutes)
        return Occurrence(Event(title, start, end, location=location, uid="a"), start, end)

    host, old, new = Host(), at("Lunch", "Café", 30), at("Dinner", "", 60)
    assert old.key == new.key
    host._forget_event_texts()  # it changed, but the new picture isn't drawn yet
    assert host.spoken_event(old).startswith("Lunch") and host.place_warning(old) == "Café is closed"
    assert host.spoken_event(new).startswith("Dinner") and not host.place_warning(new)
    longer = Occurrence(new.event, new.start, new.end + timedelta(hours=1))  # being resized
    assert host.spoken_event(longer) != host.spoken_event(new)
