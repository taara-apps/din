# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""What a screen reader says for an event: title, day, time and calendar."""

from datetime import datetime

import gi

gi.require_version("Gtk", "4.0")

from din.model.models import Event, Occurrence
from din.widgets import draw


def occ(start, end, **kw) -> Occurrence:
    return Occurrence(Event("Standup", start, end, **kw), start, end)


def test_timed_event(monkeypatch):
    monkeypatch.setattr(draw, "uses_12h_clock", lambda: False)
    o = occ(datetime(2026, 11, 9, 9), datetime(2026, 11, 9, 9, 30))
    assert draw.spoken_event(o, "Work") == "Standup, Monday 09:00 to 09:30, Work"


def test_all_day_and_multi_day_events():
    one = occ(datetime(2026, 11, 9), datetime(2026, 11, 10), all_day=True)
    assert draw.spoken_event(one, "Work") == "Standup, Monday, all day, Work"
    two = occ(datetime(2026, 11, 9), datetime(2026, 11, 11), all_day=True)
    assert draw.spoken_event(two) == "Standup, Monday to Tuesday, all day"


def test_location_and_repeats_come_last(monkeypatch):
    monkeypatch.setattr(draw, "uses_12h_clock", lambda: False)
    o = occ(datetime(2026, 11, 9, 9), datetime(2026, 11, 9, 10), location="Room 4")
    o.rid = object()  # an occurrence of a repeating event
    assert draw.spoken_event(o, "Work") == "Standup, Monday 09:00 to 10:00, Work, Room 4, repeats"
