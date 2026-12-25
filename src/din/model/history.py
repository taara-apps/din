# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Undo/redo history that survives restarting Din.

Each entry is a label plus the snapshots needed to restore the affected events
(see Backend.snapshot): (calendar uid, event uid, [iCalendar text, …]). An empty
text list means "the event didn't exist", so restoring removes it. The entries in
Recently Deleted (trash.py) that come or go with the change are named too.
"""

from __future__ import annotations

import json
import os
from collections.abc import Iterable
from pathlib import Path

from .files import atomic_write

LIMIT = 50

Snapshot = tuple[str, str, list[str]]
Entry = tuple[str, list[Snapshot], list[str]]


def _path() -> Path:
    base = os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state"
    return Path(base) / "din" / "history.json"


def _entries(data: list) -> list[Entry]:
    """Older versions of Din saved no list of deleted entries."""
    return [(label, [tuple(s) for s in snaps], *(rest or [[]])) for label, snaps, *rest in data]


class History:
    def __init__(self, path: Path | None = None):
        self.path = path or _path()
        self.undo: list[Entry] = []
        self.redo: list[Entry] = []
        self._failed: Entry | None = None  # the last one that couldn't be restored
        try:
            data = json.loads(self.path.read_text())
            self.undo, self.redo = _entries(data["undo"]), _entries(data["redo"])
        except (OSError, ValueError, KeyError, RecursionError, TypeError):
            pass

    def record(self, label: str, snapshots: list[Snapshot], deleted: Iterable[str] = ()) -> None:
        """A new change: it can be undone, and anything undone before can't be redone."""
        self.undo.append((label, snapshots, list(deleted)))
        del self.undo[:-LIMIT]
        self.redo.clear()
        self.save()

    def put_back(self, stack: list[Entry], entry: Entry, place: int) -> None:
        """An entry of undo or redo couldn't be restored: it stays, to try again. When it
        fails again, the newest one that has nothing to do with it comes first, so that a
        calendar that can't be changed doesn't hold up the others."""
        stack.insert(place, entry)
        if entry is not self._failed:
            self._failed = entry
            return
        held_up = {calendar for calendar, *_event in entry[1]}
        for n in range(min(place, len(stack) - 1) - 1, -1, -1):
            calendars = {calendar for calendar, *_event in stack[n][1]}
            if held_up.isdisjoint(calendars):
                stack.append(stack.pop(n))
                return
            held_up |= calendars  # changes of the same calendar stay in order

    def forget(self, events: set[tuple[str, str]], deleted: set[str]) -> None:
        """Deleted for good: events (calendar, uid) can't come back by undoing either."""
        for stack in (self.undo, self.redo):
            kept = [
                (label, [s for s in snaps if (s[0], s[1]) not in events], ids)
                for label, snaps, ids in stack
                if not deleted.intersection(ids)
            ]
            stack[:] = [entry for entry in kept if entry[1]]
        self.save()

    def save(self) -> None:
        try:
            text = json.dumps({"undo": self.undo[-LIMIT:], "redo": self.redo[-LIMIT:]})
            atomic_write(self.path, text, sync=False)  # on the main thread: don't wait for the disk
        except OSError:
            pass  # history is a convenience; never fail a change because of it
