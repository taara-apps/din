# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Movement: events that glide to where they are now, pages that turn, and smooth
scrolling. With reduced animation in the system's settings, everything just changes:
Adw's animations take care of that."""

from __future__ import annotations

import math
from collections.abc import Callable, Hashable, Iterable, Iterator

from gi.repository import Adw, Graphene, Gsk, Gtk

GLIDE_MS = 280
Box = tuple[float, float, float, float]


def _ease(widget: Gtk.Widget, ms: int, step: Callable[[float], None], done=None) -> Adw.TimedAnimation:
    """Run step(0…1), fast at first and slowing down."""
    animation = Adw.TimedAnimation.new(widget, 0, 1, ms, Adw.CallbackAnimationTarget.new(step))
    animation.set_easing(Adw.Easing.EASE_OUT_CUBIC)
    if done:
        animation.connect("done", lambda _a: done())
    return animation


def _between(a: Box, b: Box, t: float) -> Box:
    return tuple(p + (q - p) * t for p, q in zip(a, b, strict=True))


def _smaller(box: Box, scale: float) -> Box:
    x, y, w, h = box
    return x + w * (1 - scale) / 2, y + h * (1 - scale) / 2, w * scale, h * scale


def _same(a: Box, b: Box) -> bool:
    return all(abs(p - q) < 1.5 for p, q in zip(a, b, strict=True))


class Motion:
    """Where a canvas drew each event, so that after a change they glide from there, new
    ones grow in and deleted ones fade out. In each drawing: begin(), place() for every
    event, then leaving()."""

    def __init__(self, area: Gtk.Widget):
        self._area = area
        self._shown: dict[Hashable, tuple[Box, object]] = {}  # what's on screen
        self._from: dict[Hashable, tuple[Box, object]] = {}  # and was, when the change came
        self._drawing: dict[Hashable, tuple[Box, object]] = {}
        self._count: dict[Hashable, int] = {}
        self._came: dict[Hashable, Hashable] = {}  # an event's box now: which one it was before
        self._keys: frozenset = frozenset()  # of the events there are now
        self._page: Hashable = None
        self._events: frozenset = frozenset()
        self._t = 1.0
        self._animation = _ease(area, GLIDE_MS, self._step)

    def _step(self, t: float) -> None:
        self._t = t
        self._area.queue_draw()

    def change(self, page: Hashable, events: Iterable) -> None:
        """The events to show from now on. Another page doesn't glide: it's turned to."""
        events = list(events)
        now = frozenset((o.key, o.end) for o in events)
        same_page = page == self._page
        if same_page and now == self._events:
            return
        self._page, self._events, self._keys = page, now, frozenset(o.key for o in events)
        if same_page and self._shown and self._area.get_mapped():
            self._from, self._came = dict(self._shown), {}
            self._t = 0.0
            self._animation.play()
        elif self._t < 1:
            self._animation.skip()

    def _before(self, occ, n: int) -> tuple[Box, object] | None:
        """Where it was. Its key has its time: moved, it's the first one of the same
        event (or series) that isn't at its old time any more."""
        new = (occ.key, n)
        if new not in self._came:
            old = new if new in self._from else None
            if old is None:
                taken = set(self._came.values())
                for key in self._from:
                    if key[0][:2] == occ.key[:2] and key[0] not in self._keys and key not in taken:
                        old = key
                        break
            self._came[new] = old
        return self._from.get(self._came[new])

    def begin(self) -> None:
        self._drawing, self._count = {}, {}

    def place(self, occ, box: Box) -> tuple[Box, float]:
        """Where to draw it now, and how solid (0 to 1)."""
        n = self._count.get(occ.key, 0)  # an event over several days has several boxes
        self._count[occ.key] = n + 1
        target, opacity = box, 1.0
        if self._t < 1:
            before = self._before(occ, n)
            if before:
                box = _between(before[0], target, self._t)
            elif not any(_same(target, was) for was, _occ in self._from.values()):
                box, opacity = _smaller(target, 0.9 + 0.1 * self._t), self._t
        self._drawing[occ.key, n] = (box, occ)
        return box, opacity

    def lifted(self, occ, box: Box) -> None:
        """It's being dragged: that's where it stays when it's let go."""
        self._drawing[occ.key, 0] = (box, occ)

    def moving(self, box: Box, target: Box) -> bool:
        return self._t < 1 and not _same(box, target)

    def leaving(self) -> Iterator[tuple[object, Box, float]]:
        """What isn't there any more: (event, box, opacity) while it fades."""
        if self._t < 1:
            places = [box for box, _occ in self._drawing.values()]
            came = set(self._came.values())
            for key, (box, occ) in self._from.items():
                if key not in came and not any(_same(box, p) for p in places):
                    yield occ, _smaller(box, 1 - 0.08 * self._t), 1 - self._t
        self._shown = self._drawing


