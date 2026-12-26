# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Finding events by what's typed: what Din keeps to be quick is never out of date."""

from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from din.model.eds import Backend, Calendar
from din.model.models import Event


class Kept(Calendar):
    """A calendar without the calendar service."""

    visible = True

    def put(self, uid: str, title: str, day: int = 1, key: int | None = None, **more) -> Event:
        start = datetime(2026, 3, day, 9)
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
