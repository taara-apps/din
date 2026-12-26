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


def name_of(calendar: str, uid: str) -> str:
    """An event's name in History.left."""
    return f"{calendar}/{uid}"


def _entries(data: list) -> list[Entry]:
    """Older versions of Din saved no list of deleted entries."""
    return [(label, [tuple(s) for s in snaps], *(rest or [[]])) for label, snaps, *rest in data]


class History:
    def __init__(self, path: Path | None = None):
        self.path = path or _path()
        self.undo: list[Entry] = []
        self.redo: list[Entry] = []
        self._failed: list[Entry] = []  # those that couldn't be restored lately
        # Stack, entry, and how many are under it (-1: it can't go back there).
        self._taken: tuple[list[Entry], Entry, int] | None = None
        self._forgotten: set[tuple[str, str]] = set()  # meanwhile
        # How Din last left each event (ical.gist): when it's different now, something else
        # changed it. Written on the worker thread, see Backend.note.
        self.left: dict[str, str] = {}
        try:
            data = json.loads(self.path.read_text())
            self.undo, self.redo = _entries(data["undo"]), _entries(data["redo"])
            self.left = {str(k): str(v) for k, v in data.get("looks", {}).items()}
        except (OSError, ValueError, KeyError, RecursionError, TypeError):
            pass

    def record(self, label: str, snapshots: list[Snapshot], deleted: Iterable[str] = ()) -> None:
        """A new change: it can be undone, and anything undone before can't be redone."""
        self.undo.append((label, snapshots, list(deleted)))
        over = max(0, len(self.undo) - LIMIT)
        del self.undo[:over]
        self.redo.clear()
        if self._taken:
            stack, entry, place = self._taken
            self._taken = (stack, entry, -1 if stack is self.redo else max(0, place - over))
        self.save()

    def take(self, stack: list[Entry]) -> Entry | None:
        """The newest entry of undo or redo, to restore it. Then: done() or put_back()."""
        if not stack:
            return None
        entry = stack.pop()
        self._taken, self._forgotten = (stack, entry, len(stack)), set()
        return entry

    def done(self, target: list[Entry], before: list[Snapshot]) -> None:
        """The entry taken was restored. before: how things were, to go back to that."""
        if self._taken:
            _stack, (label, _snaps, deleted), _place = self._taken
            before = [snap for snap in before if (snap[0], snap[1]) not in self._forgotten]
            if before:
                target.append((label, before, deleted))
        self._taken = None

    def leave(self) -> None:
        """The entry taken wasn't restored, as what it changed is different by now."""
        taken, self._taken = self._taken, None
        if taken and taken[2] >= 0:
            taken[0].insert(taken[2], taken[1])

    def put_back(self) -> None:
        """The entry taken couldn't be restored: it stays, to try again. When it fails again,
        the newest one that has nothing to do with it comes first, so that calendars that
        can't be changed don't hold up the others."""
        taken, self._taken = self._taken, None
        if taken is None or taken[2] < 0:
            return  # it was deleted for good, or there's been a new change since it was undone
        stack, entry, place = taken
        stack.insert(place, entry)
        if not any(entry is failed for failed in self._failed):
            self._failed.append(entry)
            return
        for failed in (self._failed, [entry]):  # when all others have failed too, try them again
            held_up = {calendar for _label, snaps, _ids in failed for calendar, *_event in snaps}
            for n in range(min(place, len(stack) - 1) - 1, -1, -1):
                calendars = {calendar for calendar, *_event in stack[n][1]}
                if held_up.isdisjoint(calendars):
                    stack.append(stack.pop(n))
                    self._failed = list(failed)
                    return
                held_up |= calendars  # changes of the same calendar stay in order

    def forget(self, events: set[tuple[str, str]], deleted: set[str]) -> None:
        """Deleted for good: events (calendar, uid) can't come back by undoing either."""

        def left(entry: Entry) -> Entry | None:
            label, snaps, ids = entry
            snaps = [snap for snap in snaps if (snap[0], snap[1]) not in events]
            return (label, snaps, ids) if snaps and not deleted.intersection(ids) else None

        self._forgotten |= events
        if self._taken:
            stack, entry, place = self._taken
            under = place if place < 0 else sum(left(e) is not None for e in stack[:place])
            entry = left(entry)
            self._taken = (stack, entry, under) if entry else None
        for stack in (self.undo, self.redo):
            stack[:] = [entry for entry in map(left, stack) if entry]
        self.save()

    def save(self) -> None:
        try:
            undo, redo = self.undo[-LIMIT:], self.redo[-LIMIT:]
            named = {name_of(*snap[:2]) for _label, snaps, *_ids in [*undo, *redo] for snap in snaps}
            left = {k: v for k, v in self.left.copy().items() if k in named}
            text = json.dumps({"undo": undo, "redo": redo, "looks": left})
            atomic_write(self.path, text, sync=False)  # on the main thread: don't wait for the disk
        except OSError:
            pass  # history is a convenience; never fail a change because of it
