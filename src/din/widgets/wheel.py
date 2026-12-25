# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""A wheel of values: turn it by scrolling, dragging or with the arrow keys, or type."""

from __future__ import annotations

from collections.abc import Callable

from gi.repository import Adw, Gdk, GLib, Graphene, Gtk, Pango

from .letgo import weakly

ROW = 34  # pixels from one value to the next
ROWS = 5  # in view
COAST_S = 0.13  # how far a flick carries: its speed for this long
TYPING_MS = 900  # digits closer together than this make one number


class Wheel(Gtk.Widget):
    __gtype_name__ = "DinWheel"

    def __init__(
        self,
        name: str,
        values: list[int],
        text: Callable[[int], str],
        on_change: Callable[[], None],
        wrap: bool = True,
        accept: Callable[[int], bool] = lambda _n: False,
    ):
        """name: what it sets, for screen readers. wrap: after the last value comes the
        first. accept: numbers that can be typed although the wheel doesn't list them."""
        super().__init__(focusable=True, overflow=Gtk.Overflow.HIDDEN, css_classes=["wheel"])
        self._values, self._text, self._on_change = list(values), text, on_change
        self._wrap, self._accept = wrap, accept
        self._target = 0  # the row chosen, of an endless list when it wraps
        self._at = 0.0  # the row in the middle right now
        self._typed, self._typing = "", 0
        self._scrolled = 0.0
        self.update_property([Gtk.AccessibleProperty.LABEL], [name])
        self._turning = Adw.SpringAnimation.new(
            self,
            0,
            0,
            Adw.SpringParams.new(1, 1, 420),
            Adw.CallbackAnimationTarget.new(weakly(self._turned)),
        )
        self._turning.set_epsilon(0.002)

        scroll = Gtk.EventControllerScroll(flags=Gtk.EventControllerScrollFlags.VERTICAL)
        scroll.connect("scroll", self._on_scroll)
        scroll.connect("scroll-end", lambda _c: self._go(round(self._at)))
        self.add_controller(scroll)
        drag = Gtk.GestureDrag()
        drag.connect("drag-begin", self._drag_begin)
        drag.connect("drag-update", self._drag_update)
        drag.connect("drag-end", self._drag_end)
        self.add_controller(drag)
        swipe = Gtk.GestureSwipe()
        swipe.connect("swipe", self._on_swipe)
        self.add_controller(swipe)
        swipe.group(drag)
        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", self._on_key)
        self.add_controller(keys)
        self._drag_from, self._speed = 0.0, 0.0
        self._tell()

    # -- the value ----------------------------------------------------------------

    def get_value(self) -> int:
        return self._values[self._target % len(self._values)]

    def set_value(self, value: int) -> None:
        """Without calling on_change, and without turning."""
        self._turning.pause()
        self._target = self._row_of(value)
        self._turned(self._target)
        self._tell()

    def _row_of(self, value: int) -> int:
        if value not in self._values:
            self._values = sorted([*self._values, value])
        return self._values.index(value)

    def _tell(self) -> None:
        self.update_property([Gtk.AccessibleProperty.VALUE_TEXT], [self._text(self.get_value())])

    def _go(self, row: int) -> None:
        """Turn to a row, and choose it."""
        if not self._wrap:
            row = max(0, min(row, len(self._values) - 1))
        changed = row != self._target
        self._target = row
        self._turning.set_value_from(self._at)
        self._turning.set_value_to(row)
        self._turning.play()
        if changed:
            self._tell()
            self._on_change()

    def let_go(self) -> None:
        """Done with: the callback keeps its button (see letgo.py)."""
        self._on_change = lambda: None

    def _turned(self, at: float) -> None:
        self._at = at
        self.queue_draw()

    # -- turning it ---------------------------------------------------------------

    def _on_scroll(self, controller, _dx: float, dy: float) -> bool:
        if controller.get_unit() == Gdk.ScrollUnit.WHEEL:
            self._scrolled += dy
            if steps := int(self._scrolled):
                self._scrolled -= steps
                self._go(self._target + steps)
        else:  # a touchpad: follows the fingers, and settles at the end
            self._turning.pause()
            self._turned(self._within(self._at + dy / ROW))
        return True

    def _within(self, at: float) -> float:
        """Past the ends it only gives a little."""
        last = len(self._values) - 1
        if self._wrap or 0 <= at <= last:
            return at
        return at / 3 if at < 0 else last + (at - last) / 3

    def _drag_begin(self, _gesture, _x, _y) -> None:
        self.grab_focus()
        self._turning.pause()
        self._drag_from, self._speed = self._at, 0.0

    def _drag_update(self, _gesture, _dx: float, dy: float) -> None:
        self._turned(self._within(self._drag_from - dy / ROW))

    def _on_swipe(self, _gesture, _vx: float, vy: float) -> None:
        self._speed = vy

    def _drag_end(self, gesture, dx: float, dy: float) -> None:
        if abs(dy) < 4 and abs(dx) < 4:  # a click: the value under it
            _ok, _x, y = gesture.get_start_point()
            self._go(round(self._at + (y - self.get_height() / 2) / ROW))
            return
        GLib.idle_add(self._coast)  # the swipe may be told after this

    def _coast(self) -> bool:
        self._go(round(self._at - self._speed * COAST_S / ROW))
        return GLib.SOURCE_REMOVE

    def _on_key(self, _controller, keyval: int, _code, state: Gdk.ModifierType) -> bool:
        if state & (Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.ALT_MASK):
            return False
        steps = {
            Gdk.KEY_Up: -1,
            Gdk.KEY_KP_Up: -1,
            Gdk.KEY_Down: 1,
            Gdk.KEY_KP_Down: 1,
            Gdk.KEY_Page_Up: -3,
            Gdk.KEY_Page_Down: 3,
        }
        if step := steps.get(keyval):
            self._go(self._target + step)
            return True
        character = chr(Gdk.keyval_to_unicode(keyval) or 0)
        return self._type(character) if character.isalnum() else False

    def _type(self, character: str) -> bool:
        """Digits make a number; a letter goes to the value that starts with it."""
        if not character.isdigit():
            for i, value in enumerate(self._values):
                if self._text(value).casefold().startswith(character.casefold()):
                    self._go(i)
                    return True
            return False
        if self._typing:
            GLib.source_remove(self._typing)
        self._typing = GLib.timeout_add(TYPING_MS, self._stop_typing)
        for typed in (self._typed + character, character):  # "4", then "47"; or a new number
            if int(typed) in self._values or self._accept(int(typed)):
                self._typed = typed
                before = self.get_value()
                row = self._row_of(int(typed))
                self._target = self._values.index(before) if before in self._values else 0
                self._at = float(self._target)
                self._go(row)
                return True
        self._typed = character
        return True

    def _stop_typing(self) -> bool:
        self._typed, self._typing = "", 0
        return GLib.SOURCE_REMOVE

    # -- drawing ------------------------------------------------------------------

    def do_get_request_mode(self) -> Gtk.SizeRequestMode:
        return Gtk.SizeRequestMode.CONSTANT_SIZE

    def do_measure(self, orientation: Gtk.Orientation, _for_size: int):
        if orientation == Gtk.Orientation.VERTICAL:
            return ROW * 3, ROW * ROWS, -1, -1
        widest = max(self._layout(value, True).get_pixel_size()[0] for value in self._values)
        return widest + 16, max(52, widest + 24), -1, -1

    def _layout(self, value: int, chosen: bool) -> Pango.Layout:
        layout = self.create_pango_layout(self._text(value))
        font = self.get_pango_context().get_font_description().copy()
        if chosen:
            font.set_weight(Pango.Weight.SEMIBOLD)
            font.set_size(round(font.get_size() * 1.2))
        layout.set_font_description(font)
        return layout

    def do_snapshot(self, snapshot: Gtk.Snapshot) -> None:
        width, height = self.get_width(), self.get_height()
        first = int(self._at) - ROWS // 2 - 1
        for row in range(first, first + ROWS + 3):
            if not self._wrap and not 0 <= row < len(self._values):
                continue
            away = abs(row - self._at)
            layout = self._layout(self._values[row % len(self._values)], away < 0.5)
            w, h = layout.get_pixel_size()
            color = self.get_color()
            color.alpha *= max(0.0, 1 - 0.3 * away) if away >= 0.5 else 1
            snapshot.save()
            x, y = (width - w) / 2, height / 2 + (row - self._at) * ROW - h / 2
            snapshot.translate(Graphene.Point().init(x, y))
            snapshot.append_layout(layout, color)
            snapshot.restore()


Wheel.set_accessible_role(Gtk.AccessibleRole.SPIN_BUTTON)
