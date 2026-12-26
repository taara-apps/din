# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Templates: events you add often, with their length, calendar, reminders and so on.

Quick add uses one when the text starts with its name: "gym session friday 6pm". An event
used before works the same way, as a template made on the spot."""

from __future__ import annotations

import json
import os
import re
import sys
import uuid
from collections.abc import Callable, Iterable
from dataclasses import asdict, dataclass, field, fields
from datetime import timedelta
from pathlib import Path

from .files import atomic_write
from .models import Event
from .quickadd import QuickEvent

FILE = "templates.json"
LONGEST = 366 * 24 * 60  # minutes


@dataclass(frozen=True)
class Template:
    name: str
    minutes: int = 60  # how long; whole days when all_day
    all_day: bool = False
    at: int | None = None  # starts at this minute of the day; None: whenever you say
    calendar: str = ""  # empty, or gone: the one new events go in
    location: str = ""
    notes: str = ""
    color: str | None = None
    reminders: tuple[int, ...] = ()
    links: tuple[str, ...] = ()
    travel: int = 0
    busy: bool = True
    private: bool = False
    id: str = field(default_factory=lambda: str(uuid.uuid4()))

    @classmethod
    def of(cls, ev: Event, at: bool = False) -> Template:
        """An event as a template. at: with its time of day too."""
        return cls(
            name=" ".join(ev.title.split()),
            minutes=min(LONGEST, max(1, round((ev.end - ev.start).total_seconds() / 60))),
            all_day=ev.all_day,
            at=ev.start.hour * 60 + ev.start.minute if at and not ev.all_day else None,
            calendar=ev.calendar or "",
            location=ev.location,
            notes=ev.notes,
            color=ev.color,
            reminders=tuple(ev.reminders),
            links=tuple(ev.attachments),
            travel=ev.travel_minutes,
            busy=ev.busy,
            private=ev.private,
        )

    def fill(self, ev: Event) -> Event:
        """Give an event what the template has, except its title, time and calendar."""
        ev.location = ev.location or self.location
        ev.notes, ev.color = self.notes, self.color
        ev.reminders, ev.attachments = list(self.reminders), list(self.links)
        ev.travel_minutes = 0 if ev.all_day else self.travel
        ev.busy, ev.private = self.busy, self.private
        return ev


def _list_of(value: object, kind: type) -> bool:
    return isinstance(value, list) and all(type(v) is kind for v in value)


CHECKS: dict[str, Callable[[object], bool]] = {
    "name": lambda v: isinstance(v, str) and bool(v.strip()),
    "minutes": lambda v: type(v) is int and 0 < v <= LONGEST,
    "at": lambda v: v is None or (type(v) is int and 0 <= v < 1440),
    "color": lambda v: v is None or (isinstance(v, str) and bool(re.fullmatch(r"#[0-9a-fA-F]{6}", v))),
    "reminders": lambda v: _list_of(v, int) and all(abs(m) <= LONGEST for m in v),
    "links": lambda v: _list_of(v, str),
    "travel": lambda v: type(v) is int and 0 <= v <= 1440,
    **{name: lambda v: isinstance(v, bool) for name in ("all_day", "busy", "private")},
    **{name: lambda v: isinstance(v, str) for name in ("calendar", "location", "notes", "id")},
}


def _read(data: object) -> Template | None:
    """A template from the file, or None if it makes no sense."""
    if not isinstance(data, dict):
        return None
    known = {f.name: data[f.name] for f in fields(Template) if f.name in data}
    if "name" not in known or not all(CHECKS[name](value) for name, value in known.items()):
        return None
    for name in ("reminders", "links"):
        known[name] = tuple(known.get(name, ()))
    return Template(**known)


class Templates:
    def __init__(self, folder: Path):
        self.path = folder / FILE
        self.all: list[Template] = []  # in the order they were added
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            self.all = [t for t in map(_read, data["templates"]) if t]
        except FileNotFoundError:
            pass
        except (OSError, ValueError, KeyError, TypeError, RecursionError) as e:
            print(f"Din: couldn’t read {self.path}: {e}", file=sys.stderr)
            try:  # never write over it: someone may still get something out of it
                os.replace(self.path, self.path.with_suffix(".damaged"))
            except OSError:
                pass

    def put(self, new: Template, at: int | None = None) -> None:
        """Add one, or replace it (the same id). at: its place in the list."""
        ids = [t.id for t in self.all]
        if new.id in ids:
            self.all[ids.index(new.id)] = new
        else:
            self.all.insert(len(self.all) if at is None else at, new)

    def remove(self, template: Template) -> int:
        place = [t.id for t in self.all].index(template.id)
        del self.all[place]
        return place

    def named(self, name: str) -> Template | None:
        name = " ".join(name.split()).casefold()
        return next((t for t in self.all if t.name.casefold() == name), None)

    def save(self) -> None:
        """On a worker: it waits for the disk."""
        text = json.dumps({"templates": [asdict(t) for t in self.all]}, ensure_ascii=False)
        atomic_write(self.path, text)


def _after_name(text: str, name: str) -> int | None:
    """Where the rest of the text begins, if it starts with this name."""
    words = r"\s+".join(re.escape(word) for word in name.split())
    found = re.match(rf"\s*{words}(?!\w)", text, re.IGNORECASE)
    return found.end() if found and words else None


def understand(
    text: str,
    templates: Iterable[Template],
    parse: Callable[[str, timedelta | None], QuickEvent],
) -> tuple[QuickEvent, Template | None]:
    """What quick add's text means, and the template it starts with the name of (the
    longest name, if there are several). parse: reads a text, with a default length.
    A time, length or place in the text goes before the template's own."""
    found = [(end, t) for t in templates if (end := _after_name(text, t.name)) is not None]
    if not found:
        return parse(text, None), None
    end, template = max(found, key=lambda pair: pair[0])
    # The name is set aside, so words in it ("Monday review") aren't read as a date.
    rest, before = text[end:], ""
    length = timedelta(minutes=template.minutes)
    quick = parse(rest, length)
    if not quick.time_given and not re.search(r"\ball[- ]day\b", rest, re.IGNORECASE):
        if template.all_day:
            before = "all day "
        elif template.at is not None:
            before = f"{template.at // 60:02d}:{template.at % 60:02d} "
        if before:
            quick = parse(before + rest, length)
    if template.all_day and quick.all_day and quick.end - quick.start == timedelta(days=1):
        quick.end = quick.start + length  # no days of its own in the text
    shift = end - len(before)
    name_start = len(text) - len(text.lstrip())
    quick.parts = [
        (name_start, end, "title"),
        *((a + shift, b + shift, kind) for a, b, kind in quick.parts if a + shift >= end),
    ]
    quick.title = f"{template.name} {quick.title}".strip()
    return quick, template


def with_name(text: str, quick: QuickEvent, name: str) -> str:
    """The text with a picked name for its title, keeping the date, time and so on."""
    rest = list(text)
    for start, end, kind in quick.parts:
        if kind == "title":
            rest[start:end] = " " * (end - start)
    return " ".join([name, *"".join(rest).split()]) + " "


def starts_like(title: str, typed: str) -> bool:
    """Does each typed word begin a word of the title?"""
    words = as_words(title)
    return all(start in words for start in as_starts(typed))


def as_words(title: str) -> str:
    """A title as as_starts() finds words in it: every word has a space before it."""
    return " " + " ".join(title.casefold().split())


def as_starts(typed: str) -> list[str]:
    return [f" {start}" for start in typed.casefold().split()]
