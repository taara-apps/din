# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Dates of a second calendar, shown small beside the usual ones.

Each calendar but the Persian one needs a small package that works it out offline (they come
with the Flatpak). One that isn't installed isn't offered. A date outside the years that are
known has no text, rather than a wrong one."""

from __future__ import annotations

from datetime import date
from functools import lru_cache
from importlib.util import find_spec
from typing import NamedTuple

from ..i18n import N_, _

HIJRI, PERSIAN, HEBREW, CHINESE = "hijri", "persian", "hebrew", "chinese"
PACKAGES = {HIJRI: "hijridate", HEBREW: "pyluach", CHINESE: "lunardate"}
NAMES = {
    HIJRI: N_("Hijri (Umm al-Qura)"),
    PERSIAN: N_("Persian (Solar Hijri)"),
    HEBREW: N_("Hebrew"),
    CHINESE: N_("Chinese"),
}
# Short enough for a day of the month view.
HIJRI_MONTHS = [
    N_("Muh"),
    N_("Saf"),
    N_("Rab I"),
    N_("Rab II"),
    N_("Jum I"),
    N_("Jum II"),
    N_("Raj"),
    N_("Sha"),
    N_("Ram"),
    N_("Shaw"),
    N_("Qad"),
    N_("Hij"),
]
PERSIAN_MONTHS = [
    N_("Farv"),
    N_("Ordi"),
    N_("Khor"),
    N_("Tir"),
    N_("Mord"),
    N_("Shah"),
    N_("Mehr"),
    N_("Aban"),
    N_("Azar"),
    N_("Dey"),
    N_("Bahm"),
    N_("Esf"),
]
PERSIAN_YEARS = range(1800, 2124)  # those the 33-year rule below is right for
CHINESE_YEARS = range(1901, 2100)  # what lunardate has tables for


class OtherDate(NamedTuple):
    day: int
    month: str  # short
    year: int


def available() -> list[str]:
    return [kind for kind in NAMES if kind not in PACKAGES or find_spec(PACKAGES[kind]) is not None]


def _hijri(d: date) -> OtherDate:
    from hijridate import Gregorian

    found = Gregorian(d.year, d.month, d.day).to_hijri()
    return OtherDate(found.day, _(HIJRI_MONTHS[found.month - 1]), found.year)


def _persian(d: date) -> OtherDate | None:
    if d.year not in PERSIAN_YEARS:
        return None

    def new_year(year: int) -> int:  # 8 of every 33 years have a day more
        return 226895 + 365 * (year - 1) + (8 * year + 21) // 33

    year = d.year - 621
    if d.toordinal() < new_year(year):
        year -= 1
    days = d.toordinal() - new_year(year)
    # Six months of 31 days, then 30; the last one has 29, or 30 in a longer year.
    month, day = divmod(days, 31) if days < 186 else divmod(days - 6, 30)
    return OtherDate(day + 1, _(PERSIAN_MONTHS[month]), year)


def _hebrew(d: date) -> OtherDate:
    from pyluach.dates import HebrewDate

    found = HebrewDate.from_pydate(d)
    return OtherDate(found.day, found.month_name(), found.year)


def _chinese(d: date) -> OtherDate | None:
    from lunardate import LunarDate

    if d.year not in CHINESE_YEARS:
        return None
    found = LunarDate.from_solar_date(d.year, d.month, d.day)
    text = _("Month {n} (leap)") if found.is_leap_month else _("Month {n}")
    return OtherDate(found.day, text.format(n=found.month), found.year)


@lru_cache(maxsize=2000)
def other_date(kind: str, d: date) -> OtherDate | None:
    """None if that calendar isn't there, or doesn't know the date."""
    work_out = {HIJRI: _hijri, PERSIAN: _persian, HEBREW: _hebrew, CHINESE: _chinese}.get(kind)
    if work_out is None:
        return None
    try:
        return work_out(d)
    except (ImportError, OverflowError, ValueError):
        return None


def label(kind: str, d: date, month: bool = False) -> str:
    """ "14", and on the first of a month (or with month) "1 Jum II"."""
    found = other_date(kind, d)
    if found is None:
        return ""
    if month or found.day == 1:
        return _("{day} {month}").format(day=found.day, month=found.month)
    return str(found.day)
