# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Working hours: for each day of the week, from when to when, or a day off."""

from __future__ import annotations

from collections.abc import Iterable, Sequence

Hours = tuple[int, int]  # minutes since midnight; the end can be 1440, midnight
USUAL: Hours = (9 * 60, 17 * 60)
DAY = 24 * 60


def read(stored: Iterable[Sequence[int]], start: int = 9, end: int = 17) -> list[Hours | None]:
    """The setting's seven days, Monday first (None: a day off). Nothing stored, or
    something that makes no sense: Monday to Friday from start to end, which is all
    older versions of Din could say."""
    days = [tuple(day) for day in stored]
    if len(days) == 7 and all(0 <= a <= b <= DAY for a, b in days):
        return [day if day[0] < day[1] else None for day in days]
    usual = (start * 60, max(start, end) * 60)
    return [usual if usual[0] < usual[1] else None] * 5 + [None] * 2


def stored(days: Iterable[Hours | None]) -> list[Hours]:
    return [day or (0, 0) for day in days]


def workdays(days: Sequence[Hours | None]) -> set[int]:
    """The weekdays with working hours; Monday to Friday if there are none at all."""
    return {i for i, day in enumerate(days) if day} or set(range(5))


def runs(numbers: Sequence[int]) -> list[tuple[int, int]]:
    """[0, 1, 2, 4] as [(0, 2), (4, 4)]."""
    out: list[tuple[int, int]] = []
    for n in numbers:
        if out and out[-1][1] == n - 1:
            out[-1] = (out[-1][0], n)
        else:
            out.append((n, n))
    return out
