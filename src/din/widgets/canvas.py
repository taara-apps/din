# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Base drawing area with the pointer and keyboard handling every calendar view needs."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from datetime import datetime, time, timedelta
from typing import TYPE_CHECKING

from gi.repository import Gdk, GLib, Gtk

from ..layout import DRAG_THRESHOLD, DragState
from ..model.models import Occurrence, TaskMark
from .draw import Palette, fill_rect, on_task_box, stroke_rect
from .motion import Motion
from .taskdrag import Dragged, drag_source, show_icon

CONTROL, SHIFT, ALT = (
    Gdk.ModifierType.CONTROL_MASK,
    Gdk.ModifierType.SHIFT_MASK,
    Gdk.ModifierType.ALT_MASK,
)
MODIFIER_KEYS = {
    Gdk.KEY_Control_L: CONTROL,
    Gdk.KEY_Control_R: CONTROL,
    Gdk.KEY_Shift_L: SHIFT,
    Gdk.KEY_Shift_R: SHIFT,
    Gdk.KEY_Alt_L: ALT,
    Gdk.KEY_Alt_R: ALT,
}
ARROWS = {
    Gdk.KEY_Left: "left",
    Gdk.KEY_Right: "right",
    Gdk.KEY_Up: "up",
    Gdk.KEY_Down: "down",
    Gdk.KEY_KP_Left: "left",
    Gdk.KEY_KP_Right: "right",
    Gdk.KEY_KP_Up: "up",
    Gdk.KEY_KP_Down: "down",
}
TOUCH_REACH = 16  # px around a round handle that a finger still takes hold of
NUDGE_WAIT_MS = 600  # after the last arrow key, events moved with them are saved

Groups = Iterable[tuple[str, tuple[float, float, float, float], Iterable[str]]]

if TYPE_CHECKING:
    from ..window import Window


def keep_scroll_on_focus(scroller: Gtk.ScrolledWindow) -> None:
    """GTK scrolls to whatever gets the keyboard's focus. A canvas is one widget, taller
    than what's visible, so clicking an event would jump to the canvas's top (and leave
    the event's menu where the event was). Views scroll to what's chosen in reveal()."""
    viewport = scroller.get_child()
    if isinstance(viewport, Gtk.Viewport):
        viewport.set_scroll_to_focus(False)


