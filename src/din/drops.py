# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Dragged events, shown where they were dropped until their calendar has them there.

A drop is written in the background, and the calendar reports the change a moment later.
Until then the event is shown where it was dropped, so it doesn't jump back to where it
came from."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta

from gi.repository import GLib

from .model.eds import Backend
from .model.models import Occurrence, overlaps, sort_occurrences

WAIT_MS = 5000  # longest to show a saved drop the calendar hasn’t reported yet
SETTLE_MS = 600  # after quick drags there and back


@dataclass(eq=False)
class Drop:
    """A dragged event, shown where it was dropped until the calendar reports the change."""

    old_key: tuple | None  # the occurrence it replaces; None for a copy
    shown: Occurrence
    saved: bool = False
    arrived: bool = False  # its calendar has it, maybe before the write is finished
    drag: int = 0  # which drag it's from: several events can be dragged at once
    uid: str | None = None  # a copy's own, once it's saved

    def goes_on(self, earlier: Drop) -> bool:
        """Was it dragged on from where the earlier drag had left it?"""
        return self.drag > earlier.drag and self.old_key == earlier.shown.key


class Drops:
    """Those waiting for their calendars. refresh: shows the events again, when one that was
    waiting is forgotten."""

    def __init__(self, backend: Backend, refresh: Callable[[], None]):
        self.backend, self._refresh = backend, refresh
        self.waiting: list[Drop] = []
        self._drags = 0  # so far

    def add(self, shown: list[tuple[Occurrence | None, Occurrence]]) -> list[Drop]:
        """Events to show in place of others (None for a new copy) until they're saved."""
        self._drags += 1
        drops = [Drop(occ.key if occ else None, new, drag=self._drags) for occ, new in shown]
        self.waiting += drops
        return drops

    def over(self, occs: list[Occurrence], start: datetime, end: datetime) -> list[Occurrence]:
        """What the calendars have between start and end, with the dropped events in place."""
        if not self.waiting:
            return occs
        hidden = {d.old_key for d in self.waiting}
        shown = [o for o in occs if o.key not in hidden]
        # Once the calendar has the change, the event itself is in occs (with another UID,
        # when "this and following" made it an event of its own).
        present = {(o.event.calendar, o.event.title, o.start, o.end) for o in shown}
        for d in self.waiting:
            o = d.shown
            if any(later.goes_on(d) for later in self.waiting):
                continue  # dragged on from there before it was saved
            if (o.event.calendar, o.event.title, o.start, o.end) not in present and overlaps(
                o.start, o.end, start, end
            ):
                shown.append(o)
        return sort_occurrences(shown)

    def saved(self, drops: list[Drop]) -> None:
        """The calendar reports the saved change right after the write returns; if it
        doesn't (a slow or remote calendar), stop waiting after a while."""
        for drop in drops:
            drop.saved = True
        self.forget([d for d in drops if d.arrived], refresh=True)

        def give_up():
            self.forget(drops, refresh=True)
            return GLib.SOURCE_REMOVE

        if drops:
            GLib.timeout_add(WAIT_MS, give_up)

    def forget(self, drops: list[Drop], refresh: bool = False) -> None:
        left = [d for d in self.waiting if d not in drops]
        if len(left) != len(self.waiting):
            self.waiting = left
            if refresh:
                self._refresh()

    def forget_saved(self) -> None:
        """After an undo: what was dragged may be back."""
        self.waiting = [d for d in self.waiting if not d.saved]

    def calendars_changed(self) -> None:
        """Forget those their calendars have now. The caller shows the events again."""
        waiting: list[Drop] = []
        for drop in self.waiting:
            # Dragged twice quickly, the calendar may have reported only the first change.
            follows = any(drop.goes_on(d) for d in waiting)
            drop.arrived = drop.arrived or not (follows or self._is_waiting(drop))
            if not (drop.saved and drop.arrived):
                waiting.append(drop)
        self.waiting = waiting
        for drop in waiting:
            # Dragged there and back, it's where the first drag began, so that one never
            # seems to arrive. The calendar may also pass by on its way: wait a little.
            chain = [drop]
            while later := next((d for d in waiting if d.goes_on(chain[-1])), None):
                chain.append(later)
            if len(chain) > 1 and all(d.saved for d in chain) and self._has(chain[-1]):
                GLib.timeout_add(SETTLE_MS, self._settled, chain)

    def _settled(self, chain: list[Drop]) -> bool:
        if self._has(chain[-1]):
            self.forget(chain, refresh=True)
        return GLib.SOURCE_REMOVE

    def _has(self, drop: Drop) -> bool:
        """Does its calendar show the event where it was dropped?"""
        o = drop.shown
        cal = self.backend.calendar(o.event.calendar)
        there = self.backend.occurrences(o.start, o.start + timedelta(minutes=1), [cal]) if cal else []
        return any((e.event.title, e.start, e.end) == (o.event.title, o.start, o.end) for e in there)

    def _is_waiting(self, drop: Drop) -> bool:
        """Does its calendar still have the event where it was dragged from? Another
        calendar's report, or one about another event, can come first."""
        cal = self.backend.calendar(drop.shown.event.calendar)
        if cal is None:
            return False
        if cal.uid not in self.backend.reported:
            return True

        if self._has(drop):
            return False
        if drop.old_key is None:  # new: until it's there, maybe not as it was sent
            return drop.uid is None or drop.uid not in cal.items
        start = drop.old_key[2]
        there = self.backend.occurrences(start, start + timedelta(minutes=1), [cal])
        return any(o.key == drop.old_key for o in there)
