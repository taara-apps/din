# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Quick add's form: what it shows while you type, what it adds, and moving to a small
window of its own and back. (test_quickadd.py is about understanding the text.)"""

import os
from datetime import date, datetime, time, timedelta
from types import SimpleNamespace

import pytest

import din.application  # noqa: F401  (loads the UI files)
from din.model.models import Event, Task
from din.model.templates import Template, Templates
from din.widgets import quickwindow
from din.widgets.quickadd import QuickAdd
from din.widgets.quickwindow import QuickAddWindow

from gi.repository import Adw, GLib, GObject, Gtk  # isort: skip

if not Gtk.init_check():
    pytest.skip("needs a display", allow_module_level=True)
Adw.init()

TOMORROW = date.today() + timedelta(days=1)
WORK = SimpleNamespace(uid="work", name="Work", color="#3584e4", readonly=False)
CHORES = SimpleNamespace(uid="chores", name="Chores", color="#26a269", readonly=False)


class Calendars(GObject.Object):
    __gtype_name__ = "DinTestCalendars"
    __gsignals__ = {"calendars-changed": (GObject.SignalFlags.RUN_FIRST, None, ())}

    def __init__(self):
        super().__init__()
        self.starting = False
        self.all, self.lists = [WORK], [CHORES]
        self.before: list[Event] = []

    def calendar(self, uid):
        return next((c for c in [*self.all, *self.lists] if c.uid == uid), None)

    def writable_task_lists(self):
        return self.lists

    def used_before(self, typed):
        return [ev for ev in self.before if ev.title.casefold().startswith(typed.casefold())]


class Host:
    """As much of the main window as quick add uses, writing down what it's asked to do."""

    def __init__(self, folder):
        self.backend = Calendars()
        self.config = {"quick-add-kind": "event"}
        self.templates = Templates(folder)
        self.target = TOMORROW
        self.quick_only = True
        self.busy: list[str] = []
        self.done: list[tuple] = []

    def default_duration(self):
        return timedelta(hours=1)

    def default_calendar(self):
        return self.backend.all[0].uid if self.backend.all else None

    def default_reminders(self, all_day):
        return [] if all_day else [10]

    def overlaps_for(self, _uid):
        return lambda _start, _end: self.busy

    def parse_task(self, text):
        return Task(title=text.strip(), due=None, list="chores")

    def get_application(self):
        return None

    def __getattr__(self, name):
        if name not in ("add_events", "create_task", "edit_new", "new_task_details", "toast", "present"):
            raise AttributeError(name)
        return lambda *args, **_kwargs: self.done.append((name, *args))


@pytest.fixture
def host(tmp_path):
    return Host(tmp_path)


@pytest.fixture
def quick(host):
    form = QuickAdd(host)
    yield form
    if form.own_window:
        form.own_window.close()


def test_it_shows_what_the_text_means(host, quick):
    host.busy = ["Standup"]
    quick.entry.set_text("Lunch with Sam 1pm")
    assert quick.title.get_label() == "Lunch with Sam" and quick.details.get_label() == "Work"
    assert quick.stack.get_visible_child() is quick.result and quick.add_button.get_sensitive()
    assert quick.overlap.get_visible() and "Standup" in quick.overlap_text.get_label()
    quick.entry.set_text("")
    assert quick.stack.get_visible_child() is quick.hint and not quick.add_button.get_sensitive()
    assert not quick.overlap.get_visible()


def test_enter_adds_the_event_on_the_day_last_clicked(host, quick):
    quick.entry.set_text("Lunch with Sam 1pm")
    quick.entry.emit("activate")
    [(what, [ev], label)] = host.done
    assert what == "add_events" and "Lunch with Sam" in label
    assert (ev.title, ev.start, ev.calendar) == (
        "Lunch with Sam",
        datetime.combine(TOMORROW, time(13)),
        "work",
    )
    assert ev.end - ev.start == timedelta(hours=1) and ev.reminders == [10]


def test_nothing_typed_adds_nothing(host, quick):
    for text in ("Lunch", ""):
        quick.entry.set_text(text)
    quick.entry.emit("activate")
    assert host.done == []


def test_without_a_calendar_it_says_why(host, quick):
    host.backend.all = []
    quick.entry.set_text("Lunch 1pm")
    quick.entry.emit("activate")
    assert [what for what, *_rest in host.done] == ["toast"]


def test_edit_details_opens_the_full_form(host, quick):
    quick.entry.set_text("Lunch 1pm")
    quick.edit_button.emit("clicked")
    [(what, ev)] = host.done
    assert what == "edit_new" and ev.title == "Lunch"


