# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Recently Deleted: events and tasks stay here for 30 days, to be restored.

Each one is kept as complete iCalendar text, in one file in Din's data folder. An entry
that was undone or restored stays in the file unseen (active is False), so that undoing
and redoing can bring it back; the undo history names the entries it goes with."""

from __future__ import annotations

import json
import os
import sys
import threading
import time
import uuid
from collections.abc import Collection, Iterable
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

from .files import atomic_write

FILE = "recently-deleted.json"
KEEP_S = 30 * 24 * 3600
EVENT, TASK = "event", "task"


@dataclass(frozen=True)
class Deleted:
    text: str  # a VCALENDAR: the event with its changed occurrences, and their time zones
    kind: str  # EVENT or TASK
    calendar: str
    calendar_name: str  # as it was called and colored, in case it's removed too
    color: str
    uid: str
    one: bool = False  # one occurrence of a series that stayed
    changed: bool = False  # that occurrence had been changed on its own
    at: float = field(default_factory=time.time)
    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    active: bool = True


TYPES = {f.name: {"str": str, "bool": bool, "float": (int, float)}[f.type] for f in fields(Deleted)}


def _read(data: object) -> Deleted | None:
    """An entry from the file, or None if it makes no sense."""
    if not isinstance(data, dict) or not all(isinstance(data.get(k), t) for k, t in TYPES.items()):
        return None
    return Deleted(**{name: data[name] for name in TYPES})


class Trash:
    """Changed on the window's thread and by the worker that writes the calendars; the
    entries are always replaced as a whole."""

    def __init__(self, folder: Path):
        self.path = folder / FILE
        self._lock = threading.Lock()
        self.entries: tuple[Deleted, ...] = ()  # newest first
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            self.entries = tuple(entry for entry in map(_read, data["deleted"]) if entry)
        except FileNotFoundError:
            pass
        except (OSError, ValueError, KeyError, TypeError, RecursionError) as e:
            self._set_aside(e)
        self.purge()

    def _set_aside(self, error: Exception) -> None:
        """Unreadable: never write over it, someone may still get something out of it."""
        print(f"Din: couldn’t read {self.path}: {error}", file=sys.stderr)
        try:
            os.replace(self.path, self.path.with_suffix(".damaged"))
        except OSError:
            pass

    def _change(self, entries: Iterable[Deleted]) -> None:
        self.entries = tuple(entries)

    def shown(self) -> list[Deleted]:
        self.purge()
        return sorted((e for e in self.entries if e.active), key=lambda e: e.at, reverse=True)

    def purge(self, now: float | None = None) -> None:
        oldest = (time.time() if now is None else now) - KEEP_S
        with self._lock:
            self._change(e for e in self.entries if e.at > oldest)

    def add(self, new: Iterable[Deleted]) -> None:
        with self._lock:
            self._change((*new, *self.entries))

    def drop(self, ids: Collection[str]) -> None:
        with self._lock:
            self._change(e for e in self.entries if e.id not in ids)

    def toggle(self, ids: Collection[str]) -> None:
        """They came back, or went again (undo and redo)."""
        with self._lock:
            self._change(
                Deleted(**{**asdict(e), "active": not e.active}) if e.id in ids else e for e in self.entries
            )

    def active(self, ids: Collection[str]) -> tuple[str, ...]:
        return tuple(e.id for e in self.entries if e.id in ids and e.active)

    def save(self) -> None:
        """On the worker: it waits for the disk."""
        self.purge()
        text = json.dumps({"deleted": [asdict(e) for e in self.entries]}, ensure_ascii=False)
        atomic_write(self.path, text)
