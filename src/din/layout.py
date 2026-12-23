# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Toolkit-independent layout helpers for the calendar views."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import datetime, time, timedelta

from .model.models import Occurrence

MIN_BLOCK = timedelta(minutes=25)  # smallest visual height of a timed event
DRAG_THRESHOLD = 6  # px the pointer must travel before a press becomes a drag


def layout_columns(segs):
    """Side-by-side layout for overlapping timed segments.

    segs: [(occ, start, end)] within one day.
    Returns [(occ, start, end, column, column_count)].
    """
    segs = sorted(segs, key=lambda t: (t[1], -(t[2] - t[1])))
    out, cluster, col_ends, cluster_end = [], [], [], None

    def flush():
        out.extend((*item, len(col_ends)) for item in cluster)

    for occ, s, e in segs:
        visual_end = max(e, s + MIN_BLOCK)
        if cluster and s >= cluster_end:
            flush()
            cluster, col_ends = [], []
        for col, end in enumerate(col_ends):
            if end <= s:
                col_ends[col] = visual_end
                break
        else:
            col = len(col_ends)
            col_ends.append(visual_end)
        cluster_end = visual_end if not cluster else max(cluster_end, visual_end)
        cluster.append((occ, s, e, col))
    if cluster:
        flush()
    return out


def assign_lanes(spans):
    """Stack multi-day bars into lanes without overlap.

    spans: [(occ, first_col, last_col)]. Returns ([(occ, first, last, lane)], lane_count).
    """
    spans = sorted(spans, key=lambda t: (t[1], t[1] - t[2]))
    lane_ends: list[int] = []
    items = []
    for occ, c0, c1 in spans:
        lane = next((i for i, end in enumerate(lane_ends) if end < c0), None)
        if lane is None:
            lane = len(lane_ends)
            lane_ends.append(c1)
        else:
            lane_ends[lane] = c1
        items.append((occ, c0, c1, lane))
    return items, len(lane_ends)


Change = tuple[Occurrence, datetime, datetime]  # an event, and when it would be instead


@dataclass
class DragState:
    """An in-progress drag of one or several events: moving, copying or resizing."""

    occ: Occurrence  # the one that was grabbed
    anchor: object  # where the drag began: a slot datetime, column index or date
    mode: str = "move"  # or "resize-start", "resize-end"
    group: list[Occurrence] = field(default_factory=list)  # everything that comes along
    active: bool = False  # becomes True once the pointer has moved far enough
    copy: bool = False  # leaves the originals where they are
    new: bool = False  # nothing is there yet: a task that time is set aside for
    both: bool = False  # resizing: the other end goes the other way
    days: int = 0  # moved by this many days
    shift: timedelta = timedelta()  # and this much earlier or later (not all-day events)
    least: timedelta = timedelta(minutes=15)  # the shortest an event can be made
    crossed: tuple[datetime, datetime] | None = None  # its times past the all-day row's edge

    def update_active(self, dx: float, dy: float) -> bool:
        if not self.active:
            self.active = abs(dx) + abs(dy) >= DRAG_THRESHOLD
        return self.active

    @property
    def lifted(self) -> list[Occurrence]:
        """The events that follow the pointer: read-only ones can only be copied."""
        return [o for o in self.group or [self.occ] if self.copy or not o.event.readonly]

    def changes(self) -> list[Change]:
        out = []
        for occ in self.lifted:
            if self.crossed:
                start, end = self.crossed
            elif self.mode == "move":
                by = timedelta(days=self.days) + (timedelta() if occ.event.all_day else self.shift)
                start, end = occ.start + by, occ.end + by
            else:
                start, end = self._resized(occ)
            out.append((occ, start, end))
        return out

    def _resized(self, occ: Occurrence) -> tuple[datetime, datetime]:
        """All-day events are resized by days, the others by time."""
        if occ.event.all_day:
            by, least = timedelta(days=self.days), timedelta(days=1)
        else:
            by, least = self.shift, min(self.least, occ.end - occ.start)
        if not by:
            return occ.start, occ.end
        start, end = occ.start, occ.end
        if self.mode == "resize-end":
            end = max(end + by, start + least)
            if self.both:
                start = min(start - by, end - least)
        else:
            start = min(start + by, end - least)
            if self.both:
                end = max(end - by, start + least)
        return start, end

    @property
    def changed(self) -> bool:
        if not self.active:
            return False
        if self.crossed or self.copy:
            return bool(self.lifted)
        return any((start, end) != (occ.start, occ.end) for occ, start, end in self.changes())

    def previews(self) -> list[Occurrence]:
        """The events as they'd be if let go now. The grabbed one comes first."""
        if not self.active:
            return []
        out = []
        for occ, start, end in sorted(self.changes(), key=lambda c: c[0].key != self.occ.key):
            event = replace(occ.event, all_day=not occ.is_banner) if self.crossed else occ.event
            out.append(Occurrence(event, start, end, color=occ.color))
        return out


# -- tidying several events up ------------------------------------------------------


def _timed(occs: list[Occurrence]) -> list[Occurrence]:
    return [o for o in occs if not o.is_banner]


def align_starts(occs: list[Occurrence]) -> list[Change]:
    """Each on its own day, all begin at the time the earliest one does."""
    occs = _timed(occs)
    first = min(o.start.time() for o in occs)
    return [(o, at := datetime.combine(o.start, first), at + (o.end - o.start)) for o in occs]


def same_length(occs: list[Occurrence]) -> list[Change]:
    """All as long as the first one selected."""
    occs = _timed(occs)
    return [(o, o.start, o.start + (occs[0].end - occs[0].start)) for o in occs]


def space_evenly(occs: list[Occurrence], snap: int) -> list[Change]:
    """The first and last stay; the others begin at even steps between them. Events on
    the same day are spaced by when they begin, and so are events on different days."""
    occs = sorted(_timed(occs), key=lambda o: (o.start.time(), o.start))
    minutes = [o.start.hour * 60 + o.start.minute for o in occs]
    step = (minutes[-1] - minutes[0]) / (len(occs) - 1)
    out = []
    for i, occ in enumerate(occs):
        at = occ.start
        if 0 < i < len(occs) - 1:
            minute = round((minutes[0] + step * i) / snap) * snap
            at = datetime.combine(occ.start, time()) + timedelta(minutes=minute)
        out.append((occ, at, at + (occ.end - occ.start)))
    return out
