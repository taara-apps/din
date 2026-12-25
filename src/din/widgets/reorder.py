# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""A list reordered by dragging, as Raag's queue and playlists are: the row you hold
lifts off as a tilted card that follows the pointer, a line shows where it will land,
and letting go glides it there. Alt+↑ and Alt+↓ move the focused row."""

from __future__ import annotations

from bisect import bisect_left
from collections.abc import Callable
from dataclasses import dataclass

from gi.repository import Adw, Gdk, GLib, Graphene, Gsk, Gtk

from ..i18n import _
from .letgo import weakly

THRESHOLD = 6  # px the pointer moves before a press becomes a drag
EDGE = 56  # px from the top or bottom where holding a row scrolls the page
SCROLL = 14  # px a frame, at the very edge
TILT = 2.0  # degrees the held card rests at
LIFT = 1.03  # and how much bigger it gets
GLIDE_MS, SLIDE_MS = 180, 160
LINE = 8  # px: the drop line's box (its dot; the line itself is 2 px)
GRIP = 48  # px at the start of a row: where a finger drags it, so it still scrolls elsewhere


def nearest(tops: list[float], y: float) -> int:
    """The place in tops (top to bottom) nearest to y."""
    after = bisect_left(tops, y)
    if after == 0:
        return 0
    if after == len(tops) or y - tops[after - 1] <= tops[after] - y:
        return after - 1
    return after


@dataclass
class _Held:
    """A row being dragged."""

    start: int
    to: int
    tops: list[float]  # of each movable row, in the list
    x: float
    w: float
    h: float
    grab: float  # where in the row it was taken
    y: float  # the pointer, in the list
    card: Gtk.Picture | None = None
    line: Gtk.Box | None = None
    tick: int = 0
    angle: float = 0.0
    scale: float = 1.0
    speed: float = 0.0


class ReorderList(Gtk.Overlay):
    """on_move(from, to) is called once a row has landed; it should call set_rows()."""

    def __init__(self, on_move: Callable[[int, int], None]):
        super().__init__()
        self._on_move = on_move
        self.list = Gtk.ListBox(css_classes=["boxed-list"], selection_mode=Gtk.SelectionMode.NONE)
        self.set_child(self.list)
        self._layer = Gtk.Fixed(can_target=False, can_focus=False)
        self.add_overlay(self._layer)
        self.set_measure_overlay(self._layer, False)
        self._rows: list[Gtk.ListBoxRow] = []
        self._held: _Held | None = None
        self._sliding = False
        self._css = Gtk.CssProvider()  # moves two rows past each other, for Alt+↑ and Alt+↓
        display = Gdk.Display.get_default()
        self.connect(
            "realize",
            lambda _w: Gtk.StyleContext.add_provider_for_display(
                display, self._css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION + 1
            ),
        )
        self.connect("unrealize", lambda _w: Gtk.StyleContext.remove_provider_for_display(display, self._css))

    def let_go(self) -> None:
        """Done with: the callback keeps its page (see letgo.py)."""
        self._on_move = lambda _start, _to: None

    def set_rows(self, rows: list[Gtk.ListBoxRow], movable: int) -> None:
        """Show rows; the first few (movable) can change places."""
        self._drop(False, glide=False)
        self.list.remove_all()
        self._rows = rows[:movable]
        for i, row in enumerate(rows):
            self.list.append(row)
            if i < movable:
                self._make_movable(row, i)

    # -- the pointer --------------------------------------------------------------

    def _make_movable(self, row: Gtk.ListBoxRow, index: int) -> None:
        drag = Gtk.GestureDrag(button=Gdk.BUTTON_PRIMARY)
        drag.connect("drag-begin", self._on_begin, index)
        drag.connect("drag-update", self._on_update)
        drag.connect("drag-end", lambda *_args: self._drop(True))
        drag.connect("cancel", lambda *_args: self._drop(False))
        row.add_controller(drag)
        keys = Gtk.ShortcutController()
        slide = weakly(self._slide)  # shortcuts would keep the list alive (see letgo.py)
        for accel, step in (("<Alt>Up", -1), ("<Alt>Down", 1), ("<Alt>KP_Up", -1), ("<Alt>KP_Down", 1)):
            action = Gtk.CallbackAction.new(lambda *_args, by=step: slide(index, index + by) or True)
            keys.add_shortcut(Gtk.Shortcut.new(Gtk.ShortcutTrigger.parse_string(accel), action))
        row.add_controller(keys)

    def _on_begin(self, gesture: Gtk.GestureDrag, x: float, y: float, index: int) -> None:
        device = gesture.get_device()
        if device and device.get_source() == Gdk.InputSource.TOUCHSCREEN and x > GRIP:
            gesture.set_state(Gtk.EventSequenceState.DENIED)
            return
        self.begin(index, y)

    def begin(self, index: int, y: float) -> None:
        self._drop(False, glide=False)
        boxes = [row.compute_bounds(self)[1] for row in self._rows]
        box = boxes[index]
        self._held = _Held(
            start=index,
            to=index,
            tops=[b.get_y() for b in boxes],
            x=box.get_x(),
            w=box.get_width(),
            h=box.get_height(),
            grab=y,
            y=box.get_y() + y,
        )

    def _on_update(self, gesture: Gtk.GestureDrag, _dx: float, dy: float) -> None:
        held = self._held
        if held is None or (held.card is None and abs(dy) < THRESHOLD):
            return
        if held.card is None:  # ours now: no click on the row, and no scrolling the page
            gesture.set_state(Gtk.EventSequenceState.CLAIMED)
        self.drag_to(held.tops[held.start] + held.grab + dy)

    def drag_to(self, y: float) -> None:
        """The pointer is at y, in the list."""
        held = self._held
        if held.card is None:
            self._lift(held)
        held.speed = held.speed * 0.5 + (y - held.y)  # a quick move leans the card into it
        held.y = y
        self._place(held)

    # -- the card -----------------------------------------------------------------

    def _lift(self, held: _Held) -> None:
        """The row's place stays, faded, and a picture of it floats."""
        row = self._rows[held.start]
        held.card = Gtk.Picture(
            paintable=Gtk.WidgetPaintable.new(row).get_current_image(),
            can_shrink=False,
            content_fit=Gtk.ContentFit.FILL,
            css_classes=["reorder-card"],
        )
        held.card.set_size_request(int(held.w), int(held.h))
        held.line = Gtk.Box(css_classes=["drop-line"], visible=False)
        held.line.append(Gtk.Box(css_classes=["start"], valign=Gtk.Align.CENTER))
        held.line.append(Gtk.Box(css_classes=["line"], hexpand=True, valign=Gtk.Align.CENTER))
        held.line.set_size_request(max(8, int(held.w) - 16), LINE)
        self._layer.put(held.card, 0, 0)
        self._layer.put(held.line, 0, 0)  # over the card, or it would hide the line
        row.add_css_class("lifted")
        self.set_cursor_from_name("grabbing")
        held.tick = self.add_tick_callback(lambda *_args: self._on_frame())

    def _on_frame(self) -> bool:
        held = self._held
        if held is None:
            return GLib.SOURCE_REMOVE
        held.speed *= 0.8
        if self.get_settings().get_property("gtk-enable-animations"):
            tilt = TILT + max(-2.5, min(2.5, held.speed * 0.25))
            held.angle += (tilt - held.angle) * 0.25
            held.scale += (LIFT - held.scale) * 0.3
        scroller = self.get_ancestor(Gtk.ScrolledWindow)
        if scroller is not None:
            ok, point = self.compute_point(scroller, Graphene.Point().init(0, held.y))
            height = scroller.get_height()
            over = min(0, point.y - EDGE) or max(0, point.y - (height - EDGE)) if ok else 0
            if over:
                adj = scroller.get_vadjustment()
                before = adj.get_value()
                adj.set_value(before + max(-1, min(1, over / EDGE)) * SCROLL)
                held.y += adj.get_value() - before  # the pointer stayed; the list moved under it
        self._place(held)
        return GLib.SOURCE_CONTINUE

    def _place(self, held: _Held) -> None:
        top = held.y - held.grab
        held.to = nearest(held.tops, top)
        self._put_card(held, top, held.angle, held.scale)
        held.line.set_visible(held.to != held.start)
        edge = held.tops[held.to] + (held.h if held.to > held.start else 0)
        self._layer.move(held.line, held.x + 8, edge - LINE / 2)

    def _put_card(self, held: _Held, y: float, angle: float, scale: float) -> None:
        """At y, turned about its middle."""
        cx, cy = held.w / 2, held.h / 2
        place = Gsk.Transform.new().translate(Graphene.Point().init(held.x + cx, y + cy))
        place = place.rotate(angle).scale(scale, scale).translate(Graphene.Point().init(-cx, -cy))
        self._layer.set_child_transform(held.card, place)

    # -- letting go ---------------------------------------------------------------

    def _drop(self, move: bool, glide: bool = True) -> None:
        held, self._held = self._held, None
        if held is None or held.card is None:
            return
        self.remove_tick_callback(held.tick)
        self.set_cursor(None)
        self._layer.remove(held.line)
        to = held.to if move else held.start
        if not glide:
            self._rest(held)
            return
        top, land = held.y - held.grab, held.tops[to]

        def step(t: float) -> None:
            self._put_card(
                held, top + (land - top) * t, held.angle * (1 - t), held.scale + (1 - held.scale) * t
            )

        def landed(_animation) -> None:
            if to != held.start:
                self._move(held.start, to)
            self._rest(held)

        self._animate(GLIDE_MS, step, landed)

    def _rest(self, held: _Held) -> None:
        for row in self._rows:
            row.remove_css_class("lifted")
        if held.card.get_parent() is self._layer:
            self._layer.remove(held.card)

    def _animate(self, ms: int, step: Callable[[float], None], done: Callable) -> None:
        # At once when animations are turned off. A finished animation stays around, so it
        # mustn't keep what it called, which would keep the rows and this list.
        calls = [step, done]

        def ended(animation) -> None:
            _step, finish = calls
            calls.clear()
            finish(animation)

        self._animation = Adw.TimedAnimation.new(
            self, 0, 1, ms, Adw.CallbackAnimationTarget.new(lambda t: calls and calls[0](t))
        )
        self._animation.set_easing(Adw.Easing.EASE_OUT_CUBIC)
        self._animation.connect("done", ended)
        self._animation.play()

    def _move(self, start: int, to: int) -> None:
        self.announce(
            _("Moved to {n} of {total}").format(n=to + 1, total=len(self._rows)),
            Gtk.AccessibleAnnouncementPriority.MEDIUM,
        )
        self._on_move(start, to)

    # -- the keyboard -------------------------------------------------------------

    def _slide(self, start: int, to: int) -> None:
        """Alt+↑ or Alt+↓: the row and its neighbor trade places."""
        if self._sliding or self._held or not 0 <= to < len(self._rows):
            return
        self._sliding = True
        moving, other = self._rows[start], self._rows[to]
        way = 1 if to > start else -1
        by, back = way * other.get_height(), -way * moving.get_height()
        moving.add_css_class("key-moving")
        other.add_css_class("key-making-room")

        def step(t: float) -> None:
            self._css.load_from_string(
                f"row.key-moving {{ transform: translateY({by * t:.1f}px); }}"
                f"row.key-making-room {{ transform: translateY({back * t:.1f}px); }}"
            )

        def done(_animation) -> None:
            self._sliding = False
            moving.remove_css_class("key-moving")
            other.remove_css_class("key-making-room")
            self._css.load_from_string("")
            self._move(start, to)

        self._animate(SLIDE_MS, step, done)
