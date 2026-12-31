# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""The chosen one's background flows to the next one like a drop, as in Panna and Raag:
around a list with a sidebar's style, a group of toggles, or the weeks of a small month.

Each edge of the drop has a spring of its own that never goes past the end. The edges in
front are quicker than those behind, so the drop stretches on the way, and gets thinner.
Choosing again meanwhile adds to the movement, so nothing jumps."""

from __future__ import annotations

import math
from typing import NamedTuple

from gi.repository import Adw, GLib, Graphene, Gsk, Gtk

FRONT, BACK = 26.0, 16.0  # how quick the springs are, in radians a second
SETTLED = 0.2  # pixels: an edge this near is there
LEAST, MOST = 0.1, 1.0  # seconds a movement takes, whatever the distance
CHOSEN = Gtk.StateFlags.SELECTED | Gtk.StateFlags.CHECKED

Edges = tuple[float, float, float, float]  # left, top, right, bottom


def left(speed: float, seconds: float) -> float:
    """How much of the way is left: 1 to 0."""
    return 1.0 if seconds <= 0 else (1 + speed * seconds) * math.exp(-speed * seconds)


def springs(by: Edges) -> Edges:
    """The edges' speeds, for a drop that was `by` away from where it goes."""
    speeds = []
    for side in range(4):
        forward = by[side % 2] + by[side % 2 + 2] < 0  # to the right, or down
        speeds.append(FRONT if forward == (side >= 2) else BACK)
    return tuple(speeds)


def drop_shape(at: Edges, rest: Edges) -> Edges:
    """The drop's edges on the way: where it's longer than at rest, it's thinner."""
    x, y, x2, y2 = at
    width, height = rest[2] - rest[0], rest[3] - rest[1]
    longer, taller = max(0.0, x2 - x - width), max(0.0, y2 - y - height)
    dx, dy = min(0.05 * taller, 0.14 * width), min(0.05 * longer, 0.14 * height)
    return x + dx, y + dy, x2 - dx, y2 - dy


class Step(NamedTuple):
    """One movement: how far each edge had to go, and since when (in seconds)."""

    by: Edges
    speeds: Edges
    start: float

    def at(self, side: int, now: float) -> float:
        return self.by[side] * left(self.speeds[side], now - self.start)

    def is_over(self, now: float) -> bool:
        since = now - self.start
        return since >= MOST or (since >= LEAST and all(abs(self.at(i, now)) < SETTLED for i in range(4)))


