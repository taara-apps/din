# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Finding events by what's typed: what Din keeps to be quick is never out of date."""

from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from din.model.eds import Backend, Calendar, Parsed
from din.model.ical import local_tzid
from din.model.models import Event, Occurrence, overlaps


class Kept(Calendar):
    """A calendar without the calendar service."""

    uid, visible, color = "kept", True, "#3584e4"

    def put(self, uid: str, title: str, day: int = 1, key: int | None = None, **more) -> Event:
        start = datetime(2026, 3, 1, 9) + timedelta(days=day - 1)
        ev = Event(title, start, start + timedelta(hours=1), uid=uid, **more)
        self.items[uid][key] = (None, ev)
        self.items_changed()
        return ev

    def drop(self, uid: str) -> None:
        del self.items[uid]
        self.items_changed()


@pytest.fixture
def home() -> Kept:
    return Kept(None)


@pytest.fixture
def work() -> Kept:
    return Kept(None)


@pytest.fixture
def used(home, work):
    backend = SimpleNamespace(writable_calendars=lambda: [home, work])
    return lambda typed, limit=3: [
        (ev.title, ev.start.day) for ev in Backend.used_before(backend, typed, limit)
    ]


@pytest.fixture
def search(home, work):
    def within(_cal, group, start, end):
        every = [Occurrence(ev, ev.start, ev.end) for _comp, ev in group.values()]
        return [o for o in every if overlaps(o.start, o.end, start, end)]

    backend = SimpleNamespace(
        calendars={"home": home, "work": work},
        _check_expansion_zone=lambda: None,
        _group_occurrences=within,
        _nearest=lambda *args: Backend._nearest(backend, *args),
    )
    now = datetime(2026, 3, 10)
    return lambda text: [(o.event.title, o.start.day) for o in Backend.search(backend, text, now)]


def test_used_before_has_the_latest_event_of_each_title(home, work, used):
    home.put("a", "Gym", 2)
    home.put("b", "gym", 5)
    home.put("c", "Gym with Priya", 3)
    work.put("d", "Gym", 4)
    assert used("gy") == [("gym", 5), ("Gym with Priya", 3)]
    assert used("pri g") == [("Gym with Priya", 3)]
    assert used("ym") == [] and used("gy", 1) == [("gym", 5)]


def test_used_before_follows_what_changes(home, work, used):
    home.put("a", "Gym", 2)
    assert used("gym") == [("Gym", 2)]
    home.put("a", "Yoga", 2)
    assert used("gym") == [] and used("yo") == [("Yoga", 2)]
    home.put("a", "Yoga outside", 9, key=1)  # one of its days
    assert used("yo") == [("Yoga outside", 9), ("Yoga", 2)]
    work.put("b", "Yoga", 20)
    assert used("yoga") == [("Yoga", 20), ("Yoga outside", 9)]
    work.visible = False
    assert used("yoga") == [("Yoga outside", 9), ("Yoga", 2)]
    home.drop("a")
    assert used("yo") == []


def test_search_looks_in_titles_locations_and_notes(home, work, search):
    home.put("a", "Lunch", 12, location="Straße 5", notes="Bring the BOOK")
    work.put("b", "Book club", 11)
    work.put("c", "Lunch", 2)
    assert search("book") == [("Book club", 11), ("Lunch", 12)]
    assert search("lunch") == [("Lunch", 12), ("Lunch", 2)]  # what's next first, then what's over
    assert search("STRASSE lun") == [("Lunch", 12)] and search("lunch club") == [] and search(" ") == []


def test_search_follows_what_changes(home, work, search):
    home.put("a", "Lunch", 12)
    assert search("lunch") == [("Lunch", 12)]
    home.put("a", "Lunch", 12, notes="with Priya")
    assert search("priya") == [("Lunch", 12)]
    home.drop("a")
    assert search("lunch") == []
    work.put("b", "Lunch", 13)
    assert search("lunch") == [("Lunch", 13)]
    work.visible = False
    assert search("lunch") == []


def test_all_the_words_must_be_in_the_same_one_of_a_series(home, search):
    home.put("a", "Standup", 11)
    home.put("a", "Review", 12, key=1, location="Room 4")  # one of its days, changed
    assert search("standup room") == []
    assert search("review room") == [("Standup", 11)]  # the series, once, when it's next


@pytest.mark.parametrize(
    ("days", "found"),
    [
        ([2, 12, 40], 12),  # the next one
        ([2, 9, 100], 100),  # also when it's months away
        ([2, 700], 700),  # or nearly two years
        ([2, 9, 800], 9),  # further than that, the last one instead
        ([-300, 2, 5], 5),
        ([-400], None),  # over for more than a year
    ],
)
def test_a_series_is_found_when_it_is_next_or_was_last(home, search, days, found):
    for key, day in enumerate(days):
        home.put("a", "Standup", day, key=key)
    when = datetime(2026, 3, 1) + timedelta(days=(found or 0) - 1)
    assert search("standup") == ([("Standup", when.day)] if found else [])


def test_searching_while_a_file_is_read_again_brings_nothing_back(home, search):
    """Another program renamed the calendar and deleted its events: that's told before the
    new events are in, and an open search looks at once."""
    home.put("a", "Lunch", 12)
    assert search("lunch") == [("Lunch", 12)]
    found, home.client = [], SimpleNamespace(error=None)
    backend = SimpleNamespace(
        calendar=lambda _uid: home,
        _read_details=lambda _cal: True,
        emit=lambda _signal: found.append(search("lunch")),
        _queue_changed=lambda _cal: None,
        _merge=lambda cal, parsed: Backend._merge(backend, cal, parsed),
    )
    Backend._on_file_change(backend, home, Parsed(local_tzid(), []), [], reset=True)
    assert found == [[]] and not home.items
