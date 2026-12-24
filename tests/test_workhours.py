# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Working hours of each day: what's stored, and how it's said."""

import pytest

from din.model.workhours import read, runs, stored, workdays
from din.widgets.workhours import describe

NINE_TO_FIVE = (540, 1020)
WEEK = [NINE_TO_FIVE] * 5 + [None] * 2


@pytest.mark.parametrize("bad", [[], [(540, 1020)], [(1, 2)] * 6 + [(5, 4)], [(0, 9999)] * 7])
def test_what_older_versions_stored_or_nonsense(bad):
    assert read(bad) == WEEK
    assert read(bad, 8, 12) == [(480, 720)] * 5 + [None] * 2
    assert read(bad, 17, 9) == [None] * 7


def test_stored_and_read_again():
    days = [NINE_TO_FIVE, None, (0, 1440), None, None, (600, 660), None]
    assert read(stored(days)) == days
    assert workdays(days) == {0, 2, 5}
    assert workdays([None] * 7) == {0, 1, 2, 3, 4}  # or looking for the next workday never ends


def test_runs():
    assert runs([0, 1, 2, 4]) == [(0, 2), (4, 4)] and runs([]) == []


def test_said_in_words():
    assert describe(WEEK).startswith("Monday to Friday, ")
    assert describe([None] * 7) == "Every day off"
    days = [NINE_TO_FIVE, None, NINE_TO_FIVE, NINE_TO_FIVE, None, None, (600, 660)]
    assert describe(days) == "Monday, Wednesday, Thursday, Sunday, at different times"
