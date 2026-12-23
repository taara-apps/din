# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Small dialogs and popovers, set up the same way everywhere."""

from __future__ import annotations

from collections.abc import Callable

from gi.repository import Adw, Gdk, Gio, GLib, Gtk

from ..i18n import _


def form_dialog(
    heading: str,
    body: str,
    rows: list[Gtk.Widget],
    action: str,
    on_ok: Callable[[], None],
    on_cancel: Callable[[], None] = lambda: None,
    default: bool = True,
) -> Adw.AlertDialog:
    """An alert dialog with rows to fill in, Cancel and one action (the "ok" response).
    default: Enter activates the action. The caller presents it."""
    dialog = Adw.AlertDialog(heading=heading, body=body)
    box = Gtk.ListBox(css_classes=["boxed-list"], selection_mode=Gtk.SelectionMode.NONE)
    for row in rows:
        box.append(row)
    dialog.set_extra_child(box)
    dialog.add_response("cancel", _("_Cancel"))
    dialog.add_response("ok", action)
    dialog.set_response_appearance("ok", Adw.ResponseAppearance.SUGGESTED)
    if default:
        dialog.set_default_response("ok")
    dialog.set_close_response("cancel")
    dialog.connect("response", lambda _d, response: on_ok() if response == "ok" else on_cancel())
    return dialog


def add_row(title: str, icon: str, on_activated: Callable[[], None]) -> Adw.ActionRow:
    """ "Add…" in a list: an icon and bold text at the start, in line with the other
    rows (an Adw.ButtonRow centers them)."""
    row = Adw.ActionRow(title=title, use_underline=True, activatable=True, css_classes=["add-row"])
    row.add_prefix(Gtk.Image(icon_name=icon, accessible_role=Gtk.AccessibleRole.PRESENTATION))
    row.connect("activated", lambda _r: on_activated())
    return row


def rectangle(x: float, y: float, width: float = 1, height: float = 1) -> Gdk.Rectangle:
    rect = Gdk.Rectangle()
    rect.x, rect.y, rect.width, rect.height = int(x), int(y), int(width), int(height)
    return rect


def popup_at(popover: Gtk.Popover, parent: Gtk.Widget, rect: Gdk.Rectangle | None = None) -> None:
    """Show a popover made for this one use on parent (at rect, in its coordinates),
    and take it off again once it's closed."""
    popover.set_parent(parent)
    if rect is not None:
        popover.set_pointing_to(rect)
    # Later, so the action of a chosen menu item still finds its window.
    popover.connect("closed", lambda p: GLib.idle_add(_unparent, p))
    popover.popup()


def popup_menu(menu: Gio.Menu, parent: Gtk.Widget, x: float, y: float) -> None:
    """Show a context menu at a point of parent. It opens beside the pointer, so it can
    slide up or down to fit: below or above it, it would be squeezed into a scrolling
    list halfway down a small screen. It scrolls only when the screen is too short."""
    popover = Gtk.PopoverMenu.new_from_model(menu)
    popover.set_has_arrow(False)
    popover.set_position(Gtk.PositionType.RIGHT)
    popover.set_valign(Gtk.Align.START)

    def show() -> bool:
        if parent.get_mapped():
            popup_at(popover, parent, rectangle(x, y))
        return GLib.SOURCE_REMOVE

    # GTK adds the lines between sections in an idle: shown before that, the menu
    # would be too short for its last items.
    GLib.idle_add(show, priority=GLib.PRIORITY_DEFAULT_IDLE)


def _unparent(widget: Gtk.Widget) -> bool:
    if widget.get_parent() is not None:
        widget.unparent()
    return GLib.SOURCE_REMOVE
