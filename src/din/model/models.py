# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Core data model: events, repeat rules and occurrences. No GTK or EDS here."""

from __future__ import annotations

import re
from calendar import monthrange
from collections.abc import Iterator
from dataclasses import dataclass, field, replace
from datetime import date, datetime, time, timedelta
from typing import Any

from ..i18n import N_

# The GNOME/Adwaita accent palette.
EVENT_COLORS = [  # names are translated where shown
    (N_("Blue"), "#3584e4"),
    (N_("Teal"), "#2190a4"),
    (N_("Green"), "#3a944a"),
    (N_("Yellow"), "#c88800"),
    (N_("Orange"), "#ed5b00"),
    (N_("Red"), "#e62d42"),
    (N_("Pink"), "#d56199"),
    (N_("Purple"), "#9141ac"),
    (N_("Slate"), "#6f8396"),
]
DEFAULT_COLOR = EVENT_COLORS[0][1]
TASK_COLOR = "#7b858f"  # tasks have no calendar color

WEEKDAY_CODES = ["MO", "TU", "WE", "TH", "FR", "SA", "SU"]  # index = Python weekday


class Freq:
    NONE = "none"
    DAILY = "daily"
    WEEKLY = "weekly"
    MONTHLY = "monthly"
    YEARLY = "yearly"
    ALL = (NONE, DAILY, WEEKLY, MONTHLY, YEARLY)


class Scope:
    """Which occurrences of a recurring event a change applies to."""

    THIS = "this"
    FUTURE = "future"  # this and following
    ALL = "all"


class Reply:
    """An attendee's answer to an invitation (iCalendar PARTSTAT)."""

    NONE = "needs-action"  # not answered yet
    YES = "accepted"
    MAYBE = "tentative"
    NO = "declined"
    DELEGATED = "delegated"


@dataclass
class Attendee:
    """Someone invited to an event, or its organizer."""

    email: str
    name: str = ""
    reply: str = Reply.NONE

    @property
    def label(self) -> str:
        return self.name or self.email

    def is_(self, email: str | None) -> bool:
        return bool(email) and self.email.casefold() == email.casefold()


# The fields of an event's repeat rule, as they are when it doesn't repeat.
NO_RULE = {
    "freq": Freq.NONE,
    "interval": 1,
    "byday": (),
    "bymonthday": None,
    "count": None,
    "until": None,
    "rrule_extra": "",
}


