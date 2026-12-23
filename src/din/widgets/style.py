# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Generated CSS classes for user-chosen calendar and event colors.

Everything else is styled with libadwaita style classes, plus the few size
rules in style.css (loaded automatically by Adw.Application). Arbitrary user
colors have no style class, so each one gets a generated class here.
"""

from __future__ import annotations

from importlib.resources import files

from gi.repository import Adw, Gdk, Gtk

from ..model.models import DEFAULT_COLOR, EVENT_COLORS

_provider = Gtk.CssProvider()
_colors: set[str] = set()


def _foreground(hex_color: str) -> str:
    """Dark or light, whichever is readable on the given color."""
    c = Gdk.RGBA()
    c.parse(f"#{hex_color}")
    r, g, b = (x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4 for x in (c.red, c.green, c.blue))
    light = 0.2126 * r + 0.7152 * g + 0.0722 * b  # as WCAG measures it
    return "rgb(0 0 6 / 80%)" if light > 0.25 else "white"


def _key(color: str) -> str:
    """Six hex digits, and nothing else: colors come from calendar files (as anything,
    or as a name like "red"), and what's returned is written into CSS."""
    rgba = Gdk.RGBA()
    if not rgba.parse(color):
        rgba.parse(DEFAULT_COLOR)
    return "".join(f"{round(c * 255):02x}" for c in (rgba.red, rgba.green, rgba.blue))


def color_css_class(hex_color: str) -> str:
    """CSS class that paints a swatch or dot in hex_color, registering it if new."""
    key = _key(hex_color)
    if key not in _colors:
        _colors.add(key)
        _reload()
    return f"event-color-{key}"


def set_color_class(widget: Gtk.Widget, hex_color: str) -> None:
    """Paint widget in hex_color instead of the color it had."""
    for css in [c for c in widget.get_css_classes() if c.startswith("event-color-")]:
        widget.remove_css_class(css)
    widget.add_css_class(color_css_class(hex_color))


def event_dot(hex_color: str) -> Gtk.Box:
    """The dot in an event's or calendar's color, at the start of its row."""
    return Gtk.Box(valign=Gtk.Align.CENTER, css_classes=["event-dot", color_css_class(hex_color)])


def check_css_class(hex_color: str) -> str:
    """CSS class for a check button whose box is filled with hex_color when checked
    (the sidebar's calendars: the only place their color shows there)."""
    color_css_class(hex_color)
    return f"calendar-check-{_key(hex_color)}"


def _rules(c: str) -> str:
    return (
        f".event-color-{c} {{ background: #{c}; color: {_foreground(c)}; }}\n"
        f"checkbutton.calendar-check-{c} > check:checked "
        f"{{ background-color: #{c}; color: {_foreground(c)}; }}"
    )


def _reload() -> None:
    _provider.load_from_string("\n".join(_rules(c) for c in sorted(_colors)))


ICON_THEME = "DinTaara"  # data/icons, made by tools/make-icons.py
STYLES = {"light": Adw.ColorScheme.FORCE_LIGHT, "dark": Adw.ColorScheme.FORCE_DARK}


def set_style(choice: str) -> None:
    """ "light" or "dark"; anything else follows the system's style."""
    Adw.StyleManager.get_default().set_color_scheme(STYLES.get(choice, Adw.ColorScheme.DEFAULT))


def _use_taara_icons() -> None:
    """The Taara icons, with Adwaita for the rest, whatever the desktop's icon theme is:
    those often miss some, or draw them so differently that a button isn't recognised."""
    folder = files("din").joinpath("data/icons")
    settings = Gtk.Settings.get_default()
    if settings is None or not folder.joinpath(ICON_THEME, "index.theme").is_file():
        return
    Gtk.IconTheme.get_for_display(Gdk.Display.get_default()).add_search_path(str(folder))

    def keep(*_args) -> None:
        if settings.props.gtk_icon_theme_name != ICON_THEME:
            settings.props.gtk_icon_theme_name = ICON_THEME

    settings.connect("notify::gtk-icon-theme-name", keep)
    keep()


def install() -> None:
    _use_taara_icons()
    # I and O on switches, as Taara draws them, so on and off don't rely on color.
    if settings := Gtk.Settings.get_default():
        settings.props.gtk_show_status_shapes = True
    for _name, hex_color in EVENT_COLORS:
        _colors.add(hex_color.lstrip("#").lower())
    _reload()
    Gtk.StyleContext.add_provider_for_display(
        Gdk.Display.get_default(), _provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION + 1
    )
