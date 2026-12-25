# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""ColorRow: Din's colors as round swatches, and a + to choose any other."""

from __future__ import annotations

from collections.abc import Callable

from gi.repository import Adw, Gdk, GLib, Gtk

from ..i18n import _
from ..model.models import EVENT_COLORS
from .style import color_css_class


def hex_of(rgba: Gdk.RGBA) -> str:
    return "#" + "".join(f"{round(c * 255):02x}" for c in (rgba.red, rgba.green, rgba.blue))


class ColorRow(Adw.Bin):
    def __init__(self, color: str, on_change: Callable[[str], None] = lambda _color: None):
        super().__init__()
        self.color = color.lower()
        self._on_change = on_change
        self._box = Adw.WrapBox(child_spacing=7, line_spacing=7)
        self._box.update_property([Gtk.AccessibleProperty.LABEL], [_("Color")])
        self.set_child(self._box)
        self._first: Gtk.ToggleButton | None = None
        self._custom: Gtk.ToggleButton | None = None
        for name, hex_color in EVENT_COLORS:
            self._swatch(_(name), hex_color)
        self._more = Gtk.Button(
            icon_name="list-add-symbolic", tooltip_text=_("Custom Color"), css_classes=["event-color", "more"]
        )
        self._more.connect("clicked", self._choose)
        self._box.append(self._more)
        if self.color not in (c.lower() for _name, c in EVENT_COLORS):
            self._show_custom(self.color)

    def let_go(self) -> None:
        """Done with: the callback keeps its dialog (see letgo.py)."""
        self._on_change = lambda _color: None

    def _swatch(self, name: str, hex_color: str) -> Gtk.ToggleButton:
        button = Gtk.ToggleButton(
            tooltip_text=name,
            group=self._first,
            active=hex_color.lower() == self.color,
            css_classes=["event-color", color_css_class(hex_color)],
        )
        button.update_property([Gtk.AccessibleProperty.LABEL], [name])
        self._first = self._first or button
        button.connect("toggled", self._toggled, hex_color.lower())
        self._mark(button)
        self._box.append(button)
        return button

    @staticmethod
    def _mark(button: Gtk.ToggleButton) -> None:
        """A check on the chosen one, so the choice doesn't rely on color alone."""
        button.set_child(Gtk.Image(icon_name="object-select-symbolic") if button.get_active() else None)

    def _toggled(self, button: Gtk.ToggleButton, hex_color: str) -> None:
        self._mark(button)
        if button.get_active() and hex_color != self.color:
            self.color = hex_color
            self._on_change(hex_color)

    def _show_custom(self, hex_color: str) -> None:
        if self._custom is not None:
            self._box.remove(self._custom)
        self._custom = self._swatch(_("Custom"), hex_color)
        self._box.reorder_child_after(self._more, self._custom)

    def _choose(self, _button) -> None:
        def chosen(dialog, result):
            try:
                rgba = dialog.choose_rgba_finish(result)
            except GLib.Error:
                return  # cancelled
            color = hex_of(rgba)
            self._show_custom(color)
            self._custom.set_active(True)
            if color != self.color:
                self.color = color
                self._on_change(color)

        now = Gdk.RGBA()
        now.parse(self.color)
        dialog = Gtk.ColorDialog(with_alpha=False, title=_("Calendar Color"))
        dialog.choose_rgba(self.get_root(), now, None, chosen)