class Ink(Gtk.Overlay):
    """Holds a Gtk.ListBox or an Adw.ToggleGroup, and draws its chosen row or toggle
    while it flows. At rest, the usual styles do."""

    __gtype_name__ = "DinInk"

    def __init__(self, child: Gtk.Widget | None = None, told: bool = False, **kwargs):
        """told: choose() says which one is chosen, as the child isn't a list or a group of
        toggles. Its background is light, so its text keeps its color."""
        super().__init__(**kwargs)
        self.add_css_class("ink")
        self._told, self._choice = told, None
        if told:
            self.add_css_class("under")
        # Never seen: they only know the colors, in light and dark (style.css).
        self._ink, self._on_ink = (Gtk.Box(css_classes=[c], visible=False) for c in ("ink-color", "ink-on"))
        self.add_overlay(self._ink)
        self.add_overlay(self._on_ink)
        self._on = None  # the chosen one: GTK's weak reference, as Python's object for it comes and goes
        self._from: Edges | None = None  # how far it was, until the next frame starts moving
        self._steps: list[Step] = []
        self._looking = False
        self._flowing = False
        self.connect("notify::child", lambda *_args: self._follow())
        if child is not None:
            self.set_child(child)

    def _follow(self) -> None:
        group = self.get_child()
        if isinstance(group, Gtk.ListBox):
            group.connect("row-selected", lambda *_args: self.look())
        elif isinstance(group, Adw.ToggleGroup):
            group.connect("notify::active", lambda *_args: self.look())
        self.look()

    def look(self) -> None:
        """Another one may be chosen now: flow there, once everything that goes with the
        choice is done and before it's drawn."""
        if not self._looking:
            self._looking = True
            GLib.idle_add(self._look_now, priority=GLib.PRIORITY_HIGH_IDLE)

    def choose(self, widget: Gtk.Widget | None, flow: bool = True) -> None:
        """This one is chosen now. Without flowing, if all around it changed too."""
        self._choice = widget.weak_ref() if widget is not None else None
        if flow:
            self.look()
        else:
            self._on = self._choice
            self._rest()

    def _look_now(self) -> bool:
        self._looking = False
        self._go()
        return GLib.SOURCE_REMOVE

    def _chosen(self) -> Gtk.Widget | None:
        if self._told:
            return self._choice and self._choice()
        child = self.get_child() and self.get_child().get_first_child()
        while child is not None and not child.get_state_flags() & CHOSEN:
            child = child.get_next_sibling()
        return child

    def _place(self, widget: Gtk.Widget | None) -> Edges | None:
        if widget is None or not widget.get_mapped():
            return None
        known, box = widget.compute_bounds(self)
        if not known:
            return None
        x, y = box.get_x(), box.get_y()
        return x, y, x + box.get_width(), y + box.get_height()

    def _go(self) -> None:
        old, new = self._on and self._on(), self._chosen()
        if old == new:
            return
        self._on = new.weak_ref() if new is not None else None
        before, after = self._place(old), self._place(new)
        if before is None or after is None:  # out of sight, or gone: it's there at once
            self._rest()
            return
        if not Adw.get_enable_animations(self):
            return
        waiting = self._from or (0.0, 0.0, 0.0, 0.0)
        self._from = tuple(w + b - a for w, b, a in zip(waiting, before, after, strict=True))
        self.queue_draw()
        if not self._flowing:
            self._flowing = True
            self.add_css_class("flowing")
            self.add_tick_callback(self._tick)

    def _tick(self, _widget, clock) -> bool:
        now = clock.get_frame_time() / 1e6
        self.queue_draw()
        there = self._from is None and all(step.is_over(now) for step in self._steps)
        # Hidden meanwhile: it isn't drawn any more, so it would never get there.
        if there or not self._flowing or not self.get_mapped():
            self._rest()
            return GLib.SOURCE_REMOVE
        return GLib.SOURCE_CONTINUE

    def _rest(self) -> None:
        """There: the styles take over."""
        self._from, self._flowing = None, False
        self._steps.clear()
        self.remove_css_class("flowing")
        self.queue_draw()

    def _drop(self, now: float) -> Edges | None:
        """Where to draw it."""
        rest = self._place(self._on and self._on())
        if rest is None:
            return None
        if self._from is not None:
            self._steps.append(Step(self._from, springs(self._from), now))
            self._from = None
        at = tuple(rest[i] + sum(step.at(i, now) for step in self._steps) for i in range(4))
        return drop_shape(at, rest)

    def do_snapshot(self, snapshot: Gtk.Snapshot) -> None:
        clock = self.get_frame_clock()
        drop = self._drop(clock.get_frame_time() / 1e6) if self._flowing and clock else None
        if drop is None:
            Gtk.Overlay.do_snapshot(self, snapshot)
            return
        x, y, x2, y2 = drop
        place = Graphene.Rect().init(x, y, max(x2 - x, 1), max(y2 - y, 1))
        shape = Gsk.RoundedRect()
        shape.init_from_rect(
            place, 8 if isinstance(self.get_child(), Gtk.ListBox) else place.get_height() / 2
        )
        if self._told:
            snapshot.push_rounded_clip(shape)
            snapshot.append_color(self._ink.get_color(), place)
            snapshot.pop()
            Gtk.Overlay.do_snapshot(self, snapshot)
            return
        Gtk.Overlay.do_snapshot(self, snapshot)
        # The rows again inside the drop, all in the color that goes on ink.
        snapshot.push_rounded_clip(shape)
        snapshot.append_color(self._ink.get_color(), place)
        on = self._on_ink.get_color()
        only_alpha = Graphene.Matrix().init_from_float([0.0] * 15 + [1.0])
        snapshot.push_color_matrix(only_alpha, Graphene.Vec4().init(on.red, on.green, on.blue, 0))
        self._draw_rows(snapshot)
        snapshot.pop()
        snapshot.pop()

    def _draw_rows(self, snapshot: Gtk.Snapshot) -> None:
        """Without the background of what they're in: that would be all one color."""
        group = self.get_child()
        known, corner = group.compute_point(self, Graphene.Point())
        if not known:
            return
        snapshot.save()
        snapshot.translate(corner)
        child = group.get_first_child()
        while child is not None:
            if child.get_mapped():
                group.snapshot_child(child, snapshot)
            child = child.get_next_sibling()
        snapshot.restore()
