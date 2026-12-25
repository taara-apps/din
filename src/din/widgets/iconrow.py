# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""IconRow: the looks Din's app icon can have, one to choose."""

from __future__ import annotations

from collections.abc import Callable
from functools import cache

from gi.repository import Adw, Gio, Gtk

from ..i18n import _, pgettext
from ..resources import RESOURCE_BASE

# In the same order in every Taara app. Windows and KDE are names.
LOOKS = {
    "night": pgettext("app icon", "Night"),
    "glow": pgettext("app icon", "Glow"),
    "print": pgettext("app icon", "Print"),
    "windows": "Windows",
    "kde": "KDE",
}
SIZE = 64


@cache
def _picture(look: str, scale: int) -> Gtk.IconPaintable:
    """Kept, not looked up by name each time: GTK can crash when icons it's still loading
    are let go of and asked for again, as when Preferences is closed and opened quickly."""
    file = Gio.File.new_for_uri(f"resource://{RESOURCE_BASE}/icons/scalable/apps/din-look-{look}.svg")
    return Gtk.IconPaintable.new_for_file(file, SIZE, scale)


class IconRow(Adw.PreferencesRow):
    __gtype_name__ = "DinIconRow"

    def __init__(self, **kwargs):
        super().__init__(activatable=False, focusable=False, **kwargs)
        self._buttons: dict[str, Gtk.ToggleButton] = {}

    def fill(self, chosen: str, on_change: Callable[[str], str]) -> None:
        """on_change returns the look it has then."""
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, css_classes=["icon-row"])
        box.append(Gtk.Label(label=self.get_title(), xalign=0, css_classes=["title"]))
        box.append(
            Gtk.Label(
                label=_("Pick the look that suits your desktop"),
                xalign=0,
                wrap=True,
                css_classes=["subtitle"],
            )
        )
        looks = Adw.WrapBox(child_spacing=8, line_spacing=8, margin_top=10)
        for look, name in LOOKS.items():
            looks.append(self._button(look, name, look == chosen, on_change))
        box.append(looks)
        self.set_child(box)

    def _button(self, look: str, name: str, chosen: bool, on_change: Callable) -> Gtk.ToggleButton:
        check = Gtk.Image(icon_name="object-select-symbolic", visible=chosen)
        label = Gtk.Box(spacing=4, halign=Gtk.Align.CENTER)
        label.append(check)
        label.append(Gtk.Label(label=name))
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        box.append(Gtk.Image(paintable=_picture(look, self.get_scale_factor()), pixel_size=SIZE))
        box.append(label)
        button = Gtk.ToggleButton(
            child=box,
            width_request=84,  # even columns when they wrap
            active=chosen,
            group=next(iter(self._buttons.values()), None),
            css_classes=["flat", "app-look"],
        )
        button.update_property([Gtk.AccessibleProperty.LABEL], [name])

        buttons = self._buttons

        def toggled(button: Gtk.ToggleButton) -> None:
            check.set_visible(button.get_active())  # so the choice doesn't rely on color alone
            if button.get_active() and (now := on_change(look)) != look:
                buttons[now].set_active(True)

        button.connect("toggled", toggled)
        self._buttons[look] = button
        return button

    def do_grab_focus(self) -> bool:
        """From the search in Preferences: to the chosen one."""
        return any(button.grab_focus() for button in self._buttons.values() if button.get_active())