class Canvas(Gtk.Overlay):
    """A custom-drawn calendar surface.

    Routes clicks, double-clicks, context clicks, drags and keys to on_* methods.
    Dragging events works alike in all of them: the whole selection comes along, Alt
    (or Ctrl, once it has begun) copies, Shift keeps the day or the time, Alt at an
    edge moves both ends, and Escape stops it. Ctrl+drag, or Shift+drag from an empty
    place, selects what's in a box.
    With a finger, a tap picks an event up and another tap opens it; holding one adds it
    to those picked up. A finger drags only what's picked up: anywhere else it scrolls.
    What's drawn is invisible to screen readers, so views also describe it with
    set_accessible_items(): an invisible, non-interactive layer of widgets on
    top that screen readers can read (days as lists, events as list items).
    """

    def __init__(self, host: Window, accessible_name: str):
        super().__init__(css_classes=["calendar-canvas"])
        self.host = host
        self.area = Gtk.DrawingArea(hexpand=True, vexpand=True, can_target=False)
        self.area.set_draw_func(lambda _a, cr, w, h: self.draw(cr, w, h))
        self.set_child(self.area)
        self.motion = Motion(self.area)
        self._a11y_layer = Gtk.Fixed(can_target=False, can_focus=False)
        self.add_overlay(self._a11y_layer)
        self.set_measure_overlay(self._a11y_layer, False)
        self._a11y_items = None
        self._a11y_lists: list[Gtk.Box] = []  # the widgets for them
        self._a11y_describe: Callable[[], Groups] | None = None
        self._a11y_waiting = 0  # the idle callback that will ask it
        self.set_focusable(True)
        self.set_hexpand(True)
        self.set_vexpand(True)
        self.update_property([Gtk.AccessibleProperty.LABEL], [accessible_name])
        self._origin = (0.0, 0.0)
        # How the current click selects: "replace", "extend" (Ctrl/Shift held) or
        # "context" (right-click keeps a selection it lands in).
        self.press_mode = "replace"
        self._hits = Hits()
        self._move: DragState | None = None  # events being moved, copied or resized
        self._drag_offset: tuple[float, float] | None = None  # while dragging
        self._held = Gdk.ModifierType(0)  # the modifier keys held while dragging
        self._drag_shown: tuple | None = None  # what drag_moved() drew last
        self._stopped = False  # this drag was stopped with Escape
        self._box: tuple[float, float, float, float] | None = None  # selecting in a box
        self._box_from: list[Occurrence] | None = None  # and what was selected before it
        self._later: str | None = None  # a click that only selects if it isn't a drag
        self._nudge = 0  # the timer that saves what the arrow keys moved
        self._touch = False  # the last press was a finger's
        self._long = False  # it was held: letting go isn't a tap

        click = Gtk.GestureClick(button=0)
        click.connect("pressed", self._on_pressed)
        click.connect("released", self._on_released)
        self._plain_click = False  # one primary click, no Ctrl or Shift: may open the event popover
        self._dragged = False
        self.add_controller(click)

        drag = Gtk.GestureDrag(button=Gdk.BUTTON_PRIMARY)
        drag.connect("drag-begin", self._on_drag_begin)
        drag.connect("drag-update", self._on_drag_update)
        drag.connect("drag-end", self._on_drag_end)
        self.add_controller(drag)
        drag.group(click)  # taking a finger's drag from the scrolling keeps its taps

        # Tasks: from here, from the sidebar, or onto another day.
        self.add_controller(drag_source(self._task_at))
        tasks = Gtk.DropTarget.new(Dragged, Gdk.DragAction.COPY)
        tasks.set_preload(True)  # its title shows in the view before it's let go
        tasks.connect("motion", self._on_task_over)
        tasks.connect("leave", lambda target: self._end_task_drag(target.get_current_drop()))
        tasks.connect("drop", self._on_task_dropped)
        self.add_controller(tasks)

        long_press = Gtk.GestureLongPress(touch_only=True)
        long_press.connect("pressed", self._on_long_press)
        self.add_controller(long_press)
        long_press.group(click)

        motion = Gtk.EventControllerMotion()
        motion.connect("motion", lambda _c, x, y: self.on_hover(x, y))
        self.add_controller(motion)

        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", lambda _c, keyval, _code, state: self._on_key(keyval, state))
        keys.connect("key-released", lambda _c, keyval, _code, _state: self._on_modifier(keyval, False))
        self.add_controller(keys)

        focus = Gtk.EventControllerFocus()
        focus.connect("enter", lambda *_args: self.queue_draw())
        focus.connect("leave", lambda *_args: self.queue_draw())
        self.add_controller(focus)

    # The drawing area does the drawing; these keep views written as if drawing directly.

    def queue_draw(self) -> None:
        self.area.queue_draw()

    def set_content_height(self, height: int) -> None:
        self.area.set_content_height(height)

    def set_accessible_items(self, describe: Callable[[], Groups]) -> None:
        """Describe what's drawn for screen readers, once it's on screen.

        describe returns [(label, (x, y, w, h), [item label, …])], e.g. a day and its
        events. It's called when Din has nothing more urgent to do: working out the texts
        takes about as long as drawing. So it must use what was drawn, not what's there by then.
        """
        self._a11y_describe = describe
        if not self._a11y_waiting:  # else the newest is described: nobody saw the others
            self._a11y_waiting = GLib.idle_add(self._update_accessible_items)

    def _update_accessible_items(self) -> bool:
        self._a11y_waiting, describe, self._a11y_describe = 0, self._a11y_describe, None
        groups = [(label, tuple(int(v) for v in box), tuple(items)) for label, box, items in describe()]
        if groups == self._a11y_items:
            return GLib.SOURCE_REMOVE
        known, self._a11y_items = self._a11y_items or [], groups
        layer = self._a11y_layer
        # Making widgets is slow: the ones there are say something else now, where it changed.
        for n, (label, (x, y, w, h), items) in enumerate(groups):
            was_label, was_box, was_items = known[n] if n < len(known) else (None, None, ())
            if n < len(self._a11y_lists):
                group = self._a11y_lists[n]
            else:
                group = Gtk.Box(
                    orientation=Gtk.Orientation.VERTICAL,
                    can_target=False,
                    accessible_role=Gtk.AccessibleRole.LIST,
                )
                layer.put(group, x, y)
                self._a11y_lists.append(group)
            if label != was_label:
                group.update_property([Gtk.AccessibleProperty.LABEL], [label])
            if (x, y, w, h) != was_box:
                group.set_size_request(max(w, 1), max(h, 1))
                layer.move(group, x, y)
            if items == was_items:
                continue
            item = group.get_first_child()
            for i, text in enumerate(items):
                if item is None:
                    item = Gtk.Box(can_target=False, accessible_role=Gtk.AccessibleRole.LIST_ITEM)
                    group.append(item)
                if i >= len(was_items) or text != was_items[i]:
                    item.update_property([Gtk.AccessibleProperty.LABEL], [text])
                item = item.get_next_sibling()
            while item is not None:
                item, extra = item.get_next_sibling(), item
                group.remove(extra)
        while len(self._a11y_lists) > len(groups):
            layer.remove(self._a11y_lists.pop())
        return GLib.SOURCE_REMOVE

    @property
    def theme(self):
        return self.host.theme

    def palette(self) -> Palette:
        """The colors for this frame (kept, so every event drawn in it reuses them)."""
        self.frame_palette = Palette(self, self.host.theme)
        return self.frame_palette

    def show_focus(self) -> bool:
        """Draw a focus ring? Only while focused via the keyboard."""
        root = self.get_root()
        return self.has_focus() and bool(root and root.get_focus_visible())

    # -- the pointer --------------------------------------------------------

    def occurrence_at(self, x: float, y: float) -> Occurrence | None:
        kind, payload, _box = self._hits.find(x, y, reverse=True)
        return _occurrence(payload) if kind == "occ" else None

    def _on_pressed(self, gesture, n_press, x, y):
        self.finish_nudge()
        self.grab_focus()
        extend = bool(gesture.get_current_event_state() & (CONTROL | SHIFT))
        self.press_mode = "extend" if extend else "replace"
        self._plain_click = n_press == 1 and not extend and gesture.get_current_button() == Gdk.BUTTON_PRIMARY
        self._dragged, self._later, self._long = False, None, False
        self._touch = gesture.get_current_sequence() is not None
        self.host.touched = self._touch
        if self._touch:
            return  # it may be about to scroll: decided on release
        if gesture.get_current_button() == Gdk.BUTTON_SECONDARY:
            self._context(x, y)
        elif n_press == 2:
            self.on_double(x, y)
        elif n_press == 1:
            occ, selected = self.occurrence_at(x, y), self.host.selection
            if extend or (occ and len(selected) > 1 and any(o.key == occ.key for o in selected)):
                # It may be the start of a drag of them all, or of a box: decided on release.
                self._later = self.press_mode
            else:
                self.on_press(x, y)

    def _on_released(self, _gesture, n_press, x, y):
        if self._touch:
            if not self._dragged and not self._long:
                self._on_tap(n_press, x, y)
            return
        later, self._later = self._later, None
        if later and not self._dragged:
            self.press_mode = later
            self.on_press(x, y)
        if self._plain_click and n_press == 1 and not self._dragged:
            self.on_click(x, y)
        self._plain_click = False

    def _on_tap(self, n_press: int, x: float, y: float) -> None:
        """A finger: picks an event up, then opens it. Elsewhere, like a click."""
        self.press_mode = "replace"
        occ = self.occurrence_at(x, y)
        if occ is None and n_press == 2:
            self.on_double(x, y)
        elif occ and not isinstance(occ, TaskMark):
            if [o.key for o in self.host.selection] == [occ.key]:
                self.on_click(x, y)
            else:
                self.on_press(x, y)
        else:
            self.on_press(x, y)
            self.on_click(x, y)

    def _on_long_press(self, gesture, x: float, y: float) -> None:
        """Holding an event adds it to those picked up, or takes it out again; it can be
        dragged right away. Holding an empty place opens the menu."""
        if self._dragged:
            return
        self._long = True
        occ = self.occurrence_at(x, y)
        if occ is None or isinstance(occ, TaskMark):
            self._stopped = True
            self._context(x, y)
            return
        picked = any(o.key == occ.key for o in self.host.selection)
        if not picked or len(self.host.selection) > 1:
            self.press_mode = "extend"
            self.on_press(x, y)
        self._move = None
        self._stopped = picked
        if not picked:
            gesture.set_state(Gtk.EventSequenceState.CLAIMED)
            self.on_drag_begin(*self._origin)

    def picked_at(self, x: float, y: float) -> bool:
        """Would a finger here take hold of a picked-up event?"""
        occ = self.occurrence_at(x, y)
        return occ is not None and any(o.key == occ.key for o in self.host.selection)

    def _context(self, x, y):
        self.press_mode = "context"
        self.on_press(x, y)
        self.host.show_context_menu(self, x, y)

    # -- dragging -----------------------------------------------------------

    def _on_drag_begin(self, gesture, x, y):
        self._origin = (x, y)
        self._stopped = False
        self._drag_shown = None
        self._read_modifiers(gesture)
        self._touch = gesture is not None and gesture.get_current_sequence() is not None
        if self._touch:
            if self.picked_at(x, y):
                gesture.set_state(Gtk.EventSequenceState.CLAIMED)  # not a scroll
                self.on_drag_begin(x, y)
            else:
                self._stopped = True
            return
        occ = self.occurrence_at(x, y)
        if self._held & CONTROL or (self._held & SHIFT and (occ is None or isinstance(occ, TaskMark))):
            self._box_from = list(self.host.selection)
        else:
            self.on_drag_begin(x, y)

    def _on_drag_update(self, gesture, dx, dy):
        self._read_modifiers(gesture)
        self._drag_to(dx, dy)

    def _drag_to(self, dx, dy):
        if abs(dx) + abs(dy) >= DRAG_THRESHOLD:
            self._dragged = True  # a drag, not a click: no popover
        if self._stopped:
            return
        self._drag_offset = (dx, dy)
        if self._dragged and self.host.selection_bar.get_visible():
            self.host.update_selection_bar()  # out of the way
        x, y = self._origin[0] + dx, self._origin[1] + dy
        if self._box_from is not None:
            if self._dragged:
                self._select_box(x, y)
                self.on_dragging()
            return
        m = self._move
        if m:
            if not m.active:
                if not m.update_active(dx, dy):
                    return
                self._pick_up(m)
            m.copy = m.mode == "move" and bool(self._held & (ALT | CONTROL))
            m.both = m.mode != "move" and bool(self._held & ALT)
        self.on_drag_update(x, y, dx, dy)
        if self._dragged:
            self.on_dragging()

    @property
    def dragging(self) -> bool:
        """Is something being dragged, or a box?"""
        return self._dragged and self._drag_offset is not None

    def _pick_up(self, m: DragState) -> None:
        """The whole selection comes along, if what was grabbed is part of it."""
        self._drag_shown = None
        if not any(o.key == m.occ.key for o in self.host.selection):
            self.host.select(m.occ, None)
        m.group = list(self.host.selection)
        if m.mode != "move":  # days for all-day events, times for the others
            m.group = [o for o in m.group if o.event.all_day == m.occ.event.all_day]

    def _on_drag_end(self, gesture, dx, dy):
        if self._stopped:
            self._stopped = False
            return
        self._read_modifiers(gesture)
        self._drag_to(dx, dy)
        self._drag_offset = None
        if self._box_from is not None:
            boxed = self._box is not None
            self._box = self._box_from = None
            self.queue_draw()
            if boxed:
                self.host.announce_selection()
            self.host.update_selection_bar()
            return
        self.on_drag_end(self._origin[0] + dx, self._origin[1] + dy)

    def drop(self) -> None:
        """Let go of the events being dragged: they go where they are shown."""
        m, self._move = self._move, None
        self.set_cursor_from_name(None)
        self.show_drag()
        self.host.update_selection_bar()
        if m and m.changed:
            self.host.apply_changes(
                m.changes(), copy=m.copy, all_day=None if m.crossed is None else not m.occ.is_banner,
                moved=m.mode == "move",
            )  # fmt: skip

    def cancel_drag(self) -> bool:
        """Escape: everything goes back to where it was. Was anything being dragged?"""
        dragging = self._drag_offset is not None and self._dragged
        if not dragging and not self._nudge:
            return False
        if self._nudge:
            GLib.source_remove(self._nudge)
            self._nudge = 0
        if self._box_from is not None:
            self.host.select_many(self._box_from)
        self._stopped = self._drag_offset is not None
        self._drag_offset = self._move = self._box = self._box_from = None
        self._drag_shown = None
        self.set_cursor_from_name(None)
        self.on_drag_stopped()
        self.show_drag()
        self.host.update_selection_bar()
        return True

    def _select_box(self, x: float, y: float) -> None:
        x0, y0 = self._origin
        x, y = max(0, min(x, self.get_width())), max(0, min(y, self.get_height()))
        self._box = (min(x0, x), min(y0, y), max(x0, x), max(y0, y))
        left, top, right, bottom = self._box
        picked = {o.key: o for o in self._box_from}
        for hx, hy, w, h, kind, payload in self._hits.items:
            if kind == "occ" and hx < right and hx + w > left and hy < bottom and hy + h > top:
                occ = _occurrence(payload)
                if not isinstance(occ, TaskMark):
                    picked.setdefault(occ.key, occ)
        if picked.keys() != {o.key for o in self.host.selection}:
            self.host.select_many(list(picked.values()))
        self.queue_draw()

    def draw_box(self, cr, pal: Palette) -> None:
        """What a box being dragged selects. Drawn under the events."""
        if self._box:
            x0, y0, x1, y1 = self._box
            fill_rect(cr, x0, y0, x1 - x0, y1 - y0, pal.accent_alpha(0.14))
            stroke_rect(cr, x0, y0, x1 - x0, y1 - y0, pal.accent_bg, 0, 1)

    def _read_modifiers(self, gesture) -> None:
        if gesture is not None:
            self._held = gesture.get_current_event_state() & (CONTROL | SHIFT | ALT)

    def _on_modifier(self, keyval: int, pressed: bool) -> bool:
        """Pressing or letting go of Alt, Ctrl or Shift counts at once, mid-drag."""
        flag = MODIFIER_KEYS.get(keyval)
        if flag and self._drag_offset is not None:
            self._held = self._held | flag if pressed else self._held & ~flag
            self._drag_to(*self._drag_offset)
        return False

    # -- dragging a task ------------------------------------------------------
    # It goes along the same way as a copy of an event: the view shows where it lands.

    def _task_at(self, x: float, y: float):
        occ = None if self._held & (CONTROL | SHIFT) else self.occurrence_at(x, y)
        return occ.task if isinstance(occ, TaskMark) and not occ.task.readonly else None

    def _on_task_over(self, target, x, y) -> Gdk.DragAction:
        dragged = target.get_value()
        if dragged is None:
            return Gdk.DragAction.COPY  # not read yet
        if self._move is None:
            grabbed = self.task_drag(dragged.task, x, y)
            if grabbed is None:
                return Gdk.DragAction(0)
            self._move, self._origin, self._stopped = grabbed, (0, 0), False
            self._box_from = None
        self._held = ALT
        self._drag_to(x, y)
        show_icon(target.get_current_drop(), False)
        return Gdk.DragAction.COPY

    def _end_task_drag(self, drop) -> DragState | None:
        self._drag_shown = None
        m, self._move = self._move, None
        self._drag_offset, self._dragged, self._held = None, False, Gdk.ModifierType(0)
        self.set_cursor_from_name(None)
        self.on_drag_stopped()
        self.show_drag()
        show_icon(drop, True)
        return m

    def _on_task_dropped(self, target, dragged, x, y) -> bool:
        self._on_task_over(target, x, y)
        m = self._end_task_drag(target.get_current_drop())
        if m is None:
            return False
        [(_occ, start, end)] = m.changes()
        if m.occ.event.all_day:
            self.host.move_task(dragged.task, start.date())
        else:
            self.host.set_aside(dragged.task, start, end)
        return True

    def task_drag(self, task, x, y) -> DragState | None:
        """A task comes in at (x, y): as what, and from where on it's dragged. On a day
        it's due then; views with hours set time aside for it."""
        day = self.day_at(x, y)
        if day is None:
            return None
        start = datetime.combine(day, time())
        occ = self.host.task_event(task, start, start + timedelta(days=1), all_day=True)
        return DragState(occ, self.day_anchor(x, day), group=[occ], active=True, copy=True, new=True)

    def drag_cursor(self) -> str:
        return "copy" if self._move and self._move.copy else "grabbing"

    # -- the keyboard -------------------------------------------------------

    def _on_key(self, keyval: int, state: Gdk.ModifierType) -> bool:
        if keyval in MODIFIER_KEYS:
            return self._on_modifier(keyval, True)
        if keyval == Gdk.KEY_Escape:
            return self.cancel_drag()
        if keyval in ARROWS and self.host.selection and not state & ALT:
            # Events are selected: the arrow keys move them, and with Ctrl resize them.
            return self._nudge_by(ARROWS[keyval], bool(state & CONTROL), bool(state & SHIFT))
        if state & (CONTROL | ALT):
            return False  # leave Ctrl/Alt shortcuts to the window
        if keyval == Gdk.KEY_Menu or (keyval == Gdk.KEY_F10 and state & SHIFT):
            # The keyboard's way to the context menu: at the selected event, if any.
            x, y = self._menu_point()
            self.press_mode = "context"
            self.host.show_context_menu(self, x, y)
            return True
        if keyval == Gdk.KEY_space:
            self.host.cycle_selection(-1 if state & SHIFT else 1)
            return True
        if keyval in ARROWS:
            self.on_move(ARROWS[keyval])
            return True
        return False

    def _nudge_by(self, direction: str, resize: bool, more: bool) -> bool:
        step = self.nudge_step(direction, resize, more)
        if step is None or self._drag_offset is not None:
            return False
        days, shift = step
        m, mode = self._move, "resize-end" if resize else "move"
        if m and m.mode != mode:
            self.finish_nudge()
            m = None
        if m is None:
            occ = self.host.selected
            if occ is None:
                return False  # just moved out of the days shown
            least = timedelta(minutes=self.host.config["snap-minutes"])
            m = DragState(occ, None, mode, list(self.host.selection), active=True, least=least)
            if not m.lifted:
                return False  # read-only
            self._move = m
        m.days += days
        m.shift += shift
        self.show_drag()
        if shift and hasattr(view := self.host.view(), "reveal"):
            view.reveal(m.previews()[0].start)
        if self._nudge:
            GLib.source_remove(self._nudge)
        self._nudge = GLib.timeout_add(NUDGE_WAIT_MS, self.finish_nudge)
        return True

    def finish_nudge(self) -> bool:
        """Save what the arrow keys moved: once, a moment after the last of them."""
        if self._nudge:
            GLib.source_remove(self._nudge)
            self._nudge = 0
            self.drop()
        return GLib.SOURCE_REMOVE

    def _menu_point(self) -> tuple[float, float]:
        """Where a menu opened from the keyboard points: the selected event's
        middle, or the middle of the view."""
        selected = {o.key for o in self.host.selection}
        for x, y, w, h, kind, payload in self._hits.items:
            if kind == "occ" and _occurrence(payload).key in selected:
                return x + w / 2, y + h / 2
        return self.get_width() / 2, self.get_height() / 2

    def open_occurrence(
        self, occ, x: float, box: tuple, position: Gtk.PositionType = Gtk.PositionType.RIGHT
    ) -> None:
        """A click on an event shows it; on a task, ticks it or opens it."""
        if not isinstance(occ, TaskMark):
            self.host.show_event(occ, self, box, position)
        elif on_task_box(x, box) and not occ.task.readonly:
            self.host.toggle_task(occ.task, True)
        else:
            self.host.edit_task(occ.task)

    # -- overridden by views ----------------------------------------------

    def day_at(self, x: float, y: float): ...

    def day_anchor(self, x: float, day):
        """Where a drag that begins on day counts from: see DragState.anchor."""
        return day

    def draw(self, cr, width, height): ...

    def on_press(self, x, y): ...

    def on_double(self, x, y): ...

    def on_click(self, x, y):
        """A plain click, released without dragging: views open the event popover."""

    def on_hover(self, x, y): ...

    def on_move(self, direction: str): ...

    def on_drag_begin(self, x, y): ...

    def on_drag_update(self, x, y, dx, dy): ...

    def on_drag_end(self, x, y): ...

    def on_dragging(self) -> None:
        """After each move of a drag, or of a box."""

    def on_drag_stopped(self) -> None:
        """Escape: forget anything of the drag that the base class doesn't know."""

    def show_drag(self) -> None:
        """What's being dragged changed: draw it."""
        self.queue_draw()

    def drag_moved(self, *where) -> None:
        """The pointer moved. Draw only if that changed where the events would land: the
        pointer moves many times within the same quarter of an hour, or the same day."""
        m = self._move
        now = (m.days, m.shift, m.crossed, m.copy, m.both, *where) if m else where
        if now != self._drag_shown:
            self._drag_shown = now
            self.show_drag()

    def nudge_step(self, direction: str, resize: bool, more: bool) -> tuple[int, timedelta] | None:
        """The days and time an arrow key moves the selected events by. resize: moves
        their end instead (Ctrl). more: further (Shift). None: the key does nothing."""
        return None


def _occurrence(payload) -> Occurrence:
    return payload[0] if isinstance(payload, tuple) else payload


class Hits:
    """Rectangles recorded while drawing, for hit-testing pointer events."""

    def __init__(self):
        self.items: list[tuple[float, float, float, float, str, object]] = []

    def clear(self):
        self.items.clear()

    def add(self, x, y, w, h, kind, payload):
        self.items.append((x, y, w, h, kind, payload))

    def find(self, px, py, kind=None, reverse=False):
        items = reversed(self.items) if reverse else self.items
        for x, y, w, h, k, payload in items:
            if (kind is None or k == kind) and x <= px < x + w and y <= py < y + h:
                return k, payload, (x, y, w, h)
        return None, None, None
