# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""The RepeatEditor's sentence, as the spec words it."""

from datetime import date, datetime

from din.model.models import Event, Freq
from din.model.repeat import join_names, sentence

TUESDAY = datetime(2026, 11, 10, 9)  # the second Tuesday of November 2026


def ev(**rule) -> Event:
    return Event("E", TUESDAY, TUESDAY.replace(hour=10), **rule)


def test_never():
    assert sentence(ev()) == "Never"
    assert sentence(ev(rrule_extra="FREQ=SECONDLY")) == "Custom rule from another app, kept as is"


def test_daily_and_weekly():
    assert sentence(ev(freq=Freq.DAILY)) == "Every day"
    assert sentence(ev(freq=Freq.DAILY, interval=3)) == "Every 3 days"
    assert sentence(ev(freq=Freq.WEEKLY)) == "Every Tuesday"  # the start's weekday
    assert sentence(ev(freq=Freq.WEEKLY, byday=[(1, 0), (3, 0)])) == "Every Tuesday and Thursday"
    assert sentence(ev(freq=Freq.WEEKLY, byday=[(d, 0) for d in range(5)])) == "Every weekday"
    assert sentence(ev(freq=Freq.WEEKLY, interval=2, byday=[(0, 0), (2, 0), (4, 0)])) == (
        "Every 2 weeks on Monday, Wednesday and Friday"
    )


def test_monthly_and_yearly():
    assert sentence(ev(freq=Freq.MONTHLY, bymonthday=10)) == "Every month on day 10"
    assert sentence(ev(freq=Freq.MONTHLY, interval=2, byday=[(1, 2)], count=6)) == (
        "Every 2 months on the second Tuesday, 6 times"
    )
    assert sentence(ev(freq=Freq.MONTHLY, byday=[(4, -1)])) == "Every month on the last Friday"
    assert sentence(ev(freq=Freq.YEARLY)) == "Every year on November 10"


def test_endings():
    assert sentence(ev(freq=Freq.DAILY, count=1)) == "Every day, once"
    assert sentence(ev(freq=Freq.DAILY, until=date(2027, 1, 31))) == "Every day, until January 31, 2027"
    assert (
        sentence(ev(freq=Freq.DAILY, rrule_extra="BYHOUR=9")) == "Every day, with more rules from another app"
    )


def test_join_names():
    assert join_names([]) == "" and join_names(["A"]) == "A"
    assert join_names(["A", "B"]) == "A and B" and join_names(["A", "B", "C"]) == "A, B and C"


def test_positions_from_other_apps_are_never_misdescribed():
    assert sentence(ev(freq=Freq.MONTHLY, byday=[(4, -2)])) == "Every month on the second to last Friday"
    assert sentence(ev(freq=Freq.MONTHLY, bymonthday=-1)) == "Every month on the last day"
    assert sentence(ev(freq=Freq.MONTHLY, byday=[(4, -3)])) == "Custom rule from another app, kept as is"
    assert sentence(ev(freq=Freq.MONTHLY, bymonthday=-5)) == "Custom rule from another app, kept as is"
