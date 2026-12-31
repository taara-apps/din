# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Small dialogs and popovers, set up the same way everywhere."""

from __future__ import annotations

from collections.abc import Callable

from gi.repository import Adw, Gdk, Gio, GLib, Gtk, Pango

from ..i18n import _

VALUE_CHARS = 15  # how much of a choice's value always shows, if it's that long


def fit_height(dialog: Adw.Dialog, *parts: Gtk.Widget) -> None:
    """Make the dialog as tall as its parts (its bars and its page) need at its width.
    By itself it asks for the height of text that doesn't wrap, and then the page would
    scroll although there's room."""

    def fit() -> bool:
        root = dialog.get_root()
        if all(part.get_root() for part in parts) and root is not None:  # still shown
            width = min(dialog.get_content_width(), root.get_width())
            height = sum(part.measure(Gtk.Orientation.VERTICAL, width)[1] for part in parts)
            dialog.set_content_height(height)
        return GLib.SOURCE_REMOVE

    fit()
    # Again once shown, when the fonts are known. Later, not at once: a dialog that's
    # being laid out doesn't take a new height.
    parts[0].connect("map", lambda _w: GLib.idle_add(fit))


def values_first(root: Gtk.Widget) -> None:
    """In a narrow window a choice's value ("15 minutes") keeps its room, and the row's
    explanation wraps instead: libadwaita would leave "1…". root: what has the rows."""
    if isinstance(root, Adw.ComboRow):
        if not getattr(root, "value_first", False):
            root.value_first = True
            # Later, not at once: its label has the value only then.
            root.connect("notify::selected-item", lambda row, _p: GLib.idle_add(_make_room, row))
            root.connect("map", lambda row: GLib.idle_add(_make_room, row))
            GLib.idle_add(_make_room, root)
        return
    child = root.get_first_child()
    while child is not None:
        values_first(child)
        child = child.get_next_sibling()


def _make_room(row: Adw.ComboRow) -> bool:
    waiting = [row]
    while waiting:
        widget = waiting.pop()
        if isinstance(widget, Gtk.Label) and widget.get_ellipsize() != Pango.EllipsizeMode.NONE:
            layout = widget.create_pango_layout(widget.get_text()[:VALUE_CHARS])
            widget.set_size_request(layout.get_pixel_size().width, -1)
        child = widget.get_first_child()
        while child is not None:
            if not isinstance(child, Gtk.Popover):  # the choices
                waiting.append(child)
            child = child.get_next_sibling()
    return GLib.SOURCE_REMOVE


def ask_dialog(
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
    dialog = Adw.AlertDialog(heading=heading, body=body, prefer_wide_layout=True)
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


class FormDialog(Adw.Dialog):
    """Taara's FormDialog: Cancel, the title and one action in the header, then what to
    fill in. rows go in a boxed list; other widgets under it. on_ok returns what's wrong,
    which is shown under the fields, or None to close."""

    def __init__(
        self,
        title: str,
        body: str,
        content: list[Gtk.Widget],
        action: str,
        on_ok: Callable[[], str | None],
    ):
        super().__init__(title=title, content_width=440)
        self._on_ok = on_ok
        cancel = Gtk.Button(label=_("_Cancel"), use_underline=True)
        cancel.connect("clicked", lambda _b: self.close())
        self._ok = Gtk.Button(label=action, use_underline=True, css_classes=["suggested-action"])
        self._ok.connect("clicked", lambda _b: self._done())
        header = Adw.HeaderBar(show_start_title_buttons=False, show_end_title_buttons=False)
        header.pack_start(cancel)
        header.pack_end(self._ok)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=20, css_classes=["form"])
        if body:
            box.append(Gtk.Label(label=body, xalign=0, wrap=True, css_classes=["dimmed"]))
        rows = [w for w in content if isinstance(w, Gtk.ListBoxRow)]
        if rows:
            fields = Gtk.ListBox(css_classes=["boxed-list"], selection_mode=Gtk.SelectionMode.NONE)
            for row in rows:
                fields.append(row)
                if isinstance(row, Adw.EntryRow):
                    row.set_activates_default(True)
                    row.connect("changed", lambda _r: self.show_error(None))
            box.append(fields)
        self._error = Gtk.Label(
            xalign=0, wrap=True, visible=False, css_classes=["caption", "error"], margin_start=16
        )
        box.append(self._error)
        for widget in content:
            if widget not in rows:
                box.append(widget)

        view = Adw.ToolbarView(
            content=Gtk.ScrolledWindow(
                child=box, hscrollbar_policy=Gtk.PolicyType.NEVER, propagate_natural_height=True
            )
        )
        view.add_top_bar(header)
        self.set_child(view)
        self.set_default_widget(self._ok)
        if rows:
            self.set_focus(rows[0])

    def set_ready(self, ready: bool) -> None:
        """Whether the action can be used: the form is filled in."""
        self._ok.set_sensitive(ready)

    def show_error(self, message: str | None) -> None:
        self._error.set_label(message or "")
        self._error.set_visible(bool(message))
        if message:
            self.announce(message, Gtk.AccessibleAnnouncementPriority.HIGH)

    def _done(self) -> None:
        if error := self._on_ok():
            self.show_error(error)
        else:
            self.close()