def test_a_template_gives_what_it_has(host, quick):
    gym = Template(name="Gym session", minutes=45, location="Main St", id="gym")
    host.templates.put(gym)
    quick.entry.set_text("gym session 6pm")
    quick.entry.emit("activate")
    [(_what, [ev], _label)] = host.done
    assert (ev.title, ev.location) == ("Gym session", "Main St")
    assert ev.end - ev.start == timedelta(minutes=45)
    assert quick.event_of(gym).title == "Gym session"


def test_picking_an_event_used_before_keeps_the_time_typed(host, quick):
    start = datetime(2026, 3, 2, 9)
    host.backend.before = [
        Event("Yoga class", start, start + timedelta(minutes=90), location="Studio", calendar="work", uid="y")
    ]
    quick.entry.set_text("yo 6pm")
    quick.suggestions.on_pick(Template.of(host.backend.before[0]))
    assert quick.entry.get_text() == "Yoga class 6pm "
    quick.entry.emit("activate")
    [(_what, [ev], _label)] = host.done
    assert (ev.title, ev.location, ev.start.hour) == ("Yoga class", "Studio", 18)
    assert ev.end - ev.start == timedelta(minutes=90)


def test_in_its_own_window_and_back(host, quick):
    form, closed = quick.get_child(), []
    quick.open_alone(lambda: closed.append(True))
    window = quick.own_window
    assert quick.get_child() is None and form.get_root() is window
    quick.open_alone(lambda: closed.append("again"))
    assert quick.own_window is window
    quick.entry.set_text("Lunch 1pm")
    quick.entry.emit("activate")
    [(_what, [ev], _label)] = host.done
    # Today, not the day clicked in the calendar.
    assert ev.start == datetime.combine(date.today(), time(13))
    assert quick.own_window is None and quick.get_child() is form and closed == [True]
    assert quick.entry.get_text() == ""


def test_shift_enter_stays_open_for_the_next_one(host, quick):
    host.config["quick-add-kind"] = "task"
    quick.open_alone(lambda: None)
    quick.entry.set_text("Buy milk")
    assert quick.details.get_label() == "Chores" and not quick.suggestions.get_visible()
    quick.own_window._on_add_more()
    [(what, list_uid, task)] = host.done
    assert (what, list_uid, task.title) == ("create_task", "chores", "Buy milk")
    assert quick.own_window is not None and quick.entry.get_text() == ""
    assert "Buy milk" in quick.hint.get_label()


def test_edit_details_in_its_own_window_brings_the_main_one(host, quick):
    host.config["quick-add-kind"] = "task"
    quick.open_alone(lambda: None)
    quick.entry.set_text("Buy milk")
    quick.edit_button.emit("clicked")
    assert host.done == [("present",), ("new_task_details", "Buy milk")]
    assert not host.quick_only and quick.own_window is None


def test_a_calendar_that_arrives_later_can_be_added_to(host, quick):
    host.backend.starting = True
    quick.open_alone(lambda: None)
    quick.entry.set_text("Lunch 1pm")
    assert not quick.add_button.get_sensitive()
    host.backend.starting = False
    host.backend.emit("calendars-changed")
    assert quick.add_button.get_sensitive()


def test_it_goes_under_the_button_that_shows(host, quick):
    window = Gtk.Window(child=Gtk.Box())
    buttons = [Gtk.Button(), Gtk.Button()]
    for button in buttons:
        window.get_child().append(button)
    window.present()
    for button in buttons:
        quick.open_under(button)
        assert quick.get_parent() is button
    quick.popdown()
    for _ in range(200):
        GLib.MainContext.default().iteration(False)
    assert quick.get_parent() is None
    window.destroy()


@pytest.mark.parametrize("own_choice", [None, "cairo"])
def test_the_small_window_chooses_how_to_draw_for_itself_alone(monkeypatch, own_choice):
    """Programs Din opens don't inherit it, and someone's own choice is kept."""
    if own_choice:
        monkeypatch.setenv("GSK_RENDERER", own_choice)
    else:
        monkeypatch.delenv("GSK_RENDERER", raising=False)
    seen = []
    base = SimpleNamespace(do_realize=lambda _w: seen.append(os.environ.get("GSK_RENDERER")))
    monkeypatch.setattr(quickwindow, "Adw", SimpleNamespace(ApplicationWindow=base))
    QuickAddWindow.do_realize(None)
    assert seen == [own_choice or "gl"]
    assert os.environ.get("GSK_RENDERER") == own_choice
