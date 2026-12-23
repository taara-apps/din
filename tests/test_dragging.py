# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Moving, copying and resizing several events at once, and lining them up."""

from datetime import datetime, timedelta

import pytest

from din.layout import DragState, align_starts, same_length, space_evenly
from din.model.models import Event, Occurrence

HOUR = timedelta(hours=1)


def occ(title, day, hour, length=1.0, **kw):
    start = datetime(2026, 12, day) + timedelta(hours=hour)
    end = start + timedelta(hours=length)
    return Occurrence(Event(title, start, end, uid=title, calendar="c", **kw), start, end)


def whole_day(title, day, days=1, **kw):
    return occ(title, day, 0, 24 * days, all_day=True, **kw)


def times(changes):
    return {o.event.title: (start, end) for o, start, end in changes}


def drag(group, mode="move", **kw):
    return DragState(group[0], None, mode, group, active=True, **kw)


def test_the_whole_selection_moves_and_all_day_events_only_by_days():
    a, b, trip = occ("a", 21, 9), occ("b", 22, 13, 2), whole_day("trip", 23, 2)
    moved = times(drag([a, b, trip], days=1, shift=1.5 * HOUR).changes())
    assert moved["a"] == (datetime(2026, 12, 22, 10, 30), datetime(2026, 12, 22, 11, 30))
    assert moved["b"] == (datetime(2026, 12, 23, 14, 30), datetime(2026, 12, 23, 16, 30))
    assert moved["trip"] == (datetime(2026, 12, 24), datetime(2026, 12, 26))


def test_read_only_events_stay_but_can_be_copied():
    mine, theirs = occ("mine", 21, 9), occ("theirs", 21, 11, readonly=True)
    assert set(times(drag([mine, theirs], days=1).changes())) == {"mine"}
    assert set(times(drag([mine, theirs], days=1, copy=True).changes())) == {"mine", "theirs"}
    assert not drag([theirs], days=1).changed


def test_a_drag_back_to_where_it_began_changes_nothing_but_a_copy_does():
    a = occ("a", 21, 9)
    assert not drag([a]).changed
    assert drag([a], copy=True).changed
    assert not DragState(a, None, days=1).changed  # never moved far enough


@pytest.mark.parametrize(
    ("mode", "both", "shift", "start", "end"),
    [
        ("resize-end", False, 1, 9, 11),
        ("resize-end", True, 0.5, 8.5, 10.5),
        ("resize-start", False, -1, 8, 10),
        ("resize-start", True, -1, 8, 11),
        ("resize-end", False, -5, 9, 9.25),  # never shorter than the snap
        ("resize-start", False, 5, 9.75, 10),
    ],
)
def test_resizing(mode, both, shift, start, end):
    day = datetime(2026, 12, 21)
    got = times(drag([occ("a", 21, 9)], mode, both=both, shift=shift * HOUR).changes())["a"]
    assert got == (day + start * HOUR, day + end * HOUR)


def test_resizing_several_and_an_event_shorter_than_the_snap():
    a, short = occ("a", 21, 9), occ("short", 22, 9, 1 / 12)
    longer = times(drag([a, short], "resize-end", shift=HOUR).changes())
    assert longer["a"][1] == datetime(2026, 12, 21, 11)
    assert longer["short"][1] == datetime(2026, 12, 22, 10, 5)
    shorter = times(drag([a, short], "resize-end", shift=-HOUR).changes())
    assert shorter["short"] == (short.start, short.end)  # as short as it was, not longer


def test_all_day_events_resize_by_days():
    trip = whole_day("trip", 21, 2)
    assert times(drag([trip], "resize-end", days=1).changes())["trip"][1] == datetime(2026, 12, 24)
    assert times(drag([trip], "resize-end", days=-9).changes())["trip"][1] == datetime(2026, 12, 22)


def test_crossing_into_the_all_day_row_shows_it_there():
    a = occ("a", 21, 9)
    day = datetime(2026, 12, 23)
    state = drag([a], crossed=(day, day + timedelta(days=1)))
    [preview] = state.previews()
    assert state.changed and preview.is_banner and not a.event.all_day


def test_lining_up():
    a, b, c = occ("a", 21, 10.5, 1.5), occ("b", 22, 14), occ("c", 24, 13)
    trip = whole_day("trip", 22)
    starts = times(align_starts([c, a, trip, b]))
    assert "trip" not in starts
    assert {s.time() for s, _e in starts.values()} == {a.start.time()}
    assert starts["b"] == (datetime(2026, 12, 22, 10, 30), datetime(2026, 12, 22, 11, 30))
    assert {e - s for s, e in times(same_length([b, a, c])).values()} == {HOUR}
    spaced = times(space_evenly([b, c, a], 15))
    assert spaced["a"][0] == a.start and spaced["b"][0] == b.start  # the first and last stay
    assert spaced["c"][0] == datetime(2026, 12, 24, 12, 15)


def test_the_place_in_a_reordered_list():
    from din.widgets.reorder import nearest

    tops = [0, 56, 140, 196]  # rows aren't always the same height
    assert [nearest(tops, y) for y in (-50, 20, 40, 97, 99, 900)] == [0, 0, 1, 1, 2, 3]