def add_row(title: str, icon: str, on_activated: Callable[[], None]) -> Adw.ActionRow:
    """ "Add…" in a list: an icon and bold text at the start, in line with the other
    rows (an Adw.ButtonRow centers them)."""
    row = Adw.ActionRow(title=title, use_underline=True, activatable=True, css_classes=["add-row"])
    row.add_prefix(Gtk.Image(icon_name=icon, accessible_role=Gtk.AccessibleRole.PRESENTATION))
    row.connect("activated", lambda _r: on_activated())
    return row


def note(text: str, icon: str = "dialog-information-symbolic") -> Gtk.Widget:
    """Small print under a form, with an icon before it."""
    box = Gtk.Box(spacing=12, margin_start=8)
    box.append(
        Gtk.Image(
            icon_name=icon,
            css_classes=["dimmed"],
            valign=Gtk.Align.START,
            accessible_role=Gtk.AccessibleRole.PRESENTATION,
        )
    )
    box.append(Gtk.Label(label=text, wrap=True, xalign=0, css_classes=["caption", "dimmed"]))
    return box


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


def popup_menu(
    menu: Gio.Menu, parent: Gtk.Widget, x: float, y: float, parts: dict[str, Gtk.Widget] | None = None
) -> None:
    """Show a context menu at a point of parent. It opens beside the pointer, so it can
    slide up or down to fit: below or above it, it would be squeezed into a scrolling
    list halfway down a small screen. It scrolls only when the screen is too short.
    parts: widgets for the menu's items with a "custom" name."""
    popover = Gtk.PopoverMenu.new_from_model(menu)
    popover.add_css_class("context-menu")
    for name, widget in (parts or {}).items():
        popover.add_child(widget, name)
    menu_style(popover)
    popover.set_position(Gtk.PositionType.RIGHT)
    popover.set_valign(Gtk.Align.START)

    def show() -> bool:
        if parent.get_mapped():
            popup_at(popover, parent, rectangle(x, y))
        return GLib.SOURCE_REMOVE

    # GTK adds the lines between sections in an idle: shown before that, the menu
    # would be too short for its last items.
    GLib.idle_add(show, priority=GLib.PRIORITY_DEFAULT_IDLE)


def menu_item(label: str, action: str, icon: str, target: str | None = None, accel: str = "") -> Gio.MenuItem:
    item = Gio.MenuItem.new(label, None)
    item.set_action_and_target_value(action, None if target is None else GLib.Variant.new_string(target))
    item.set_attribute_value("icon", GLib.Variant.new_string(icon))
    if accel:
        item.set_attribute_value("accel", GLib.Variant.new_string(accel))
    return item


def menu_style(popover: Gtk.Popover) -> None:
    """Taara's menus have no arrow, and an icon beside each item."""
    popover.set_has_arrow(False)
    popover.connect("map", _show_icons)
    _show_icons(popover)


def _show_icons(widget: Gtk.Widget) -> None:
    """GTK's menu items load their icon but show it only when they have no text: there's
    no setting for both, so it's made visible here. If GTK changes, only icons are lost."""
    child = widget.get_first_child()
    while child is not None:
        if child.get_css_name() == "modelbutton":
            part = child.get_first_child()
            while part is not None:
                if isinstance(part, Gtk.Image) and part.get_storage_type() != Gtk.ImageType.EMPTY:
                    part.set_visible(True)
                    gicon = part.get_gicon()
                    if isinstance(gicon, Gio.ThemedIcon) and "user-trash-symbolic" in gicon.get_names():
                        child.add_css_class("removes")
                part = part.get_next_sibling()
        else:
            _show_icons(child)
        child = child.get_next_sibling()


def _unparent(widget: Gtk.Widget) -> bool:
    if widget.get_parent() is not None:
        widget.unparent()
    return GLib.SOURCE_REMOVE
