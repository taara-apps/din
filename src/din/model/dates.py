# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Date formats that follow the user's region.

Din's date formats are translatable strftime patterns written US-style
("%a, %b %-d" → "Tue, Nov 10"). A translation picks the right one for its
language. Untranslated (English), the region decides: day first in the UK,
Australia, India…, as LC_TIME's own date format shows ("Tue 10 Nov").
Names of days and months always come from LC_TIME through strftime. No GTK here.
"""

from __future__ import annotations

import locale
from datetime import date, datetime

from ..i18n import N_, _

# The US English pattern → the same with the day before the month.
DAY_FIRST = {
    "%A, %B %-d": "%A %-d %B",
    "%a, %b %-d": "%a %-d %b",
    "%B %-d": "%-d %B",
    "%b %-d": "%-d %b",
    "%A, %B %-d, %Y": "%A %-d %B %Y",
    "%a, %b %-d, %Y": "%a %-d %b %Y",
    "%B %-d, %Y": "%-d %B %Y",
    "%b %-d, %Y": "%-d %b %Y",
}


def month_first() -> bool:
    """Does the region write dates month first (9/30) rather than day first (30/9)?"""
    try:
        fmt = locale.nl_langinfo(locale.D_FMT)
    except (AttributeError, ValueError):
        return True
    day = min((i for i in (fmt.find("%d"), fmt.find("%e")) if i >= 0), default=-1)
    month = min((i for i in (fmt.find("%m"), fmt.find("%b"), fmt.find("%B")) if i >= 0), default=-1)
    return day < 0 or month < 0 or month < day


def date_format(pattern: str) -> str:
    """The strftime pattern to use for pattern (a US English one, marked with N_)."""
    translated = _(pattern)
    if translated != pattern or month_first():
        return translated
    return DAY_FIRST.get(pattern, pattern)


def fmt_day(d: date) -> str:
    """ "Tuesday, November 10", in the region's order."""
    return d.strftime(date_format(N_("%A, %B %-d")))


def as_date(target: date | datetime) -> date:
    return target.date() if isinstance(target, datetime) else target
