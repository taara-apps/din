# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Quick add: turn "Lunch with Sam tomorrow 1pm at Café Luna" into an event.

English phrasing only. Understands dates (today, friday, next friday, sep 30,
30 september, 9/30, the 1st, in 3 days), several days (oct 3-7, this weekend),
times (1pm, 13:00, half past seven, at 8 in the evening, 1-2pm, in 20 minutes),
lengths (for 2 hours), "all day", repeats (every monday and thursday, every
other week, weekdays) with an end (until june, for 10 days, 6 times) and places
(@ Room 4, or "at" followed by a capitalized name). tests/data/quickadd.json has
examples.

The website's demo, docs/quickadd.js, follows the same rules in JavaScript; a test checks
that the two agree.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta

from .models import Freq

WEEKDAYS = {
    "monday": 0,
    "mon": 0,
    "tuesday": 1,
    "tue": 1,
    "tues": 1,
    "wednesday": 2,
    "wed": 2,
    "thursday": 3,
    "thu": 3,
    "thur": 3,
    "thurs": 3,
    "friday": 4,
    "fri": 4,
    "saturday": 5,
    "sat": 5,
    "sunday": 6,
    "sun": 6,
}
MONTHS = {
    name: i + 1
    for i, names in enumerate(
        [
            ("january", "jan"),
            ("february", "feb"),
            ("march", "mar"),
            ("april", "apr"),
            ("may",),
            ("june", "jun"),
            ("july", "jul"),
            ("august", "aug"),
            ("september", "sep", "sept"),
            ("october", "oct"),
            ("november", "nov"),
            ("december", "dec"),
        ]
    )
    for name in names
}
PARTS_OF_DAY = {
    "morning": time(9),
    "afternoon": time(14),
    "evening": time(18),
    "tonight": time(19),
    "night": time(20),
    "noon": time(12),
    "lunchtime": time(12),
    "midnight": time(0),
}
NUMBERS = {
    "a": 1,
    "an": 1,
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "eleven": 11,
    "twelve": 12,
}
MAX_TEXT = 500  # characters read; an event's title is never this long
MAX_LENGTH = timedelta(days=366)
MAX_YEARS = 1000  # dates further away are typos

SEPARATORS = " \t\r\n,.-–"
SEPARATORS_AFTER = {"time": " \t\r\n,-–"}  # the last dot of "p.m." is part of it

WD = "|".join(sorted(WEEKDAYS, key=len, reverse=True))
WD_PLURAL = "(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday)s"
MO = "|".join(sorted(MONTHS, key=len, reverse=True))
NUM = r"\d{1,3}|" + "|".join(sorted(NUMBERS, key=len, reverse=True))
HOUR = r"\d{1,2}|" + "|".join(sorted((n for n in NUMBERS if len(n) > 2), key=len, reverse=True))
ORD = "(?:st|nd|rd|th)?"
AM_PM = r"(?:[ap]\.\s?m\b\.?|(?:am|pm|a|p)\b)"  # also "p.m."
T = rf"(?:\d{{1,2}}(?:[:.]\d{{2}})?\s*{AM_PM}|\d{{1,2}}:\d{{2}}|noon|midnight)"
T_LOOSE = rf"(?:\d{{1,2}}(?:[:.]\d{{2}})?\s*{AM_PM}?|noon|midnight)"
TO = r"\s*(?:-|–|to\b|through\b|thru\b|until\b|till\b)\s*"
NEXT_IN_LIST = r"(?:\s*[,&/]\s*(?:and\s+)?|\s+and\s+|\s+)"
NOT_A_TIME = r"(?!\s*(?:am\b|pm\b|a\b|p\b|[:/]|\.\d))"
# "sat" and "sun" are words too ("sun cream"): days only where a day would be.
DAY_WORD = (
    rf"(?:(?!(?:sat|sun)\b)(?:{WD})\b|(?:sat|sun)\b(?=\s*(?:$|[,.\d@&/–-]|"
    r"(?:at|and|to|from|for|until|noon|morning|afternoon|evening|night|next)\b)))"
)
AFTER_DAY = r"(?=\s*(?:$|[,.@\d]|(?:at|from|for|until|noon|morning|afternoon|evening)\b))"