@dataclass(slots=True)  # there can be thousands: this takes a quarter of the memory
class Event:
    title: str
    start: datetime  # local wall-clock time (naive); all-day events use midnight
    end: datetime  # exclusive; all-day events end at midnight after the last day
    all_day: bool = False
    location: str = ""
    notes: str = ""
    color: str | None = None  # per-event override; None = use the calendar's color
    # Repeat rule (RFC 5545 subset we can edit).
    freq: str = Freq.NONE
    interval: int = 1
    byday: list[tuple[int, int]] = field(default_factory=list)  # (weekday Mon=0, ordinal; 0=every)
    bymonthday: int | None = None
    count: int | None = None
    until: date | None = None
    rrule_extra: str = ""  # RRULE parts we don't edit, kept verbatim
    reminders: list[int] = field(default_factory=list)  # minutes before start
    url: str = ""  # the event's web page (iCalendar URL)
    travel_minutes: int = 0  # time to get there, shown before the event (X-APPLE-TRAVEL-DURATION)
    attachments: list[str] = field(default_factory=list)  # links and files (iCalendar ATTACH URIs)
    tzid: str | None = None  # event time zone; None = local time
    # That zone as the event's calendar has it: not every computer knows Outlook's names.
    zone: Any = field(default=None, repr=False, compare=False)
    geo: tuple[float, float] | None = None  # where the location is (iCalendar GEO): latitude, longitude
    place: str = ""  # the location's OpenStreetMap id ("N123", "W45"), when picked from a search
    busy: bool = True  # shown as busy to others (iCalendar TRANSP); False: free, like a reminder
    tentative: bool = False  # may not happen (STATUS); drawn as an outline
    private: bool = False  # others who can see the calendar see only that it's busy (CLASS)
    organizer: Attendee | None = None
    attendees: list[Attendee] = field(default_factory=list)  # invited people (ATTENDEE)
    # Reads organizer and attendees from the calendar data the first time they're
    # needed (load_people), not for every event: a guest list can be long.
    people_loader: Any = field(default=None, repr=False, compare=False)
    # Din counts down to it: chosen in the editor, kept in Din's settings (widgets/countdowns.py)
    # and never in the calendar, so only the editor's events have it.
    counted: bool = False
    # Where it lives.
    calendar: str | None = None  # EDS source UID
    uid: str | None = None  # iCalendar UID
    readonly: bool = False
    raw: Any = field(default=None, repr=False, compare=False)  # original iCalendar component

    @property
    def duration(self) -> timedelta:
        return self.end - self.start

    @property
    def is_recurring(self) -> bool:
        return self.freq != Freq.NONE

    @property
    def repeats(self) -> bool:
        """It has a repeat rule, even one Din can't edit (is_recurring: one it can)."""
        return self.is_recurring or bool(self.rrule_extra)

    def rule(self) -> dict:
        """The repeat rule: every field that makes it up, to compare or copy."""
        return {name: getattr(self, name) for name in NO_RULE} | {"byday": sorted(self.byday)}

    def set_rule(self, rule: dict) -> Event:
        for name, value in rule.items():
            setattr(self, name, list(value) if name == "byday" else value)
        return self

    def clone(self, **changes) -> Event:
        """A detached copy that can be saved as a new event."""
        changes.setdefault("byday", list(self.byday))
        changes.setdefault("reminders", list(self.reminders))
        changes.setdefault("attachments", list(self.attachments))
        self.load_people()
        changes.setdefault("attendees", [replace(a) for a in self.attendees])
        return replace(self, uid=None, raw=None, readonly=False, **changes)

    def load_people(self) -> Event:
        """Fill in organizer and attendees, if they haven't been read yet."""
        if self.people_loader is not None:
            self.organizer, self.attendees = self.people_loader()
            self.people_loader = None
        return self

    def attendee(self, email: str | None) -> Attendee | None:
        """The attendee with this email (you, when given your account's address)."""
        if not email:
            return None  # no address, no answer to look up (and nothing to read)
        self.load_people()
        return next((a for a in self.attendees if a.is_(email)), None)

    def organized_by(self, email: str | None) -> bool:
        """Did this person send the invitations (or is it nobody's meeting)?"""
        self.load_people()
        return self.organizer is None or self.organizer.is_(email)

    def my_reply(self, email: str | None) -> str | None:
        """Your answer, if you're invited by someone else; None otherwise."""
        me = self.attendee(email)
        return me.reply if me is not None and not self.organized_by(email) else None

    def same_rule(self, other: Event) -> bool:
        return self.rule() == other.rule()

    def _picks_month_day(self) -> bool:
        """Repeats on one day of the month: the 14th, or the second Wednesday."""
        if self.freq == Freq.YEARLY and not re.fullmatch(r"BYMONTH=\d+", self.rrule_extra):
            return False
        if self.freq not in (Freq.MONTHLY, Freq.YEARLY) or "BYSETPOS" in self.rrule_extra:
            return False
        return bool(self.bymonthday) != (len(self.byday) == 1 and self.byday[0][1] != 0)

    def move_rule(self, days: int, to: date) -> None:
        """An occurrence was moved by this many days, to this date, and the others go
        along: the rule has to name the new days."""
        if self.until:
            self.until += timedelta(days=days)
        if self.freq == Freq.MONTHLY and not (self.bymonthday or self.byday or self.rrule_extra):
            self.bymonthday = (to - timedelta(days=days)).day  # it went by the start: say so
        if self.freq == Freq.WEEKLY:
            self.byday = [((weekday + days) % 7, n) for weekday, n in self.byday]
        elif self._picks_month_day():
            last = (to + timedelta(days=1)).month != to.month
            if self.bymonthday:
                # The 31st means the last day: as a number, it would skip the shorter months.
                self.bymonthday = -1 if last and (to.day > 28 or self.bymonthday < 0) else to.day
            else:
                nth = (to.day - 1) // 7 + 1
                final = (to + timedelta(days=7)).month != to.month
                self.byday = [(to.weekday(), -1 if nth == 5 or (self.byday[0][1] < 0 and final) else nth)]
            if self.freq == Freq.YEARLY:
                self.rrule_extra = f"BYMONTH={to.month}"

    def goes_by_start(self) -> bool:
        """Repeats every year on the date it starts, without the rule naming it."""
        return self.freq == Freq.YEARLY and not (self.byday or self.bymonthday or self.rrule_extra)

    def day_in(self, year: int, month: int) -> date | None:
        """The day this repeats on in a month, for a rule that picks one day of the month.
        month may run past 12, or below 1."""
        if not self._picks_month_day():
            return None
        year, month = year + (month - 1) // 12, (month - 1) % 12 + 1
        first_weekday, length = monthrange(year, month)
        if self.bymonthday:
            day = self.bymonthday if self.bymonthday > 0 else length + 1 + self.bymonthday
        else:
            weekday, n = self.byday[0]
            day = 1 + (weekday - first_weekday) % 7
            day += 7 * (n - 1) if n > 0 else 7 * ((length - day) // 7 + 1 + n)
        return date(year, month, day) if 1 <= day <= length else None


@dataclass
class Task:
    title: str
    due: date | datetime | None = None  # a date, or a date and time
    done: bool = False
    notes: str = ""
    list: str | None = None  # EDS task list source UID
    new_list: str | None = None  # set to move the task to another list when saving
    uid: str | None = None
    readonly: bool = False
    raw: Any = field(default=None, repr=False, compare=False)
    priority: int = 0  # 1 (high) to 9 (low), 0 for none, as in iCalendar
    rrule: str = ""  # repeats: done, it's due again at the next of these times
    reminder: int | None = None  # minutes before it's due (before that day, without a time)
    parent: str | None = None  # it's a step of this task
    order: int = 0  # among the steps
    steps: list[Task] = field(default_factory=lambda: [])  # (list is a field here)

    @property
    def due_date(self) -> date | None:
        return self.due.date() if isinstance(self.due, datetime) else self.due


@dataclass(eq=False, slots=True)
class Occurrence:
    """One concrete instance of an event (a recurring event has many)."""

    event: Event
    start: datetime
    end: datetime
    rid: Any = None  # recurrence id of this instance (see ical.rid_time), None if not recurring
    color: str = DEFAULT_COLOR  # resolved display color

    @property
    def key(self) -> tuple:
        return (self.event.calendar, self.event.uid, self.start)

    @property
    def is_banner(self) -> bool:
        """Shown as a bar across days rather than as a timed block."""
        return self.event.all_day or self.end - self.start >= timedelta(days=1)

    @property
    def is_instance(self) -> bool:
        """Part of a recurring series (including individually edited ones)."""
        return self.rid is not None


class TaskMark(Occurrence):
    """A task on the day it's due, for the views to show among that day's events. It's
    a read-only stand-in: only its task can be ticked or opened, and nothing that
    changes events ever gets it (Window.select and show_event leave it out).
    at_time: one with a due time is shown at that time, not among the all-day events."""

    LENGTH = timedelta(minutes=30)  # the room it takes at its time

    def __init__(self, task: Task, at_time: bool = False):
        start = datetime.combine(task.due_date, time())
        end = start + timedelta(days=1)
        timed = at_time and isinstance(task.due, datetime)
        if timed:
            start, end = task.due, min(task.due + self.LENGTH, end)  # never into the next day
        event = Event(task.title, start, end, all_day=not timed, uid=f"task:{task.uid}", readonly=True)
        super().__init__(event, start, end, color=TASK_COLOR)
        self.task = task


def days_covered(start: datetime, end: datetime) -> Iterator[date]:
    """Calendar days touched by [start, end). An end at midnight doesn't count."""
    last = (end - timedelta(microseconds=1)).date() if end > start else start.date()
    d = start.date()
    while d <= last:
        yield d
        d += timedelta(days=1)


def overlaps(start: datetime, end: datetime, range_start: datetime, range_end: datetime) -> bool:
    # Zero-length events count when their instant falls inside the range.
    return start < range_end and (end > range_start or start >= range_start)


DAY = timedelta(days=1)


def sort_occurrences(occs: list[Occurrence]) -> list[Occurrence]:
    def place(o: Occurrence) -> tuple:  # as is_banner, but the length is worked out once
        length = o.end - o.start
        return not (o.event.all_day or length >= DAY), o.start, -length, o.event.title

    occs.sort(key=place)
    return occs
