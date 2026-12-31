# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""The Agenda builds what you can see, and the rest as you scroll."""

import os
from datetime import date, datetime, time, timedelta
from types import SimpleNamespace

import gi
import pytest

if not os.environ.get("WAYLAND_DISPLAY"):
    pytest.skip("needs a screen: tests/hidden-desktop.sh", allow_module_level=True)

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, GLib, Gtk

from din.model.models import Event, Occurrence
from din.widgets import agenda as module
from din.widgets.agenda import BATCH, DAYS, AgendaView

FIRST = date(2027, 3, 1)


def wait(ready, seconds=8):
    late = []
    timer = GLib.timeout_add(int(seconds * 1000), lambda: late.append(1) or True)
    while not ready() and not late:
        GLib.MainContext.default().iteration(True)
    GLib.source_remove(timer)
    assert ready()


def settle(ms=300):
    done = []
    GLib.timeout_add(ms, lambda: done.append(1) and False)
    wait(lambda: done)


@pytest.fixture
def agenda():
    Adw.init()
    host = SimpleNamespace(
        narrow=False,
        new_event=lambda: None,
        select=lambda *_args: None,
        show_context_menu=lambda *_args: None,
        place_warning=lambda _occ: None,
        spoken_event=lambda occ: occ.event.title,
        backend=SimpleNamespace(calendar=lambda _uid: None, tasks=list),
    )
    view = AgendaView(host)
    view.set_anchor(FIRST)
    window = Gtk.Window(child=view, default_width=800, default_height=600)
    window.present()
    wait(view.get_mapped)
    yield view
    window.destroy()


def events(each_day, days=DAYS):
    found = []
    for n in range(days):
        for i in range(each_day):
            start = datetime.combine(FIRST + timedelta(days=n), time(i % 24))
            event = Event(f"{n}/{i}", start, start + timedelta(minutes=30))
            found.append(Occurrence(event, event.start, event.end))
    return found


def titles(view):
    """What's in the list, from top to bottom."""
    shown, section = [], view._box.get_first_child()
    while section:
        row = section.get_last_child().get_first_child()
        while row:
            shown.append(row.occurrence.event.title)
            row = row.get_next_sibling()
        section = section.get_next_sibling()
    return shown


def test_a_usual_calendar_is_all_there(agenda):
    occs = events(3)
    agenda.set_occurrences(occs)
    wait(lambda: len(agenda._rows) == 90)
    settle()
    assert titles(agenda) == [o.event.title for o in occs]


@pytest.mark.parametrize("quick", [True, False])
def test_the_rest_comes_as_you_scroll(agenda, monkeypatch, quick):
    if not quick:  # a slow computer: one row before each frame
        monkeypatch.setattr(module, "BUILD_SECONDS", 0)
    occs = events(40)
    everything = [o.event.title for o in occs]
    agenda.set_occurrences(occs)
    wait(lambda: len(titles(agenda)) >= BATCH)
    settle()
    shown = titles(agenda)
    assert shown == everything[: len(shown)] and len(shown) < 300
    at = agenda.get_vadjustment()

    def scrolled_down():
        at.set_value(at.get_upper())
        return len(titles(agenda)) == len(everything)

    wait(scrolled_down, 20)
    assert titles(agenda) == everything == [r.occurrence.event.title for r in agenda._rows]


def test_a_change_keeps_what_was_scrolled_to(agenda):
    occs = events(40)
    agenda.set_occurrences(occs)
    at = agenda.get_vadjustment()

    def far_down():
        at.set_value(at.get_upper())
        return len(titles(agenda)) >= 500

    wait(far_down)
    settle()
    reached, first, place = len(titles(agenda)), agenda._rows[0], at.get_value()
    old = occs[45]
    occs[45] = Occurrence(Event("changed", old.start, old.end), old.start, old.end)
    agenda.set_occurrences(occs)
    wait(lambda: "changed" in titles(agenda) and len(titles(agenda)) >= reached)
    settle()
    assert titles(agenda)[45] == "changed" and agenda._rows[0] is first
    assert abs(at.get_value() - place) < 5
    at.set_value(0)  # back at the top: still as long
    settle()
    for _ in range(2):
        agenda.set_occurrences(occs)
        settle()
    assert len(titles(agenda)) >= reached and len(agenda._rows) >= reached
    agenda.set_anchor(FIRST + timedelta(days=5))  # another period: from the top again
    agenda.set_occurrences(occs)
    settle(600)
    assert titles(agenda)[0] == "5/0" and len(titles(agenda)) <= max(300, reached)


def test_an_earlier_day_leaves_none_out(agenda):
    """The days that were there stay below only once the ones before them are built."""
    occs = events(30)
    everything = [o.event.title for o in occs]
    agenda.set_anchor(FIRST + timedelta(days=10))
    agenda.set_occurrences(occs[300:390])
    settle()
    agenda.set_anchor(FIRST)
    agenda.set_occurrences(occs)
    settle()
    shown = titles(agenda)
    assert shown == everything[: len(shown)] and len(shown) < 300
    at = agenda.get_vadjustment()

    def scrolled_down():
        at.set_value(at.get_upper())
        return len(titles(agenda)) == len(everything)

    wait(scrolled_down, 20)
    assert titles(agenda) == everything == [r.occurrence.event.title for r in agenda._rows]


def test_an_older_list_stops_being_built(agenda, monkeypatch):
    monkeypatch.setattr(module, "BUILD_SECONDS", 0)
    agenda.set_occurrences(events(40))
    fewer = events(2, days=3)
    agenda.set_occurrences(fewer)
    settle(500)
    assert titles(agenda) == [o.event.title for o in fewer] and len(agenda._rows) == 6