@dataclass
class QuickEvent:
    title: str
    start: datetime
    end: datetime
    all_day: bool = False
    location: str = ""
    freq: str = Freq.NONE
    interval: int = 1
    byday: list[tuple[int, int]] = field(default_factory=list)
    until: date | None = None  # the last day it may repeat on
    count: int | None = None
    date_given: bool = False
    time_given: bool = False
    # What each phrase of the text was understood as: (start, end, kind), in order, for
    # showing it while typing. Kinds: title, date, time, repeat, place.
    parts: list[tuple[int, int, str]] = field(default_factory=list)


class _Text:
    """The input with recognized phrases blanked out as they're consumed."""

    def __init__(self, text: str):
        self.original = text
        # Lowercase char by char, keeping positions: "İ".lower() is two characters.
        self.lower = "".join(c.lower() if len(c.lower()) == 1 else c for c in text)
        self.free = [True] * len(text)
        self.kind = ""  # what phrases are being looked for; "" for words that only introduce
        self.parts: list[tuple[int, int, str]] = []

    def find(self, pattern: str):
        for m in re.finditer(pattern, self.lower):
            if all(self.free[m.start() : m.end()]):
                return m
        return None

    def take(self, m, group: int = 0) -> None:
        self.take_range(m.start(group), m.end(group))

    def take_range(self, start: int, end: int) -> None:
        for i in range(start, end):
            self.free[i] = False
        if self.kind:
            self._add_part(start, end, self.kind)

    def _add_part(self, start: int, end: int, kind: str) -> None:
        """Without the spaces and commas around it."""
        while start < end and self.original[start] in SEPARATORS:
            start += 1
        while start < end and self.original[end - 1] in SEPARATORS_AFTER.get(kind, SEPARATORS):
            end -= 1
        if start < end:
            self.parts.append((start, end, kind))

    def take_title(self) -> str:
        """What's left, without a word that led to something taken ("… on" friday)."""
        rest = self.rest().rstrip(SEPARATORS)
        rest = re.sub(r"\b(on|at|from|for|the)$", "", rest, flags=re.IGNORECASE).rstrip(SEPARATORS)
        start = None
        for i in range(len(rest) + 1):
            free = i < len(rest) and self.free[i]
            if free and start is None:
                start = i
            elif not free and start is not None:
                self._add_part(start, i, "title")
                start = None
        self.parts.sort()
        return re.sub(r"\s+", " ", rest).strip(SEPARATORS)

    def rest(self) -> str:
        return "".join(c if f else " " for c, f in zip(self.original, self.free, strict=False))


def _number(s: str) -> int:
    return NUMBERS.get(s) or int(s)


def _parse_time(s: str, meridiem_hint: str | None = None) -> tuple[time, str | None] | None:
    s = s.strip().lower()
    if s in PARTS_OF_DAY:
        return PARTS_OF_DAY[s], None
    m = re.fullmatch(r"(\d{1,2})(?:[:.](\d{2}))?\s*([ap]\.\s?m\.?|am|pm|a|p)?", s)
    if not m:
        return None
    hour, minute = int(m.group(1)), int(m.group(2) or 0)
    meridiem = (m.group(3) or meridiem_hint or "")[:1]
    if hour > 23 or minute > 59:
        return None
    if meridiem == "p" and hour < 12:
        hour += 12
    elif meridiem == "a" and hour == 12:
        hour = 0
    return time(hour, minute), meridiem or None


def _next_weekday(today: date, weekday: int) -> date:
    return today + timedelta(days=(weekday - today.weekday()) % 7)


def _weekday_next_week(today: date, weekday: int) -> date:
    return today + timedelta(days=7 - today.weekday() + weekday)


