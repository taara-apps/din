# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Closed dialogs and replaced rows are freed, not kept until Din quits."""

import gc
from datetime import date, datetime, time
from time import monotonic, sleep
from types import SimpleNamespace
from weakref import ref

import pytest

import din.application  # noqa: F401  (loads the UI files)
from din import places
from din.model.models import Event, Occurrence, Task
from din.printing import PrintOptions

from gi.repository import Adw, GLib, GObject, Gtk  # isort: skip

if not Gtk.init_check():
    pytest.skip("needs a display", allow_module_level=True)
Adw.init()

from din.widgets.agenda import AgendaView
from din.widgets.colorrow import ColorRow
from din.widgets.dock import ITEMS, DockPage
from din.widgets.editor import CalendarChoice, EventEditor
from din.widgets.letgo import let_go, watch_dialogs, weakly
from din.widgets.pickers import DateButton, TimeButton
from din.widgets.place_search import PlaceSearch
from din.widgets.print_dialog import PrintDialog
from din.widgets.shortcuts import ShortcutsDialog
from din.widgets.tasks import TaskDialog
from din.widgets.templates import TemplatesDialog

CALENDARS = [CalendarChoice("home", "Home", "#3584e4")]
EVENT = Event("Lunch", datetime(2026, 5, 4, 12), datetime(2026, 5, 4, 13), calendar="home", reminders=[10])


def editor() -> EventEditor:
    return EventEditor(EVENT, heading="Edit Event", calendars=CALENDARS, on_save=lambda _e: None)


def task_dialog() -> TaskDialog:
    return TaskDialog(Task("Call"), lists=CALENDARS, on_save=lambda _t: None)


def templates() -> TemplatesDialog:
    none = SimpleNamespace(all=[])
    return TemplatesDialog(none, CALENDARS, on_change=lambda: None, on_use=lambda _t: None)


def print_dialog() -> PrintDialog:
    nothing = lambda *_args: []  # noqa: E731
    return PrintDialog(date(2026, 5, 4), PrintOptions(), nothing, on_change=nothing, toast=nothing)


def in_a_dialog(make) -> Adw.Dialog:
    """A dialog with a part that calls back to it."""
    dialog = Adw.Dialog()
    dialog.changed = lambda *_args: dialog.close()
    dialog.part = make(dialog.changed)
    dialog.set_child(dialog.part)
    return dialog


def date_picker() -> Adw.Dialog:
    dialog = in_a_dialog(lambda changed: DateButton(date(2026, 5, 4), changed))
    dialog.part._show_month()
    return dialog


def time_picker() -> Adw.Dialog:
    dialog = in_a_dialog(lambda changed: TimeButton(time(12, 30), changed))
    dialog.part._show_wheels()
    return dialog


def color_row() -> Adw.Dialog:
    return in_a_dialog(lambda changed: ColorRow("#3584e4", changed))


def bar_items() -> Adw.Dialog:
    """The Bottom Bar page of Preferences, after a row was moved."""
    config = {"footbar": True, "dock": [item for item, _name, _description in ITEMS[:3]]}
    window = SimpleNamespace(config=config, dock=SimpleNamespace(rebuild=lambda: None))
    dialog = in_a_dialog(lambda _changed: DockPage(window))
    dialog.part._list._slide(0, 1)  # at once: it isn't on screen
    assert config["dock"][:2] == [ITEMS[1][0], ITEMS[0][0]]
    return dialog


def parts(widget: Gtk.Widget) -> list[ref]:
    """The widget and the ones of Din's own in it."""
    found = [ref(widget)]
    child = widget.get_first_child()
    while child is not None:
        found += [it for it in parts(child) if type(it()).__module__.startswith("din.")]
        child = child.get_next_sibling()
    return found


def kept(them: list[ref], wait_s: float = 2) -> list[str]:
    """What's still there. Waits, for timers that hold a dialog until they run."""
    until = monotonic() + wait_s
    while True:
        while GLib.MainContext.default().iteration(False):
            pass
        gc.collect()
        left = [type(it()).__name__ for it in them if it() is not None]
        if not left or monotonic() > until:
            return left
        sleep(0.02)


