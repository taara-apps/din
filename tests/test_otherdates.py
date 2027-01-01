# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Second calendar dates, against known days."""

from datetime import date

import pytest

from din.model.otherdates import NAMES, PACKAGES, available, label, other_date


def needs(kind):
    if kind in PACKAGES:
        pytest.importorskip(PACKAGES[kind])


@pytest.mark.parametrize(
    ("kind", "day", "expected"),
    [
        ("hijri", date(2024, 7, 7), "1 Muh"),  # new year 1446
        ("hijri", date(2025, 3, 1), "1 Ram"),
        ("hijri", date(2025, 3, 2), "2"),
        ("persian", date(1979, 2, 11), "22"),  # 22 Bahman 1357
        ("persian", date(2024, 3, 19), "29"),
        ("persian", date(2024, 3, 20), "1 Farv"),  # Nowruz 1403, a longer year
        ("persian", date(2024, 9, 21), "31"),  # the last day of the sixth month
        ("persian", date(2024, 9, 22), "1 Mehr"),
        ("persian", date(2025, 2, 19), "1 Esf"),
        ("persian", date(2025, 3, 20), "30"),
        ("persian", date(2025, 3, 21), "1 Farv"),
        ("persian", date(2027, 1, 1), "11"),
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


@pytest.mark.parametrize("kind", NAMES)
@pytest.mark.parametrize("day", [date(1, 1, 1), date(1850, 6, 1), date(2150, 6, 1), date(9999, 12, 31)])
def test_far_away_there_is_no_wrong_date(kind, day):
    found = other_date(kind, day)
    assert found is None or 1 <= found.day <= 31


def test_the_persian_year():
    """Nowruz as in Iran's own calendar."""
    nowruz = {1900: 21, 1926: 22, 1959: 22, 1960: 21, 1996: 20, 2023: 21, 2028: 20, 2029: 20, 2030: 21}
    for year, day in nowruz.items():
        assert other_date("persian", date(year, 3, day)) == (1, "Farv", year - 621)
    assert other_date("persian", date(2026, 12, 31)) == (10, "Dey", 1405)
    assert other_date("persian", date(2124, 3, 20)) is None  # not known: no date, rather than a wrong one


def test_unknown_or_missing(monkeypatch):
    assert label("", date(2026, 1, 1)) == label("mayan", date(2026, 1, 1)) == ""
    monkeypatch.setattr("din.model.otherdates.find_spec", lambda _name: None)
    assert available() == ["persian"]  # needs no package
