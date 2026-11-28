# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""The first day of the week and date formats follow the region (LC_TIME)."""

import locale

import pytest

from din.widgets import draw


def with_time_locale(name: str):
    try:
        locale.setlocale(locale.LC_TIME, name)
    except locale.Error:
        pytest.skip(f"{name} isn't installed here")


@pytest.fixture(autouse=True)
def restore_locale():
    before = locale.setlocale(locale.LC_TIME)
    draw.locale_first_weekday.cache_clear()
    yield
    locale.setlocale(locale.LC_TIME, before)
    draw.locale_first_weekday.cache_clear()


@pytest.mark.parametrize(
    "name, weekday", [("en_US.UTF-8", 6), ("en_GB.UTF-8", 0), ("de_DE.UTF-8", 0), ("ar_EG.UTF-8", 5)]
)
def test_first_weekday_follows_the_region(name, weekday):
    with_time_locale(name)
    assert draw.locale_first_weekday() == weekday  # Sunday 6, Monday 0, Saturday 5


DAY = __import__("datetime").date(2026, 11, 10)


@pytest.mark.parametrize(
    "name, short, long_",
    [
        ("en_US.UTF-8", "Tue, Nov 10", "Tuesday, November 10, 2026"),
        ("en_GB.UTF-8", "Tue 10 Nov", "Tuesday 10 November 2026"),
        ("de_DE.UTF-8", "Di 10 Nov", "Dienstag 10 November 2026"),
    ],
)
def test_untranslated_dates_follow_the_region(name, short, long_, monkeypatch):
    from din.model import dates

    with_time_locale(name)
    monkeypatch.setattr(dates, "_", lambda text: text)  # no translation: English patterns
    assert DAY.strftime(dates.date_format("%a, %b %-d")) == short
    assert DAY.strftime(dates.date_format("%A, %B %-d, %Y")) == long_


def test_a_translation_keeps_its_own_pattern(monkeypatch):
    from din.model import dates

    with_time_locale("en_GB.UTF-8")
    monkeypatch.setattr(dates, "_", lambda text: "%-d %b" if text == "%b %-d" else text)
    assert dates.date_format("%b %-d") == "%-d %b"
