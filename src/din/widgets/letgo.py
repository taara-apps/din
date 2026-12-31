# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Letting go of dialogs and popovers once they're closed, so their memory is freed.

A signal handler that uses its dialog (nearly all of them do) keeps the dialog alive,
and the dialog keeps the handler: a circle that goes through GTK, where Python's
garbage collector can't see it. So the handlers are disconnected when a dialog has
closed, in one place (watch_dialogs), not in every dialog.

What this can't reach are callbacks that aren't signal handlers of a widget: ones a part
keeps in an attribute, actions, animations. A part that has those drops them itself, in a
method named let_go, or is given them through weakly().
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from weakref import WeakMethod

from gi.repository import Adw, GLib, GObject, Gtk


def let_go(widget: Gtk.Widget) -> None:
    """Disconnect the handlers of a widget that's done with, and of everything in it."""
    parts = list(_widgets(widget))
    if isinstance(widget, Adw.Dialog) and widget.get_child() and widget.get_child() not in parts:
        parts += _widgets(widget.get_child())  # not among its children once it's closed
    for part in parts:
        if hasattr(part, "let_go"):
            part.let_go()
    for part in parts:
        _disconnect(part)
        controllers = part.observe_controllers()
        for n in range(controllers.get_n_items()):
            _disconnect(controllers.get_item(n))
        if isinstance(part, Gtk.TextView):
            _disconnect(part.get_buffer())


def watch_dialogs(window: Adw.ApplicationWindow, freed: Callable[[], None] | None = None) -> None:
    """Let go of every dialog shown in window, once it's closed. freed() is called after that."""

    def shown(*_args) -> None:
        dialog = window.get_visible_dialog()
        if dialog is not None and not getattr(dialog, "watched", False):
            dialog.watched = True
            # Not "closed": that comes first, while the dialog is still sliding away.
            dialog.connect("notify::root", moved)

    def moved(dialog: Adw.Dialog, _pspec) -> None:
        if dialog.get_root() is None:
            GLib.idle_add(gone, dialog)

    def gone(dialog: Adw.Dialog) -> bool:
        if dialog.get_root() is None:  # not shown again meanwhile
            let_go(dialog)
            if freed is not None:
                freed()
        return GLib.SOURCE_REMOVE

    window.connect("notify::visible-dialog", shown)


def weakly(method: Callable) -> Callable:
    """A method to call back that doesn't keep its object alive. Once the object is
    gone, it does nothing."""
    ref = WeakMethod(method)

    def call(*args):
        if (target := ref()) is not None:
            return target(*args)
        return None

    return call


def _widgets(widget: Gtk.Widget) -> Iterator[Gtk.Widget]:
    yield widget
    child = widget.get_first_child()
    while child is not None:
        yield from _widgets(child)
        child = child.get_next_sibling()


def _disconnect(thing: GObject.Object) -> None:
    for handler in vars(thing).pop("din_handlers", ()):
        if thing.handler_is_connected(handler):
            thing.disconnect(handler)


def _remember_handlers(kind: type[GObject.Object]) -> None:
    """Have things of this kind know the handlers that Din connected to them. GTK and
    libadwaita have handlers of their own on them, which must stay: a row that lost its
    own doesn't notice that its list is gone, and crashes later."""
    connect = kind.connect

    def remembering(self, signal: str, *args) -> int:
        handler = connect(self, signal, *args)
        vars(self).setdefault("din_handlers", []).append(handler)
        return handler

    kind.connect = remembering


for _kind in (Gtk.Widget, Gtk.EventController, Gtk.TextBuffer):  # what let_go disconnects
    _remember_handlers(_kind)
