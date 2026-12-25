# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""The search page: the first results at once and the rest while Din is idle, what it says
when there are none, and the recent searches."""

from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

import din.application  # noqa: F401  (loads the UI files)
from din.model.models import Event, Occurrence
from din.widgets import search as search_module
from din.widgets.search import FIRST_RESULTS, RESULTS_STEP, SearchPage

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
    """The search page, with its search bar and a calendar that finds count events."""

    def __init__(self, count: int):
        self.count = count
        self.config = {"recent-searches": []}
        self.opened: list[Occurrence] = []
        self.shown = False
        self.guess: str | None = None
        backend = SimpleNamespace(
            search=lambda text, _now: found(text, self.count),
            calendar=lambda _uid: None,
            suggest=lambda _text: self.guess,
        )
        self.entry, self.bar = Gtk.SearchEntry(), Gtk.SearchBar(search_mode_enabled=True)
        self.bar.set_child(self.entry)
        self.bar.connect_entry(self.entry)  # closing it empties the entry, as in the window
        self.page = SearchPage(
            backend,
            self.config,
            self.bar,
            self.entry,
            on_shown=lambda shown: setattr(self, "shown", shown),
            on_open=self.opened.append,
        )

    def search(self, text: str) -> None:
        self.entry.set_text(text)
        self.page.update()

    @property
    def rows(self) -> list[str]:
        return [row.occurrence.event.title for row in self.page.results]

    @property
    def recent(self) -> list[str]:
        return [row.get_title() for row in self.page.recent]


def idle(turns: int = 100) -> None:
    for _ in range(turns):
        GLib.MainContext.default().iteration(False)


def test_the_first_results_are_there_at_once_and_all_of_them_soon():
    search = Searching(65)
    search.search("lunch")
    assert search.rows == [f"lunch {n}" for n in range(FIRST_RESULTS)]
    idle()
    assert search.rows == [f"lunch {n}" for n in range(65)]
    assert not search.page._more


@pytest.mark.parametrize("count", [0, 1, FIRST_RESULTS, FIRST_RESULTS + 1, FIRST_RESULTS + RESULTS_STEP])
def test_every_result_is_shown_once(count):
    search = Searching(count)
    search.search("lunch")
    idle()
    assert search.rows == [f"lunch {n}" for n in range(count)] and not search.page._more


def test_another_search_or_closing_it_leaves_no_rows_of_the_last_one():
    search = Searching(65)
    search.search("lunch")
    search.search("dinner")
    idle()
    assert search.rows == [f"dinner {n}" for n in range(65)]
    search.search("lunch")
    search.bar.set_search_mode(False)
    idle()
    assert search.rows == []


def test_a_changed_calendar_keeps_as_many_rows():
    """Or the list would jump under someone who scrolled down."""
    search = Searching(65)
    search.search("lunch")
    idle()
    search.page.refresh()
    assert len(search.rows) == 65
    search.search("dinner")
    assert len(search.rows) == FIRST_RESULTS  # another search begins at the top


def test_picking_a_result_closes_the_search_and_opens_it():
    search = Searching(3)
    search.search("lunch")
    assert search.shown
    search.page.results.emit("row-activated", search.page.results.get_row_at_index(1))
    assert [occ.event.title for occ in search.opened] == ["lunch 1"]
    assert not search.bar.get_search_mode() and not search.shown


@pytest.fixture
def slow_reader(monkeypatch):
    """Every search is on screen long enough to be remembered."""
    monkeypatch.setattr(search_module, "READ_MS", 0)


def test_only_searches_looked_at_or_picked_from_are_remembered(monkeypatch):
    search = Searching(1)
    search.search("mee")
    search.search("")  # typed past: erased at once
    assert search.config["recent-searches"] == [] and not search.shown
    search.search("birthday")
    search.page.results.emit("row-activated", search.page.results.get_row_at_index(0))
    assert search.config["recent-searches"] == ["birthday"]
    search.bar.set_search_mode(True)
    search.search("lunch")
    now = GLib.get_monotonic_time()
    monkeypatch.setattr(GLib, "get_monotonic_time", lambda: now + 2_000_000)
    search.search("")
    assert search.config["recent-searches"] == ["lunch", "birthday"]


def test_a_calendar_that_changes_doesnt_start_the_reading_time_again(monkeypatch):
    clock = [0]
    monkeypatch.setattr(GLib, "get_monotonic_time", lambda: clock[0])
    search = Searching(1)
    search.search("lunch")
    clock[0] = 900_000
    search.page.refresh()
    clock[0] = 1_100_000
    search.search("")
    assert search.config["recent-searches"] == ["lunch"]


@pytest.mark.parametrize(
    ("typed", "remembered"),
    [
        ([("mee", 2000), ("meeting", 100)], "mee"),  # typed on and closed at once
        ([("meeting", 100), ("me", 1500)], "me"),  # never on screen long enough itself
        ([("mee", 2000), ("meeting", 2000)], "meeting"),
        ([("meeting", 2000), ("meet", 100), ("me", 100)], "meeting"),  # being erased
        ([("mee", 100), ("meeting", 100)], None),
    ],
)
def test_the_last_results_that_were_read_are_remembered(monkeypatch, typed, remembered):
    clock = [0]
    monkeypatch.setattr(GLib, "get_monotonic_time", lambda: clock[0])
    search = Searching(1)
    for text, ms in typed:
        before = search.entry.get_text()
        if before.startswith(text):  # letter by letter: set_text() would empty it first
            search.entry.delete_text(len(text), -1)
        else:
            search.entry.insert_text(text[len(before) :], len(before))
        search.page.update()
        clock[0] += ms * 1000
    search.search("")
    assert search.config["recent-searches"] == ([remembered] if remembered else [])


def test_searches_that_found_something_are_remembered_and_can_be_picked_again(slow_reader):
    search = Searching(1)
    search.search("dinner")
    search.bar.set_search_mode(False)
    assert search.config["recent-searches"] == ["dinner"]
    search.bar.set_search_mode(True)
    search.count = 0
    search.search("nothing like it")
    search.search("")
    assert search.config["recent-searches"] == ["dinner"] and search.shown
    assert search.recent == ["dinner", "Clear Recent Searches"]
    search.count = 1
    search.page.recent.get_row_at_index(0).emit("activated")
    search.page.update()
    assert search.entry.get_text() == "dinner" and search.rows == ["dinner 0"]


def test_clearing_the_recent_searches_goes_back_to_the_calendar(slow_reader):
    search = Searching(1)
    search.search("lunch")
    search.search("")
    assert search.recent == ["lunch", "Clear Recent Searches"]
    search.page.recent.get_row_at_index(1).emit("activated")
    assert search.config["recent-searches"] == [] and not search.shown


@pytest.mark.parametrize("guess", [None, "meeting"])
def test_nothing_found_says_so_and_offers_a_word_like_it(guess):
    search = Searching(0)
    search.guess = guess
    search.search("metings")
    assert search.page.stack.get_visible_child_name() == "empty"
    page = search.page.nothing.get_child()
    assert ("Did you mean this?" in page._text.get_label()) == bool(guess)
    assert page._button.get_visible() == bool(guess)
    if guess:
        page._button.emit("clicked")
        assert search.entry.get_text() == "meeting"


def test_a_closed_search_stays_closed_when_a_calendar_changes():
    search = Searching(3)
    search.bar.set_search_mode(False)
    search.entry.set_text("lunch")
    search.page.refresh()
    assert search.rows == [] and not search.shown