def _with_year(month: int, day: int, year: int | None, today: date) -> date | None:
    """Without a year, the next such day: "jan 5" in December means next January."""
    for y in [year] if year else range(today.year, today.year + 9):  # feb 29 can be 8 years away
        try:
            d = date(y, month, day)
        except ValueError:
            continue
        if year or d >= today:
            return d
    return None


def _add_months(d: date, n: int) -> date:
    """The same day n months later, or that month's last day if it's shorter."""
    index = d.year * 12 + d.month - 1 + n
    for day in range(d.day, d.day - 4, -1):
        try:
            return date(index // 12, index % 12 + 1, day)
        except ValueError:
            continue
    return d


def _later(d: date, n: int, unit: str) -> date:
    if unit.startswith("month"):
        return _add_months(d, n)
    if unit.startswith("year"):
        return _add_months(d, 12 * n)
    return d + timedelta(days=n * (7 if unit.startswith("week") else 1))


def _numeric(m, today: date, month_first: bool) -> date | None:
    a, b = int(m.group(1)), int(m.group(2))
    month, dom = (a, b) if month_first else (b, a)
    year = int(m.group(3)) if m.group(3) else None
    if year is not None and year < 100:
        year += 2000
    return _with_year(month, dom, year, today)


def _next_dom(day: int, today: date) -> date | None:
    for n in range(12):
        first = _add_months(today.replace(day=1), n)
        d = _with_year(first.month, day, first.year, today)
        if d and d >= today:
            return d
    return None


# Dates: a pattern, and the day it means given (match, today, month_first).
DATES = [
    (r"(?:the\s+)?day after tomorrow\b", lambda m, d, _f: d + timedelta(days=2)),
    (r"today\b", lambda m, d, _f: d),
    (r"(?:tomorrow|tomorow|tommorow|tommorrow|tmrw|tmr)\b", lambda m, d, _f: d + timedelta(days=1)),
    (rf"({WD})\s+(?:of\s+)?next week\b", lambda m, d, _f: _weekday_next_week(d, WEEKDAYS[m.group(1)])),
    (rf"next week\s+(?:on\s+)?({WD})\b", lambda m, d, _f: _weekday_next_week(d, WEEKDAYS[m.group(1)])),
    (rf"next\s+({WD})\b", lambda m, d, _f: _weekday_next_week(d, WEEKDAYS[m.group(1)])),
    (rf"this\s+({WD})\b", lambda m, d, _f: _next_weekday(d, WEEKDAYS[m.group(1)])),
    (rf"({DAY_WORD})", lambda m, d, _f: _next_weekday(d, WEEKDAYS[m.group(1)])),
    (
        r"(\d{4})-(\d{1,2})-(\d{1,2})\b",
        lambda m, d, _f: _with_year(int(m.group(2)), int(m.group(3)), int(m.group(1)), d),
    ),
    (
        rf"({MO})\.?\s+(\d{{1,2}}){ORD}(?:,?\s+(\d{{4}}))?\b",
        lambda m, d, _f: _with_year(MONTHS[m.group(1)], int(m.group(2)), int(m.group(3) or 0) or None, d),
    ),
    (
        rf"(?:the\s+)?(\d{{1,2}}){ORD}\s+(?:of\s+)?({MO})\b(?:,?\s+(\d{{4}})\b)?",
        lambda m, d, _f: _with_year(MONTHS[m.group(2)], int(m.group(1)), int(m.group(3) or 0) or None, d),
    ),
    (r"(\d{1,2})[/.](\d{1,2})(?:[/.](\d{4}|\d{2}))?\b", _numeric),
    (
        rf"in\s+({NUM})\s+((?:day|week|month|year)s?)\b",
        lambda m, d, _f: _later(d, _number(m.group(1)), m.group(2)),
    ),
    (
        rf"({NUM})\s+((?:day|week|month|year)s?)\s+from\s+(?:now|today)\b",
        lambda m, d, _f: _later(d, _number(m.group(1)), m.group(2)),
    ),
    (r"next week\b", lambda m, d, _f: _weekday_next_week(d, 0)),
    (r"next month\b", lambda m, d, _f: _add_months(d.replace(day=1), 1)),
    (rf"the\s+(\d{{1,2}})(?:st|nd|rd|th)\b{AFTER_DAY}", lambda m, d, _f: _next_dom(int(m.group(1)), d)),
]


def _take_date(t: _Text, prefix: str, today: date, month_first: bool) -> date | None:
    for pattern, day_of in DATES:
        if m := t.find(prefix + pattern):
            try:
                day = day_of(m, today, month_first)
            except (OverflowError, ValueError):  # past the last year there is
                day = None
            if day and abs(day.year - today.year) <= MAX_YEARS:
                t.take(m)
                return day
    return None


def _take_repeat(t: _Text, ev: QuickEvent) -> None:
    if m := t.find(rf"\bevery\s+({WD}){TO}({WD})\b"):
        first, last = WEEKDAYS[m.group(1)], WEEKDAYS[m.group(2)]
        ev.freq = Freq.WEEKLY
        ev.byday = sorted(((first + i) % 7, 0) for i in range((last - first) % 7 + 1))
    elif (m := t.find(rf"\bevery\s+(other\s+|second\s+)?((?:{WD})s?\b(?:{NEXT_IN_LIST}(?:{WD})s?\b)*)")) or (
        m := t.find(rf"\b(?:on\s+)?()({WD_PLURAL}\b(?:{NEXT_IN_LIST}{WD_PLURAL}\b)*)")
    ):
        ev.freq = Freq.WEEKLY
        ev.byday = sorted({(WEEKDAYS[d], 0) for d in re.findall(WD, m.group(2))})
        ev.interval = 2 if m.group(1) else 1
    elif m := t.find(
        rf"\bevery\s+(?:(other|second|{NUM})\s+)?(day|weekday|weekend|week|fortnight|month|year)s?\b"
        r"|\b(daily|weekly|biweekly|fortnightly|monthly|yearly|annually|weekdays|weekends)\b"
    ):
        unit, every = m.group(2) or m.group(3), m.group(1)
        if unit in ("day", "daily"):
            ev.freq = Freq.DAILY
        elif unit in ("month", "monthly"):
            ev.freq = Freq.MONTHLY
        elif unit in ("year", "yearly", "annually"):
            ev.freq = Freq.YEARLY
        else:
            ev.freq = Freq.WEEKLY
        if unit.startswith("weekday"):
            ev.byday = [(d, 0) for d in range(5)]
        elif unit.startswith("weekend"):
            ev.byday = [(5, 0), (6, 0)]
        if every:
            ev.interval = 2 if every in ("other", "second") else max(1, _number(every))
        if unit in ("fortnight", "fortnightly", "biweekly"):
            ev.interval *= 2
    if m:
        t.take(m)


def _take_repeat_end(t: _Text, ev: QuickEvent, today: date, month_first: bool) -> tuple[int, str] | None:
    """Sets until or count; returns a length ("for 10 days") to count from the start."""
    if m := t.find(rf"\b(?:for\s+)?({NUM})\s+times\b"):
        ev.count = max(1, _number(m.group(1)))
        t.take(m)
    elif m := t.find(rf"\bfor\s+({NUM})\s+((?:day|week|month|year)s?)\b"):
        t.take(m)
        return _number(m.group(1)), m.group(2)
    elif m := t.find(rf"\b(until|till|through|thru)\s+(?:the\s+)?(end of\s+)?({MO})\b(?!\.?\s+\d)"):
        first = _with_year(MONTHS[m.group(3)], 1, None, today)
        if m.group(1) in ("through", "thru") or m.group(2):
            first = _add_months(first, 1)  # the whole month too
        ev.until = first - timedelta(days=1)
        t.take(m)
    else:
        ev.until = _take_date(t, r"\b(?:until|till|through|thru|ending)\s+(?:on\s+)?", today, month_first)
    return None


def _take_days(t: _Text, today: date) -> tuple[date, date] | None:
    """Several days: the first and the last."""
    first = last = None
    if m := t.find(
        rf"\b(?:from\s+)?({MO})\.?\s+(\d{{1,2}}){ORD}{TO}(?:({MO})\.?\s+)?(\d{{1,2}}){ORD}\b{NOT_A_TIME}"
    ):
        month = MONTHS[m.group(1)]
        first = _with_year(month, int(m.group(2)), None, today)
        last = first and _with_year(MONTHS.get(m.group(3), month), int(m.group(4)), None, first)
    elif m := t.find(
        rf"\b(?:from\s+)?(?:the\s+)?(\d{{1,2}}){ORD}(?:\s+({MO}))?{TO}(\d{{1,2}}){ORD}\s+(?:of\s+)?({MO})\b"
    ):
        month = MONTHS[m.group(4)]
        first = _with_year(MONTHS.get(m.group(2), month), int(m.group(1)), None, today)
        last = first and _with_year(month, int(m.group(3)), None, first)
    elif m := t.find(rf"\b(?:from\s+)?({WD}){TO}({WD})\b"):
        first = _next_weekday(today, WEEKDAYS[m.group(1)])
        last = _next_weekday(first, WEEKDAYS[m.group(2)])
    elif m := t.find(r"\b(?:on\s+)?(this|next|the)\s+weekend\b"):
        last = _next_weekday(today, 6)
        if m.group(1) == "next":
            last += timedelta(days=7)
        first = max(today, last - timedelta(days=1))
    if first and last and last - first <= MAX_LENGTH:
        t.take(m)
        return first, last
    return None


def _take_length(t: _Text) -> timedelta | None:
    minutes = 0.0
    if m := t.find(r"\bfor\s+(half an hour|an hour and a half)\b"):
        minutes = 30 if m.group(1) == "half an hour" else 90
    elif m := t.find(r"\b(?:for\s+)?(\d{1,2})\s*h(?:ours?|rs?)?\s*(\d{1,2})\s*(?:m|mins?|minutes?)?\b"):
        minutes = int(m.group(1)) * 60 + int(m.group(2))
    elif (m := t.find(rf"\bfor\s+(\d{{1,4}}\.\d+|\d{{1,4}}|{NUM})\s*(h|hrs?|hours?|m|mins?|minutes?)\b")) or (
        m := t.find(r"\b(\d{1,3})[\s-]*(hrs?|hours?|mins?|minutes?)\b")
    ):
        amount = NUMBERS.get(m.group(1)) or float(m.group(1))
        minutes = amount * (60 if m.group(2).startswith("h") else 1)
    elif m := t.find(rf"\bfor\s+({NUM})\s+((?:day|week)s?)\b"):
        minutes = _number(m.group(1)) * 1440 * (7 if m.group(2).startswith("week") else 1)
    if not m or not 0 < minutes <= MAX_LENGTH.total_seconds() / 60:
        return None
    t.take(m)
    return timedelta(minutes=minutes)


def _take_hour(t: _Text) -> tuple[int, int] | None:
    """An hour that doesn't say morning or evening: (hour, minute)."""
    if m := t.find(rf"\b(?:at\s+)?(half past|quarter past|quarter after|quarter to)\s+({HOUR})\b"):
        hour, minute = _number(m.group(2)), {"half past": 30, "quarter to": 45}.get(m.group(1), 15)
        if m.group(1) == "quarter to":
            hour = hour - 1 or 12
    elif (m := t.find(rf"\b(?:(?:at|around|about)\s+)*({HOUR})\s*o['’]?clock\b")) or (
        m := t.find(rf"\bat\s+(?:around\s+|about\s+)?({HOUR})\b(?!\s*[/.:]\s*\d)")
    ):
        hour, minute = _number(m.group(1)), 0
    elif m := t.find(
        rf"\b(?:around|about)\s+({HOUR})\b(?=\s*(?:$|[,@]|(?:at|on|with|in|for|today|tomorrow|{WD})\b))"
    ):
        hour, minute = _number(m.group(1)), 0
    if not m or not 1 <= hour <= 12:
        return None
    t.take(m)
    return hour, minute


def _take_time(t: _Text, today: date) -> tuple[time | None, time | None, date | None]:
    """The start and end times, and the day if the time says it ("tonight")."""
    if m := t.find(rf"\b(?:from\s+)?({T_LOOSE})\s*(?:-|–|to|until|till)\s*({T})"):
        first, second = _parse_time(m.group(1)), _parse_time(m.group(2))
        if first and second:
            start, end = first[0], second[0]
            if first[1] is None and second[1]:
                # "1-2pm" is 1 PM, but "9-5pm" is 9 AM: borrow the meridiem if it fits.
                hinted = _parse_time(m.group(1), second[1])[0]
                if hinted <= end:
                    start = hinted
            t.take(m)
            return start, end, None

    # A part of the day, said as one ("friday night", "in the evening").
    part = t.find(rf"\b(?:{WD}|today|tomorrow|tmrw|tmr)\s+(morning|afternoon|evening|night)\b") or t.find(
        r"\b((?:in the\s+|this\s+)(?:morning|afternoon|evening)|at night|tonight|at lunchtime)\b"
    )
    named = part.group(1).split()[-1] if part else None

    start, guess = None, False
    if (m := t.find(rf"\b(?:at\s+)?(?:around\s+|about\s+)?({T})")) and (parsed := _parse_time(m.group(1))):
        start = parsed[0]
        guess = parsed[1] is None and 1 <= start.hour <= 12 and m.group(1) not in PARTS_OF_DAY
        t.take(m)
        if guess and named in ("afternoon", "evening", "tonight", "night") and start.hour < 12:
            start = start.replace(hour=start.hour + 12)
    elif m := t.find(r"\bat\s+([01]\d|2[0-3])([0-5]\d)\b"):
        start, guess = time(int(m.group(1)), int(m.group(2))), True  # "at 1730"
        t.take(m)
    elif loose := _take_hour(t):
        hour, minute = loose
        guess = True
        pm = hour < 8  # "at 3" means 3 PM
        if named:
            pm = named not in ("morning", "lunchtime") and not (named == "night" and hour < 6)
        elif re.search(r"\b(?:morning|breakfast)\b", t.lower):
            pm = False
        elif re.search(r"\b(?:evening|dinner|supper|drinks|party|movie|concert)\b", t.lower):
            pm = True
        if hour == 12:
            pm = named != "night"  # noon, unless at night
        start = time(hour % 12 + (12 if pm else 0), minute)
    if part and (start is None or guess):
        t.take(part, 1)
        start = start or PARTS_OF_DAY[named]
    if start is None and (m := t.find(r"\b(morning|afternoon|evening)\b")):
        start = PARTS_OF_DAY[m.group(1)]
        t.take(m)
    return start, None, today if named == "tonight" else None


def _take_place(t: _Text) -> str:
    """ "@ Room 4" anywhere, or "at" followed by a capitalized name. It runs until a
    comma or text already recognized (a date or time)."""
    for m in re.finditer(r"@\s*|\bat\s+(?=\S)", t.lower):
        start = m.end()
        if not all(t.free[m.start() : start]) or start >= len(t.original):
            continue
        if not m.group().startswith("@") and not t.original[start].isupper():
            continue
        end = start
        while end < len(t.original) and t.free[end] and t.original[end] != ",":
            end += 1
        t.take_range(m.start(), end)
        return t.original[start:end].strip()
    return ""


def parse(
    text: str,
    now: datetime,
    default_duration: timedelta = timedelta(hours=1),
    month_first: bool = True,
    default_day: date | None = None,
    default_time: time | None = None,
) -> QuickEvent:
    """default_day/default_time: the day or time slot focused in the calendar, used
    when the text names no date or time."""
    today = now.date()
    t = _Text(text[:MAX_TEXT])
    ev = QuickEvent(title="", start=now, end=now)
    day: date | None = None
    last_day: date | None = None
    start_time: time | None = None
    end_time: time | None = None
    repeat_for = None

    if m := t.find(
        r"^\s*(?:please\s+)?(?:remind me to|schedule an?|"
        r"(?:add|create)\s+an?\s+(?:event|reminder)(?:\s+(?:for|to))?)\s+(?=\S)"
    ):
        t.take(m)
    # What could be read two ways is looked for first in its longer form: "until june"
    # before times, days ("oct 3-7") before hours ("3-7pm").
    t.kind = "repeat"
    _take_repeat(t, ev)
    if ev.freq != Freq.NONE:
        repeat_for = _take_repeat_end(t, ev, today, month_first)
    else:
        t.kind = "date"
        if days := _take_days(t, today):
            day, last_day = days
    t.kind = "time"
    all_day = False
    if m := t.find(r"\ball[- ]day\b"):
        all_day = True
        t.take(m)
    if m := t.find(rf"\bin\s+(half an hour|(?:{NUM})\s*(?:minutes?|mins?|hours?|hrs?))\b"):
        amount = re.match(NUM, m.group(1))
        minutes = _number(amount.group()) * (60 if "h" in m.group(1)[amount.end() :] else 1) if amount else 30
        at = now + timedelta(minutes=minutes)
        day, start_time = at.date(), at.time().replace(second=0, microsecond=0)
        t.take(m)
    duration = _take_length(t)
    if start_time is None:
        start_time, end_time, said = _take_time(t, today)
        day = day or said
    t.kind = "date"
    if day is None or (start_time and last_day is None):
        day = _take_date(t, r"\b(?:on\s+|by\s+)?", today, month_first) or day
    t.kind = ""
    if m := t.find(r"\bsometime\b"):
        t.take(m)
    t.kind = "place"
    ev.location = _take_place(t)

    ev.title, ev.parts = t.take_title(), t.parts

    # Put it together
    ev.date_given, ev.time_given = day is not None, start_time is not None
    if start_time is None and not all_day and day is None:
        if default_time is not None:  # the focused time slot
            start_time, day = default_time, default_day
        elif default_day and default_day != today:  # a focused day: all-day there
            day, all_day = default_day, True
    nothing_given = start_time is None and not all_day and last_day is None and day in (None, today)
    day = day or default_day or today
    if nothing_given and default_day in (None, today):
        # Nothing given: the next full hour today.
        ev.start = now.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
        ev.end = ev.start + (duration or default_duration)
    elif start_time is None or all_day:
        ev.all_day = True
        ev.start = datetime.combine(day, time())
        days = max(1, round((duration or timedelta(days=1)) / timedelta(days=1)))
        if last_day:
            days = (last_day - day).days + 1
        ev.end = ev.start + timedelta(days=days)
    else:
        ev.start = datetime.combine(day, start_time)
        if end_time is not None:
            ev.end = datetime.combine(day, end_time)
            if ev.end <= ev.start:
                ev.end += timedelta(days=1)  # "10pm-1am"
        else:
            ev.end = ev.start + (duration or default_duration)
        if last_day:
            ev.end += last_day - day
    if ev.freq == Freq.WEEKLY and not ev.byday:
        ev.byday = [(ev.start.weekday(), 0)]
    if ev.byday and ev.freq == Freq.WEEKLY:
        # "every tuesday": start on the first matching day, or the start would be an
        # extra occurrence on a day the rule doesn't include.
        shift = min(_next_weekday(ev.start.date(), d) for d, _n in ev.byday) - ev.start.date()
        ev.start, ev.end = ev.start + shift, ev.end + shift
    if repeat_for:
        try:
            ev.until = _later(ev.start.date(), *repeat_for) - timedelta(days=1)
        except (OverflowError, ValueError):
            pass
    if ev.until and ev.until < ev.start.date():
        ev.until = None
    return ev
