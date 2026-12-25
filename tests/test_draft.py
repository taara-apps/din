# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""The event being added stays on the calendar behind its form, where it was dragged."""

from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

import din.application  # noqa: F401  (loads the UI files)
from din.model.models import Event, Freq
from din.widgets.editor import CalendarChoice, EventEditor
from din.window import Window

from gi.repository import Adw, Gtk  # isort: skip

if not Gtk.init_check():
    pytest.skip("needs a display", allow_module_level=True)
Adw.init()

START = datetime(2026, 12, 23, 1, 45)
END = datetime(2026, 12, 23, 11, 45)


def test_the_form_says_when_the_event_would_be_after_every_change():
    times = []
    form = EventEditor(
        Event("", START, END, calendar="mine"),
        heading="New Event",
        calendars=[CalendarChoice("mine", "Mine", "#3584e4")],
        on_save=lambda _ev: None,
        new=True,
        on_times=times.append,
    )
    assert times[-1] == (START, END)  # as dragged, before anything is changed
    form._start_time.set_time((START + timedelta(hours=1)).time())
    form._on_start_changed()
    assert times[-1] == (START + timedelta(hours=1), END + timedelta(hours=1))
    form._end_time.set_time(START.time())
    form._on_end_changed()
    assert times[-1] is None  # ends before it starts
    form._set_end(END)
    form._on_end_changed()
    form.all_day_row.set_active(True)
    assert times[-1] is None


def test_choosing_another_time_zone_moves_it():
    """Quarter to two in Tokyo is another time here."""
    times = []
    form = EventEditor(
        Event("", START, END, calendar="mine"),
        heading="New Event",
        calendars=[CalendarChoice("mine", "Mine", "#3584e4")],
        on_save=lambda _ev: None,
        new=True,
        on_times=times.append,
    )
    for zone in ("Asia/Tokyo", "Pacific/Honolulu"):
        form.tz_row.set_selected(form._zones.index(zone))
        ev = form.result_event()
        assert times[-1] == (ev.start, ev.end) and ev.tzid == zone


class Adding:
    """A window about to add an event to a calendar."""

    def __init__(self, **calendar):
        cal = SimpleNamespace(**{"visible": True, "readonly": False, "color": "#3584e4"} | calendar)
        self.backend = SimpleNamespace(calendar=lambda _uid: cal)
        self.log: list = []

    def _show_draft(self, times) -> None:
        self.log.append(("draft", times))

    def _drop(self, shown) -> list:
        self.log.append(("shown", [(o.event.title, o.start, o.end, o.color) for _old, o in shown]))
        return ["drop"]

    def add_events(self, events, _label, drops) -> None:
        self.log.append(("added", [ev.title for ev in events], drops))


def test_the_event_takes_the_place_of_its_draft_until_its_calendar_has_it():
    window = Adding()
    Window._add_new(window, Event("Dentist", START, END, calendar="mine"))
    assert window.log == [
        ("draft", None),
        ("shown", [("Dentist", START, END, "#3584e4")]),
        ("added", ["Dentist"], ["drop"]),
    ]


@pytest.mark.parametrize(
    ("calendar", "event"), [({"visible": False}, {}), ({"readonly": True}, {}), ({}, {"freq": Freq.WEEKLY})]
)
def test_an_event_that_wont_be_just_there_is_shown_once_its_added(calendar, event):
    """In a hidden calendar, or one it can't be added to, or repeating."""
    window = Adding(**calendar)
    Window._add_new(window, Event("Dentist", START, END, calendar="mine", **event))
    assert window.log == [("draft", None), ("added", ["Dentist"], [])]
