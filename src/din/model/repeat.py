# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""How an event repeats, in one plain sentence: "Every Tuesday and Thursday",
"Every 2 months on the second Tuesday, 6 times". Shown under the RepeatEditor's
rows, on the event dialog's Repeat row and in the EventPopover. No GTK here."""

from __future__ import annotations

from datetime import date, timedelta

from ..i18n import N_, _, ngettext
from .dates import date_format
from .models import Event, Freq

_MONDAY = date(2026, 9, 21)  # any Monday, for weekday names in the user's language

ORDINALS = {
    1: N_("first"),
    2: N_("second"),
    3: N_("third"),
    4: N_("fourth"),
    5: N_("fifth"),
    -1: N_("last"),
    -2: N_("second to last"),
}
CUSTOM = N_("Custom rule from another app, kept as is")


def weekday_name(weekday: int) -> str:
    """Monday is 0, as in Python."""
    return (_MONDAY + timedelta(days=weekday)).strftime("%A")


def join_names(names: list[str]) -> str:
    """ "Tuesday", "Tuesday and Thursday", "Monday, Wednesday and Friday"."""
    if len(names) <= 1:
        return "".join(names)
    return _("{list} and {last}").format(list=", ".join(names[:-1]), last=names[-1])


def _every(freq: str, n: int) -> str:
    return {
        Freq.DAILY: ngettext("Every day", "Every {n} days", n),
        Freq.WEEKLY: ngettext("Every week", "Every {n} weeks", n),
        Freq.MONTHLY: ngettext("Every month", "Every {n} months", n),
        Freq.YEARLY: ngettext("Every year", "Every {n} years", n),
    }[freq].format(n=n)


def sentence(ev: Event, first: date | None = None) -> str:
    """The rule of ev (a series' first occurrence is on first, by default its start)."""
    if not ev.is_recurring:
        return _(CUSTOM) if ev.rrule_extra else _("Never")
    first = first or ev.start.date()
    n = ev.interval
    if ev.freq == Freq.WEEKLY:
        days = sorted({d for d, nth in ev.byday if nth == 0}) or [first.weekday()]
        if days == [0, 1, 2, 3, 4] and n == 1:
            text = _("Every weekday")
        elif n == 1:
            text = _("Every {days}").format(days=join_names([weekday_name(d) for d in days]))
        else:
            text = ngettext("Every week on {days}", "Every {n} weeks on {days}", n).format(
                n=n, days=join_names([weekday_name(d) for d in days])
            )
    elif ev.freq == Freq.MONTHLY:
        nth = next(((d, k) for d, k in ev.byday if k != 0), None)
        day = ev.bymonthday or first.day
        if nth and nth[1] in ORDINALS:
            on = _("on the {ordinal} {weekday}").format(
                ordinal=_(ORDINALS[nth[1]]), weekday=weekday_name(nth[0])
            )
        elif nth or day < -1:
            return _(CUSTOM)  # a position the sentence can't say: never a wrong one
        elif day == -1:
            on = _("on the last day")
        else:
            on = _("on day {day}").format(day=day)
        text = _("{every} {on}").format(every=_every(Freq.MONTHLY, n), on=on)
    elif ev.freq == Freq.YEARLY:
        text = _("{every} on {date}").format(
            every=_every(Freq.YEARLY, n), date=first.strftime(date_format(N_("%B %-d")))
        )
    else:
        text = _every(ev.freq, n)
    if ev.count:
        text = ngettext("{rule}, once", "{rule}, {n} times", ev.count).format(rule=text, n=ev.count)
    elif ev.until:
        text = _("{rule}, until {date}").format(
            rule=text, date=ev.until.strftime(date_format(N_("%B %-d, %Y")))
        )
    if ev.rrule_extra:
        text = _("{rule}, with more rules from another app").format(rule=text)
    return text
