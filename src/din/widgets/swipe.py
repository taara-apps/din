# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Swiping sideways to the next or previous page, with two fingers on a touchpad or one on
the screen. One swipe turns one page, however long it is. (Adw.SwipeTracker can't be used
from Python: it never gets the places to stop at.)"""

from __future__ import annotations

from collections.abc import Callable

from gi.repository import Gdk, Gtk

DECIDE = 16  # pixels until it's a swipe or a scroll (more than starts a drag and drop)
SIDEWAYS = 1.5  # a swipe goes this much further sideways than up or down
TOUCHPAD = 100  # pixels that turn the page
SCREEN = 60
EDGE = 32  # pixels at the start of the page where a finger opens the sidebar (Adw's)
PAUSE_MS = 400  # a touchpad that doesn't say when the fingers were lifted


class Swipe:
    """One movement: is it a swipe, and when does it turn the page?"""

    def __init__(self, distance: float):
        self._distance = distance
        self.begin()

    def begin(self) -> None:
        self._x = self._y = 0.0
        self._scrolls = self._turned = False
        self.sideways = False

    def by(self, dx: float, dy: float) -> int:
        """Moved on by this much: 1 to turn to the next page now, -1 to the previous one,
        or 0."""
        return self.to(self._x + dx, self._y + dy)

    def to(self, x: float, y: float) -> int:
        """The same, from where it began."""
        self._x, self._y = x, y
        if self._scrolls or self._turned:
            return 0
        if not self.sideways:
            if max(abs(x), abs(y)) < DECIDE:
                return 0
            self.sideways = abs(x) >= SIDEWAYS * abs(y)
            self._scrolls = not self.sideways  # and stays one until the fingers are lifted
        if not self.sideways or abs(x) < self._distance:
            return 0
        self._turned = True
        return 1 if x > 0 else -1


def add_swipes(widget: Gtk.Widget, turn: Callable[[int], None]) -> None:
    """Swiping on widget calls turn(1) for the next page or turn(-1) for the previous one."""
    _add_touchpad(widget, turn)
    _add_screen(widget, turn)


def _add_touchpad(widget: Gtk.Widget, turn: Callable[[int], None]) -> None:
    swipe, last = Swipe(TOUCHPAD), [0]

    def on_scroll(controller: Gtk.EventControllerScroll, dx: float, dy: float) -> bool:
        if not _from_touchpad(controller):
            return Gdk.EVENT_PROPAGATE
        # Ctrl zooms; with a button held, something is being dragged.
        if controller.get_current_event_state() & (
            Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.BUTTON1_MASK
        ):
            return Gdk.EVENT_PROPAGATE
        now = controller.get_current_event_time()
        if now - last[0] > PAUSE_MS:
            swipe.begin()
        last[0] = now
        if direction := swipe.by(dx, dy):
            turn(direction)
        return swipe.sideways  # what's under it doesn't scroll too

    # Before the views, which scroll up and down.
    scroll = Gtk.EventControllerScroll(
        flags=Gtk.EventControllerScrollFlags.BOTH_AXES, propagation_phase=Gtk.PropagationPhase.CAPTURE
    )
    scroll.connect("scroll-begin", lambda _c: swipe.begin())
    scroll.connect("scroll", on_scroll)
    widget.add_controller(scroll)


def _from_touchpad(controller: Gtk.EventControllerScroll) -> bool:
    """A mouse wheel that also tilts scrolls sideways, but isn't swiping."""
    event = controller.get_current_event()
    device = event.get_device() if event else None
    return (
        device is not None
        and device.get_source() == Gdk.InputSource.TOUCHPAD
        and controller.get_unit() == Gdk.ScrollUnit.SURFACE
        and _is_on(controller.get_widget(), event)
    )


def _is_on(widget: Gtk.Widget, event: Gdk.Event) -> bool:
    """Not on a popover open over it."""
    native = widget.get_native()
    return native is not None and event.get_surface() == native.get_surface()


def _add_screen(widget: Gtk.Widget, turn: Callable[[int], None]) -> None:
    swipe = Swipe(SCREEN)

    def on_update(gesture: Gtk.GestureDrag, dx: float, dy: float) -> None:
        direction = swipe.to(-dx, -dy)  # the page follows the finger
        if swipe.sideways:
            gesture.set_state(Gtk.EventSequenceState.CLAIMED)  # letting go isn't a tap
        if direction:
            turn(direction)

    def on_begin(gesture: Gtk.GestureDrag, x: float, _y: float) -> None:
        swipe.begin()
        page, event = gesture.get_widget(), gesture.get_current_event()
        if page.get_direction() == Gtk.TextDirection.RTL:
            x = page.get_width() - x
        if x <= EDGE or (event is not None and not _is_on(page, event)):
            gesture.set_state(Gtk.EventSequenceState.DENIED)

    # After the views: an event that was picked up is dragged, and the page stays.
    drag = Gtk.GestureDrag(touch_only=True)
    drag.connect("drag-begin", on_begin)
    drag.connect("drag-update", on_update)
    widget.add_controller(drag)
