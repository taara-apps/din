# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""The list of search results: the first ones at once, the rest while Din is idle."""

from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

import din.application  # noqa: F401  (loads the UI files)
from din.model.models import Event, Occurrence
from din.window import FIRST_RESULTS, RESULTS_STEP, Window

from gi.repository import Adw, GLib, Gtk  # isort: skip

if not Gtk.init_check():
    pytest.skip("needs a display", allow_module_level=True)
Adw.init()


def found(title: str, count: int) -> list[Occurrence]:
    start = datetime(2026, 5, 4, 9)
    hour = timedelta(hours=1)
    events = [Event(f"{title} {n}", start + n * hour, start + (n + 1) * hour) for n in range(count)]
    return [Occurrence(ev, ev.start, ev.end) for ev in events]


class Searching:
    """As much of the window as its search uses."""

    _update_search = Window._update_search
    _add_results = Window._add_results
    _result_row = Window._result_row
    _remember_search = Window._remember_search

    def __init__(self, count: int):
        self.count = count
        self.config = {"recent-searches": []}
        self.backend = SimpleNamespace(
            search=lambda text, _now: found(text, self.count),
            calendar=lambda _uid: None,
            suggest=lambda _t: None,
        )
        self.search_entry, self.search_bar = Gtk.SearchEntry(), Gtk.SearchBar(search_mode_enabled=True)
        self.search_results = Gtk.ListBox()
        nothing = SimpleNamespace(set_visible_child_name=lambda _name: None)
        self.content_stack = self.search_stack = nothing
        self._no_results = SimpleNamespace(set_text=lambda _t: None, set_button=lambda *_args: None)
        self._searched, self._results_text, self._more_results = "", "", 0

    def search(self, text: str) -> None:
        self.search_entry.set_text(text)
        self._update_search()

    @property
    def rows(self) -> list[str]:
        return [row.occurrence.event.title for row in self.search_results]


def idle(turns: int = 100) -> None:
    for _ in range(turns):
        GLib.MainContext.default().iteration(False)


def test_the_first_results_are_there_at_once_and_all_of_them_soon():
    window = Searching(65)
    window.search("lunch")
    assert window.rows == [f"lunch {n}" for n in range(FIRST_RESULTS)]
    idle()
    assert window.rows == [f"lunch {n}" for n in range(65)]
    assert not window._more_results


@pytest.mark.parametrize("count", [0, 1, FIRST_RESULTS, FIRST_RESULTS + 1, FIRST_RESULTS + RESULTS_STEP])
def test_every_result_is_shown_once(count):
    window = Searching(count)
    window.search("lunch")
    idle()
    assert window.rows == [f"lunch {n}" for n in range(count)] and not window._more_results


def test_another_search_or_closing_it_leaves_no_rows_of_the_last_one():
    window = Searching(65)
    window.search("lunch")
    window.search("dinner")
    idle()
    assert window.rows == [f"dinner {n}" for n in range(65)]
    window.search("lunch")
    window.search_bar.set_search_mode(False)
    window._update_search()
    idle()
    assert window.rows == []


def test_a_changed_calendar_keeps_as_many_rows():
    """Or the list would jump under someone who scrolled down."""
    window = Searching(65)
    window.search("lunch")
    idle()
    window._update_search()
    assert len(window.rows) == 65
    window.search("dinner")
    assert len(window.rows) == FIRST_RESULTS  # another search begins at the top
