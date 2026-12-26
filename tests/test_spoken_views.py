# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""What the views tell screen readers: worked out after drawing, and always the newest."""

from types import SimpleNamespace

import pytest

import din.application  # noqa: F401  (loads the UI files)

from gi.repository import Adw, GLib, Gtk  # isort: skip

if not Gtk.init_check():
    pytest.skip("needs a display", allow_module_level=True)
Adw.init()

from din.widgets.canvas import Canvas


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


def test_only_a_change_makes_new_lists(canvas):
    canvas.set_accessible_items(lambda: [day("Monday", "Gym")])
    settle()
    [before] = lists(canvas)
    canvas.set_accessible_items(lambda: [day("Monday", "Gym")])
    settle()
    assert lists(canvas) == [before]  # a screen reader may be reading it
    canvas.set_accessible_items(lambda: [day("Monday", "Gym. Closed at 9:00")])  # in the same place
    settle()
    assert lists(canvas) != [before] and canvas._a11y_items[0][2] == ("Gym. Closed at 9:00",)
