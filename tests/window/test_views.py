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


def test_a_hidden_agenda_leaves_a_narrow_window_narrow(din):
    """It changes its layout only while it's shown, and its wide one pushed the other views
    past the window's edge."""
    window = din.window
    din.add("Lunch", NOON)
    window.stack.set_visible_child_name("agenda")
    din.pause(0.4)
    window.stack.set_visible_child_name("day")
    before = window.get_width(), window.get_height()

    def resize(width: int, height: int) -> None:
        window.set_visible(False)  # a window shown again takes its default size
        window.set_default_size(width, height)
        window.present()
        din.wait(lambda: window.get_width() == width)

    resize(360, 740)
    widths = {}
    for mode in ("day", "agenda", "month"):
        window.stack.set_visible_child_name(mode)
        din.pause(0.4)
        widths[mode] = window.toasts.get_width()
    resize(*before)
    assert widths == {"day": 360, "agenda": 360, "month": 360}


def test_the_agenda_drops_its_rows_when_left_and_builds_them_again(din, monkeypatch):
    monkeypatch.setattr("din.widgets.agenda.KEEP_SECONDS", 1)
    din.add("Lunch", NOON)
    stack = din.window.stack
    stack.set_visible_child_name("agenda")
    agenda = din.window.view()
    din.wait(lambda: agenda._rows)
    stack.set_visible_child_name("week")
    stack.set_visible_child_name("agenda")  # back in time: they stay
    assert not agenda._letting_go and agenda._rows
    stack.set_visible_child_name("week")
    din.wait(lambda: not agenda._rows and agenda._box.get_first_child() is None)
    stack.set_visible_child_name("agenda")
    din.wait(lambda: agenda._rows)


def test_the_chosen_view_flows_to_the_next_one(din):
    ink = din.window.view_toggles.get_parent()
    stack = din.window.stack
    stack.set_visible_child_name("day")
    din.wait(lambda: not ink._looking and not ink._flowing)
    stack.set_visible_child_name("agenda")
    din.wait(lambda: ink._steps)
    assert ink.has_css_class("flowing")
    stack.set_visible_child_name("week")  # halfway: it turns round from where it is
    din.wait(lambda: len(ink._steps) == 2)
    din.wait(lambda: not ink._flowing, 3)
    assert not ink._steps and not ink.has_css_class("flowing")

    settings = Gtk.Settings.get_default()
    settings.set_property("gtk-enable-animations", False)
    try:
        stack.set_visible_child_name("month")
        din.wait(lambda: not ink._looking)
        assert not ink._flowing
    finally:
        settings.set_property("gtk-enable-animations", True)
    stack.set_visible_child_name("day")  # from where it is now
    din.wait(lambda: ink._flowing)
    din.window._fill_view_toggles()
    din.wait(lambda: not ink._flowing, 3)


def test_the_small_months_week_flows_to_the_next_one(din):
    small = din.window.calendar
    ink = small._ink
    din.window.stack.set_visible_child_name("week")
    din.window.go_to(date(2027, 3, 10))
    din.wait(lambda: not ink._looking and not ink._flowing)
    din.window.go_to(date(2027, 3, 24))
    din.wait(lambda: ink._steps)
    [step] = ink._steps
    [band] = [row for row, _n, _b in small._weeks if row.has_css_class("selected")]
    assert step.by[1] == step.by[3] == -2 * band.get_height()  # two weeks down
    din.wait(lambda: not ink._flowing, 3)
    din.window.go_to(date(2027, 5, 5))  # another month: at once
    din.settle()
    assert not ink._flowing and ink._on().has_css_class("selected")
    small._move(1)  # a month without the week that's shown
    din.settle()
    assert ink._on is None and not ink._flowing


def test_the_page_turns(din):
    turner, stack = din.window.turner, din.window.stack
    stack.set_visible_child_name("week")
    din.wait(lambda: turner._old is None and turner._drawn is not None)
    din.do("next")
    assert turner._old is not None and turner._direction == 1
    din.wait(lambda: turner._old is None, 4)
    din.do("previous")
    assert turner._direction == -1
    din.wait(lambda: turner._old is None, 4)
    stack.set_visible_child_name("month")
    assert turner._old is not None and turner._direction == 0
    din.wait(lambda: turner._old is None, 4)


@pytest.mark.parametrize("view", ["day", "week", "month", "agenda"])
def test_the_smallest_window_shows_it_whole(din, view, request):
    before = din.window.get_default_size()
    request.addfinalizer(lambda: din.window.set_default_size(*before))
    din.window.set_default_size(360, 294)
    din.window.stack.set_visible_child_name(view)
    for _n in range(3):
        din.add("Fair", datetime.combine(date.today(), time()), 24 * 60, all_day=True)
    din.pause(0.5)
    assert din.window.get_height() == 294
    assert din.window.get_content().measure(Gtk.Orientation.VERTICAL, -1).minimum <= 294


def test_nothing_is_drawn_when_nothing_happens(din, request):
    """The Year view turned on shows the Day view for a moment, before it's laid out."""
    request.addfinalizer(lambda: turn("show-year-view", False))

    def turn(setting: str, on: bool) -> None:
        din.window.config[setting] = on
        din.window.apply_settings()

    din.window.stack.set_visible_child_name("month")
    din.pause(1)
    turn("show-year-view", True)
    din.pause(1)
    frames = []
    clock = din.window.get_frame_clock()
    handler = clock.connect("after-paint", lambda _c: frames.append(1))
    din.pause(1)
    clock.disconnect(handler)
    assert len(frames) < 20  # not one after the other


def test_world_clocks_keep_their_rows(din, request):
    request.addfinalizer(lambda: show([]))
    rows = lambda: list(din.window.clocks_list.observe_children())  # noqa: E731

    def show(zones: list[str]) -> None:
        din.window.config["world-clocks"] = zones
        din.window._refresh_clocks()

    show(["Asia/Tokyo", "America/Toronto"])
    before = rows()
    assert len(before) == 3 and "Tokyo" in din.find(before[0], Gtk.Label).get_label()
    din.window._refresh_clocks()  # a minute later
    assert rows() == before
    show(["America/Toronto"])
    assert len(rows()) == 2 and din.find(rows()[0], Gtk.Label).get_label() == "Toronto"
