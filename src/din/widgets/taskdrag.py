# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Picking up a task, in the sidebar or a view, to drop it on the calendar."""

from __future__ import annotations

from collections.abc import Callable

from gi.repository import Gdk, GObject, Gtk

from ..model.models import Task

HOTSPOT = -14  # the card hangs a little below and beside the pointer


class Dragged(GObject.Object):
    """The task being dragged."""

    __gtype_name__ = "DinDraggedTask"

    def __init__(self, task: Task):
        super().__init__()
        self.task = task


def drag_source(task_at: Callable[[float, float], Task | None]) -> Gtk.DragSource:
    """task_at: the task at a point of the widget it's added to, if one can be picked up."""
    source = Gtk.DragSource(actions=Gdk.DragAction.COPY)
    picked: list[Task] = []

    def prepare(_source, x, y) -> Gdk.ContentProvider | None:
        picked[:] = [task] if (task := task_at(x, y)) else []
        return Gdk.ContentProvider.new_for_value(Dragged(task)) if task else None

    def begin(_source, drag) -> None:
        card = Gtk.Box(spacing=8, css_classes=["task-card"])
        card.append(Gtk.Image(icon_name="task-due-symbolic"))
        card.append(Gtk.Label(label=picked[0].title, ellipsize=3, max_width_chars=28))
        Gtk.DragIcon.get_for_drag(drag).set_child(card)
        drag.set_hotspot(HOTSPOT, HOTSPOT)

    source.connect("prepare", prepare)
    source.connect("drag-begin", begin)
    return source


def show_icon(drop: Gdk.Drop | None, shown: bool) -> None:
    """Over the calendar, the view shows where the task goes instead of the card."""
    drag = drop.get_drag() if drop else None
    card = Gtk.DragIcon.get_for_drag(drag).get_child() if drag else None
    if card:
        card.set_opacity(1 if shown else 0)
