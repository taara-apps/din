# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""When you're free: the gaps between events, on some days and between two times."""

from __future__ import annotations

from collections.abc import Collection, Iterable
from datetime import date, datetime, time, timedelta

Span = tuple[datetime, datetime]
STEP = timedelta(minutes=30)  # free times begin and end on the half hour


def next_days(after: date, count: int, weekdays: Collection[int] = range(7)) -> list[date]:
    """The next count days after one that are one of the weekdays (Monday is 0)."""
    out, day = [], after
    while len(out) < count:
        day += timedelta(days=1)
        if day.weekday() in weekdays:
            out.append(day)
    return out


def _round_up(at: datetime, midnight: datetime) -> datetime:
    return midnight + -(-(at - midnight) // STEP) * STEP


def free_times(
    busy: Iterable[Span],
    days: list[date],
    opens: time,
    closes: time,
    least: timedelta,
    room: timedelta = timedelta(),
) -> dict[date, list[Span]]:
    """The free times of each day (none: an empty list) from opens to closes, that last
    at least as long as least. room: kept free before and after every event."""
    taken = sorted((start - room, end + room) for start, end in busy)
    out = {}
    for day in days:
        midnight = datetime.combine(day, time())
        free_from, last = datetime.combine(day, opens), datetime.combine(day, closes)
        spans = out[day] = []
        for start, end in [*taken, (last, last)]:
            if end < free_from:
                continue
            until = min(start, last)
            if until < last:  # an event: only as far as the half hour before it
                until = midnight + (until - midnight) // STEP * STEP
            if until > free_from and until - free_from >= least:
                spans.append((free_from, until))
            free_from = max(free_from, _round_up(end, midnight))
            if free_from >= last:
                break
    return out