class Turner(Adw.Bin):
    """Holds the calendar views. After one shows another period, turn() slides the old
    page out and the new one in; switch() lets another view come forward."""

    __gtype_name__ = "DinTurner"

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.set_overflow(Gtk.Overflow.HIDDEN)
        self._drawn: Gsk.RenderNode | None = None  # what's on screen
        self._old: Gsk.RenderNode | None = None  # and was, before the page was turned
        self._direction = 0
        self._still = 0.0  # at the left, the hours stay where they are
        self._t = 1.0
        self._sliding = Adw.SpringAnimation.new(
            self, 0, 1, Adw.SpringParams.new(1, 1, 260), Adw.CallbackAnimationTarget.new(self._step)
        )
        self._sliding.set_epsilon(0.001)
        self._sliding.connect("done", lambda _a: self._finish())
        self._coming = _ease(self, 220, self._step, self._finish)

    def _step(self, t: float) -> None:
        self._t = t
        self.queue_draw()

    def _finish(self) -> None:
        self._old, self._t = None, 1.0
        self.queue_draw()

    def _keep_picture(self) -> bool:
        """Of what was drawn last, so the page may have changed already."""
        if self._drawn is None or not self.get_mapped():
            return False
        if not self.get_settings().get_property("gtk-enable-animations"):
            return False
        self._sliding.pause()
        self._coming.pause()
        self._old = self._drawn
        self._t = 0.0
        return True

    def turn(self, direction: int, still: float = 0) -> None:
        if self._keep_picture():
            self._direction, self._still = direction, still
            self._sliding.set_value_from(0)
            self._sliding.play()

    def switch(self) -> None:
        if self._keep_picture():
            self._direction = 0
            self._coming.play()

    def do_snapshot(self, snapshot: Gtk.Snapshot) -> None:
        child, width, height = self.get_child(), self.get_width(), self.get_height()
        if child is None:
            return
        page = Gtk.Snapshot()
        self.snapshot_child(child, page)
        self._drawn = page.to_node()
        if self._drawn is None:
            return
        if self._old is None:
            snapshot.append_node(self._drawn)
            return
        if not self._direction:
            snapshot.push_opacity(1 - self._t)
            snapshot.append_node(self._old)
            snapshot.pop()
            snapshot.push_opacity(self._t)
            self._draw_new(snapshot, 0.985 + 0.015 * self._t, width, height)
            snapshot.pop()
            return
        still = self._still
        if still:
            snapshot.push_clip(Graphene.Rect().init(0, 0, still, height))
            snapshot.append_node(self._drawn)
            snapshot.pop()
        snapshot.push_clip(Graphene.Rect().init(still, 0, width - still, height))
        across = self._direction * (width - still)
        for shift, node in ((-across * self._t, self._old), (across * (1 - self._t), self._drawn)):
            snapshot.save()
            snapshot.translate(Graphene.Point().init(math.floor(shift), 0))
            # Its own part only: the hours at its left would show over the other page.
            snapshot.push_clip(Graphene.Rect().init(still, 0, width - still, height))
            snapshot.append_node(node)
            snapshot.pop()
            snapshot.restore()
        snapshot.pop()

    def _draw_new(self, snapshot, scale: float, width: int, height: int) -> None:
        snapshot.save()
        snapshot.translate(Graphene.Point().init(width / 2, height / 2))
        snapshot.scale(scale, scale)
        snapshot.translate(Graphene.Point().init(-width / 2, -height / 2))
        snapshot.append_node(self._drawn)
        snapshot.restore()


def heading_to(widget: Gtk.Widget, adjustment: Gtk.Adjustment) -> float:
    """Where a smooth scroll will end, or where it is."""
    running = getattr(widget, "_din_glide", None)
    if running and running.get_state() == Adw.AnimationState.PLAYING:
        return widget._din_glide_end
    return adjustment.get_value()


def glide_to(widget: Gtk.Widget, adjustment: Gtk.Adjustment, value: float) -> None:
    """Scroll there smoothly. Scrolling again meanwhile takes over."""
    if running := getattr(widget, "_din_glide", None):
        running.pause()
    start = adjustment.get_value()
    value = max(adjustment.get_lower(), min(value, adjustment.get_upper() - adjustment.get_page_size()))
    last = [start]
    widget._din_glide_end = value

    def step(t: float) -> None:
        if abs(adjustment.get_value() - last[0]) > 2:  # moved by hand
            widget._din_glide.pause()
            return
        adjustment.set_value(start + (value - start) * t)
        last[0] = adjustment.get_value()

    widget._din_glide = _ease(widget, 320, step)
    widget._din_glide.play()


def ease_by(widget: Gtk.Widget, factor: float, apply: Callable[[float], None], ms: int = 200) -> None:
    """Multiply something by factor, a little in each frame (zooming with the keyboard)."""
    done = [1.0]

    def step(t: float) -> None:
        now = factor**t
        apply(now / done[0])
        done[0] = now

    widget._din_ease = _ease(widget, ms, step)
    widget._din_ease.play()
