# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Second calendar dates, against known days."""

from datetime import date

import pytest

from din.model.otherdates import PACKAGES, available, label, other_date


def needs(kind):
    pytest.importorskip(PACKAGES[kind])


@pytest.mark.parametrize(
    ("kind", "day", "expected"),
    [
        ("hijri", date(2024, 7, 7), "1 Muh"),  # new year 1446
        ("hijri", date(2025, 3, 1), "1 Ram"),
        ("hijri", date(2025, 3, 2), "2"),
        ("hebrew", date(2024, 10, 3), "1 Tishrei"),  # Rosh Hashanah 5785
        ("hebrew", date(2024, 12, 26), "25"),  # first day of Hanukkah
        ("hebrew", date(2024, 3, 11), "1 Adar 2"),
        ("chinese", date(2025, 1, 29), "1 Month 1"),  # new year
        ("chinese", date(2025, 7, 25), "1 Month 6 (leap)"),
        ("chinese", date(2025, 10, 6), "15"),  # Mid-Autumn
    ],
)
def test_known_days(kind, day, expected):
    needs(kind)
    assert label(kind, day) == expected


@pytest.mark.parametrize("kind", PACKAGES)
@pytest.mark.parametrize("day", [date(1, 1, 1), date(1850, 6, 1), date(2150, 6, 1), date(9999, 12, 31)])
def test_far_away_there_is_no_wrong_date(kind, day):
    found = other_date(kind, day)
    assert found is None or 1 <= found.day <= 30


def test_unknown_or_missing(monkeypatch):
    assert label("", date(2026, 1, 1)) == label("mayan", date(2026, 1, 1)) == ""
    monkeypatch.setattr("din.model.otherdates.find_spec", lambda _name: None)
    assert available() == []