@pytest.mark.parametrize(
    "make",
    [
        editor,
        task_dialog,
        print_dialog,
        ShortcutsDialog,
        templates,
        date_picker,
        time_picker,
        color_row,
        bar_items,
    ],
)
def test_a_dialog_that_was_let_go_is_freed(make):
    dialog = make()
    them = parts(dialog)
    if dialog.get_child():
        them += parts(dialog.get_child())
    let_go(dialog)
    del dialog
    assert not kept(them)


def test_only_dins_own_handlers_are_disconnected():
    """An Adw.ActionRow follows its list with a handler of its own. Without it, the row
    keeps pointing to a list that's freed, and crashes."""
    clicks = []
    rows, row = Gtk.ListBox(), Adw.ActionRow()
    rows.append(row)
    row.connect("activated", lambda _r: clicks.append(1))
    let_go(rows)
    row.emit("activated")
    assert not clicks
    rows.remove(row)
    signal = GObject.signal_lookup("row-activated", Gtk.ListBox)
    assert not GObject.signal_has_handler_pending(rows, signal, 0, True)


def test_a_window_lets_go_of_a_dialog_only_once_it_is_closed():
    clicks = []

    class Counter(Adw.Dialog):
        def __init__(self):
            super().__init__()
            self.button = Gtk.Button()
            self.button.connect("clicked", lambda _b: clicks.append(self.get_title()))
            self.set_child(self.button)

    window = Adw.ApplicationWindow(content=Gtk.Label())
    watch_dialogs(window)
    dialog = Counter()
    it = ref(dialog)
    dialog.present(window)
    assert kept([it], 0)
    dialog.button.emit("clicked")
    assert len(clicks) == 1  # still works
    dialog.force_close()
    del dialog
    assert not kept([it])
    window.destroy()


def test_pickers_still_answer():
    """Their callbacks are weak, so they'd fail without a word."""
    told = []
    day = DateButton(date(2026, 5, 4), lambda: told.append("date"))
    day._show_month()
    clock = TimeButton(time(12, 30), lambda: told.append("time"))
    clock._show_wheels()
    gc.collect()
    day._month._on_pick(date(2026, 5, 20))
    assert day.get_date() == date(2026, 5, 20)
    minutes = clock._wheels[1]
    minutes._go(minutes._target + 1)  # at once: it isn't on screen
    assert clock.get_time() != time(12, 30) and minutes._at == minutes._target
    assert told[0] == "date" and "time" in told


def test_a_closed_dialog_searches_for_no_more_places(monkeypatch):
    searches = []
    monkeypatch.setattr(places, "search", lambda text, _near, show, _stop: searches.append((text, show)))
    dialog = Adw.Dialog()
    entry = Adw.EntryRow()
    dialog.set_child(entry)
    search = PlaceSearch(entry, on_pick=lambda _p: None)
    search._search("Byward")
    entry.set_text("Byward Market")  # searched for in a moment
    waiting = search._timer
    let_go(dialog)
    assert waiting and GLib.MainContext.default().find_source_by_id(waiting) is None
    text, show = searches.pop()
    show([places.Place("Byward Market", "Ottawa", 45.4, -75.7)])  # too late
    assert text == "Byward" and search.list.get_first_child() is None and not searches


def test_agenda_rows_are_freed():
    host = SimpleNamespace(
        new_event=lambda: None,
        select=lambda *_args: None,
        show_context_menu=lambda *_args: None,
        place_warning=lambda _occ: None,
        spoken_event=lambda _occ: "Lunch",
        backend=SimpleNamespace(calendar=lambda _uid: None),
    )
    row = AgendaView(host)._row(Occurrence(EVENT, EVENT.start, EVENT.end), EVENT.start.date())
    it = ref(row)
    del row
    assert not kept([it])


def test_weakly_calls_until_the_object_is_gone():
    class Thing:
        def double(self, n: int) -> int:
            return n * 2

    thing = Thing()
    double = weakly(thing.double)
    assert double(4) == 8
    del thing
    gc.collect()
    assert double(4) is None
