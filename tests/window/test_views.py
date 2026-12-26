# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""What the views and the printed pages show: an event is there, in its calendar's colour."""

from datetime import date, datetime, time, timedelta

import cairo
import pytest

import din.application  # noqa: F401  (loads the UI files)
from din import printing
from din.widgets.agenda import AgendaView

from gi.repository import Gdk, Gio, Gtk  # isort: skip

TODAY = date.today()
NOON = datetime.combine(TODAY, time(12))
RED = "#e01b24"


def reds(pixels: bytes) -> int:
    """How many of the pixels (blue, green, red, alpha) are about RED."""
    near = lambda value, to: abs(value - to) < 24  # noqa: E731
    return sum(
        near(pixels[i], 0x24) and near(pixels[i + 1], 0x1B) and near(pixels[i + 2], 0xE0)
        for i in range(0, len(pixels), 4)
    )


def drawn(din) -> int:
    view = din.window.view()
    snapshot = Gtk.Snapshot()
    Gtk.WidgetPaintable.new(view).snapshot(snapshot, view.get_width(), view.get_height())
    texture = din.window.get_renderer().render_texture(snapshot.to_node(), None)
    loader = Gdk.TextureDownloader.new(texture)
    loader.set_format(Gdk.MemoryFormat.B8G8R8A8_PREMULTIPLIED)
    return reds(loader.download_bytes()[0].get_data())


@pytest.mark.parametrize("mode", ["day", "week", "month", "agenda"])
def test_an_event_shows_in_its_colour(din, mode):
    din.window.stack.set_visible_child_name(mode)
    din.window.go_today()
    din.pause(0.5)  # the hours glide to the present
    if hasattr(din.window.view(), "reveal"):
        din.window.view().reveal(NOON)
        din.pause(0.5)
    empty = drawn(din)
    din.add("Lunch", NOON, color=RED)
    din.window.select_none()
    din.pause(0.4)
    assert drawn(din) > empty + 20
    din.do("next")
    din.settle()
    assert din.window.current > TODAY or isinstance(din.window.view(), AgendaView)
    din.do("today")
    din.settle()
    assert din.window.current == TODAY


@pytest.fixture
def menu(din):
    """The menu for what's selected: each item's action and label."""
    din.window.stack.set_visible_child_name("week")
    din.window.go_today()
    din.pause(0.3)
    grid = din.window.view().grid
    popover = lambda: din.find(grid, Gtk.PopoverMenu)  # noqa: E731

    def items() -> dict[str, str]:
        assert grid._on_key(Gdk.KEY_Menu, Gdk.ModifierType(0))
        din.wait(popover)
        model, found = popover().get_menu_model(), {}
        for n in range(model.get_n_items()):
            part = model.get_item_link(n, Gio.MENU_LINK_SECTION)
            for i in range(part.get_n_items()):
                about = [part.get_item_attribute_value(i, a, None) for a in ("action", "custom", "label")]
                found[(about[0] or about[1]).get_string()] = about[2].get_string() if about[2] else ""
        popover().popdown()
        din.wait(lambda: popover() is None)
        return found

    return items


def test_the_menu_for_an_empty_place(din, menu):
    din.window.select_none()
    assert list(menu()) == ["win.new-event", "win.paste"]


def test_the_menu_for_events(din, menu):
    din.add("Call", NOON, location="https://meet.jit.si/din")
    din.add("Lunch", NOON)
    din.pick("Call")
    assert list(menu())[:2] == ["app.join", "win.edit"] and menu()["win.delete"] == "_Delete Event"
    din.pick("Call", "Lunch")
    several = menu()
    assert "win.edit" not in several and "win.align-starts" in several
    assert several["win.delete"] == "_Delete 2 Events"
    assert "calendars" not in several  # there's no other one to move them to


def test_the_menu_moves_to_another_calendar(din, menu, other):
    din.add("Lunch", NOON)
    din.pick("Lunch")
    assert "calendars" in menu()


@pytest.mark.parametrize("period", ["day", "week", "month"])
@pytest.mark.parametrize("show", ["calendar", "agenda", "both"])
def test_on_paper(din, tmp_path, period, show):
    def image(occs, name) -> int:
        options = printing.PrintOptions(show=show, period=period)
        first, last = printing.period_range(period, TODAY)
        printing.save_image(printing.Printout(period, first, last, occs, options), str(tmp_path / name))
        return reds(bytes(cairo.ImageSurface.create_from_png(str(tmp_path / name)).get_data()))

    din.add("Lunch", NOON, color=RED)
    occs = din.backend.occurrences(NOON - timedelta(hours=1), NOON + timedelta(hours=1))
    assert image([], "empty.png") == 0 < image(occs, "one.png")


def test_a_pdf_of_the_week(din, tmp_path):
    din.window.stack.set_visible_child_name("week")
    din.window.go_today()
    din.add("Lunch", NOON)
    result = din.window.print_checklist(str(tmp_path / "week.pdf"))
    assert result == Gtk.PrintOperationResult.APPLY
    assert (tmp_path / "week.pdf").read_bytes().startswith(b"%PDF")


def test_the_print_window(din):
    din.add("Lunch", NOON)
    din.do("print")
    din.pause(0.4)
    dialog = din.window.get_visible_dialog()
    assert [o.event.title for occs in dialog.printout().days.values() for o in occs] == ["Lunch"]
