# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Cairo/Pango drawing helpers and locale-aware formatting for the views."""

from __future__ import annotations

import calendar
import ctypes
import ctypes.util
import functools
import math
from datetime import date, datetime, time, timedelta

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("PangoCairo", "1.0")
gi.require_version("GdkPixbuf", "2.0")
import cairo
from gi.repository import Adw, Gdk, GdkPixbuf, Gio, GLib, Gtk, Pango, PangoCairo

from .. import APPIMAGE
from ..desktop import IN_FLATPAK, PORTAL
from ..i18n import N_, _, ngettext, pgettext
from ..model.dates import date_format
from ..model.models import TaskMark

# -- locale & clock ----------------------------------------------------------


@functools.cache
def _interface_settings() -> Gio.Settings | None:
    source = Gio.SettingsSchemaSource.get_default()
    if source and source.lookup("org.gnome.desktop.interface", True):
        return Gio.Settings(schema_id="org.gnome.desktop.interface")
    return None


_clock_listeners: list = []


def on_clock_change(callback) -> None:
    """Call callback() when the 12- or 24-hour setting is known or changes."""
    _clock_listeners.append(callback)


def _set_12h(clock: dict, value: bool) -> None:
    if clock["12h"] != value:
        clock["12h"] = value
        for callback in _clock_listeners:
            callback()


@functools.cache
def _clock() -> dict:
    """The clock format setting, kept up to date (reading it each time is slow)."""
    clock = {"12h": False}
    if IN_FLATPAK or APPIMAGE:  # their own settings are the defaults: ask the desktop
        _watch_portal_clock(clock)
        return clock
    settings = _interface_settings()

    def update(*_args):
        _set_12h(clock, bool(settings and settings.get_string("clock-format") == "12h"))

    if settings:
        settings.connect("changed::clock-format", update)
        clock["12h"] = settings.get_string("clock-format") == "12h"
    return clock


def _watch_portal_clock(clock: dict) -> None:
    """Read the desktop's clock format through the Settings portal, without
    waiting for the answer, and follow its changes."""
    namespace, key = "org.gnome.desktop.interface", "clock-format"
    try:
        bus = Gio.bus_get_sync(Gio.BusType.SESSION)  # the app's connection, already open
    except GLib.Error:
        return

    def read(bus, result):
        try:
            value = bus.call_finish(result).unpack()[0]
        except GLib.Error:
            return
        _set_12h(clock, (value[0] if isinstance(value, tuple) else value) == "12h")  # Read wraps it twice

    bus.call(
        *PORTAL,
        "org.freedesktop.portal.Settings",
        "Read",
        GLib.Variant("(ss)", (namespace, key)),
        None,
        Gio.DBusCallFlags.NONE,
        1000,
        None,
        read,
    )

    def changed(_bus, _sender, _path, _iface, _signal, params):
        ns, name, new = params.unpack()
        if ns == namespace and name == key:
            _set_12h(clock, new == "12h")

    bus.signal_subscribe(
        PORTAL[0],
        "org.freedesktop.portal.Settings",
        "SettingChanged",
        PORTAL[1],
        None,
        Gio.DBusSignalFlags.NONE,
        changed,
    )


_time_format: bool | None = None  # chosen in Preferences: 12-hour (True) or 24-hour (False)


def set_time_format(choice: str) -> None:
    """ "12h" or "24h"; anything else follows the system's setting."""
    global _time_format
    before, _time_format = uses_12h_clock(), {"12h": True, "24h": False}.get(choice)
    if uses_12h_clock() != before:
        for callback in _clock_listeners:
            callback()


def uses_12h_clock() -> bool:
    return _clock()["12h"] if _time_format is None else _time_format


def fmt_time(dt: datetime) -> str:
    if uses_12h_clock():
        return f"{(dt.hour % 12) or 12}:{dt.minute:02d} {_('PM') if dt.hour >= 12 else _('AM')}"
    return f"{dt.hour:02d}:{dt.minute:02d}"


def fmt_time_range(start: datetime, end: datetime) -> str:
    """ "9:00 – 9:15 AM", "11:30 AM – 1:00 PM" or "9:00 – 9:15"."""
    if uses_12h_clock() and start.date() == end.date() and (start.hour < 12) == (end.hour < 12):
        return f"{(start.hour % 12) or 12}:{start.minute:02d} – {fmt_time(end)}"
    return f"{fmt_time(start)} – {fmt_time(end)}"


def fmt_length(length: timedelta) -> str:
    """How long something is, in a small space: "2 h 30 min"."""
    hours, minutes = divmod(round(length.total_seconds() / 60), 60)
    if not hours:
        return pgettext("duration", "{m} min").format(m=minutes)
    if not minutes:
        return pgettext("duration", "{h} h").format(h=hours)
    return pgettext("duration", "{h} h {m} min").format(h=hours, m=minutes)


def fmt_date_time(day_text: str, dt: datetime) -> str:
    """A formatted day followed by dt's time: "Mon, Sep 21, 3:00 PM"."""
    return pgettext("day and time", "{day}, {time}").format(day=day_text, time=fmt_time(dt))


def fmt_when(at: datetime) -> str:
    """Something in the past: "Today, 3:00 PM"."""
    today = date.today()
    if at.date() == today:
        day = _("Today")
    elif at.date() == today - timedelta(days=1):
        day = _("Yesterday")
    else:
        far = at.year != today.year
        day = at.strftime(date_format(N_("%A, %B %-d, %Y") if far else N_("%A, %B %-d")))
    return fmt_date_time(day, at)


def relative_day(d: date) -> str:
    today = date.today()
    if d == today:
        return _("Today")
    if d == today + timedelta(days=1):
        return _("Tomorrow")
    if today < d < today + timedelta(days=7):
        return d.strftime("%A")
    if d.year != today.year:
        return d.strftime(date_format(N_("%a, %B %-d, %Y")))
    return d.strftime(date_format(N_("%a, %b %-d")))


def describe_when(start: datetime, end: datetime, all_day: bool, full: bool = False) -> str:
    """ "Thu, November 26 · 6:00 – 7:00 PM"; full: "Thursday, November 26 · …". With the
    year when it isn't this one."""

    def written(day: datetime) -> str:
        if day.year != date.today().year:
            return day.strftime(date_format(N_("%A, %B %-d, %Y") if full else N_("%a, %B %-d, %Y")))
        return day.strftime(date_format(N_("%A, %B %-d") if full else N_("%a, %B %-d")))

    day = written(start)
    if all_day:
        days = (end.date() - start.date()).days
        if days <= 1:
            return _("{day} · All day").format(day=day)
        last = written(end - timedelta(days=1))
        return _("{first} – {last}").format(first=day, last=last)
    same_day = end.date() == start.date() or end == datetime.combine(start.date() + timedelta(days=1), time())
    if same_day:
        return _("{day} · {time}").format(day=day, time=fmt_time_range(start, end))
    return _("{day} · {start} – {end} ({end_day})").format(
        day=day, start=fmt_time(start), end=fmt_time(end), end_day=end.strftime("%a")
    )


def fmt_time_short(dt: datetime) -> str:
    """Compact time for tight spaces: "9:30" or "9:30a"."""
    if uses_12h_clock():
        minutes = f":{dt.minute:02d}" if dt.minute else ""
        suffix = pgettext("short PM", "p") if dt.hour >= 12 else pgettext("short AM", "a")
        return f"{(dt.hour % 12) or 12}{minutes}{suffix}"
    return f"{dt.hour}:{dt.minute:02d}"


def fmt_hour(hour: int) -> str:
    if uses_12h_clock():
        return f"{(hour % 12) or 12} {_('PM') if hour >= 12 else _('AM')}"
    return f"{hour:02d}:00"


_first_weekday_override: int | None = None


def set_first_weekday(weekday: int | None) -> None:
    """Use a fixed first day of the week (Python weekday), or None for the locale's."""
    global _first_weekday_override
    _first_weekday_override = weekday


def first_weekday() -> int:
    """First day of the week, as a Python weekday (Mon=0)."""
    if _first_weekday_override is not None:
        return _first_weekday_override
    return locale_first_weekday()


# glibc's nl_langinfo items for the week (langinfo.h), as GTK's own calendar reads them.
_NL_TIME_WEEK_1STDAY = 0x20066  # a date (yyyymmdd) the week counts from: a Sunday or Monday
_NL_TIME_FIRST_WEEKDAY = 0x20068  # first day of the week, counted from that date (1 = that day)


@functools.cache
def locale_first_weekday() -> int:
    """First day of the week for the user's region (LC_TIME), as a Python weekday.
    Read from the C library, as GTK does: no command to run, nothing to wait for."""
    try:
        libc = ctypes.CDLL(ctypes.util.find_library("c"))
        libc.nl_langinfo.restype = ctypes.c_void_p
        libc.nl_langinfo.argtypes = [ctypes.c_int]
        origin = (libc.nl_langinfo(_NL_TIME_WEEK_1STDAY) or 0) & 0xFFFFFFFF
        first = ctypes.c_char.from_address(libc.nl_langinfo(_NL_TIME_FIRST_WEEKDAY)).value[0]
        base = datetime.strptime(str(origin), "%Y%m%d").date()
        return (base + timedelta(days=first - 1)).weekday()
    except (OSError, TypeError, ValueError, IndexError, AttributeError):
        return 0  # not glibc: Monday, the ISO week


def week_start(d: date) -> date:
    return d - timedelta(days=(d.weekday() - first_weekday()) % 7)


def is_weekend(d: date) -> bool:
    return d.weekday() >= 5


def week_number(d: date) -> int:
    """ISO week number of the week containing d."""
    return d.isocalendar()[1]


def row_week_number(start: date) -> int:
    """The week number for a row of seven days beginning on start: that of its middle
    day, so a week starting on Sunday gets the ISO week most of its days are in."""
    return week_number(start + timedelta(days=3))


def month_weeks(month: date) -> int:
    """How many weeks (rows) it takes to show the whole month."""
    first = month.replace(day=1)
    days = calendar.monthrange(first.year, first.month)[1]
    return -(-((first - week_start(first)).days + days) // 7)


# -- theme -------------------------------------------------------------------

RGB = tuple[float, float, float, float]

# Style classes the canvases draw text in (see Theme.font).
TEXT_STYLES = ("caption", "caption-heading", "heading", "body", "draw-tiny", "draw-day", "draw-date")
# Style classes whose text color is one of Taara's named colors (style.css).
COLOR_STYLES = (
    "draw-accent-bg",
    "draw-accent-fg",
    "draw-fill",
    "draw-secondary",
    "draw-line",
    "draw-edge",
    "draw-view",
    "draw-off",
    "draw-shade",
)


def _rgb(c: Gdk.RGBA, alpha: float | None = None) -> RGB:
    clamp = lambda v: min(1.0, max(0.0, v))  # noqa: E731 - oklab colors can fall outside sRGB
    return (clamp(c.red), clamp(c.green), clamp(c.blue), c.alpha if alpha is None else alpha)


class Theme:
    """Fonts and named colors for custom drawing, read from real widgets with
    style classes (style.css), so the views follow the style: light and dark,
    high contrast and large text."""

    def __init__(self, probes: Gtk.Box):
        self._labels: dict[str, Gtk.Label] = {}
        for name in TEXT_STYLES + COLOR_STYLES + ("error", "warning"):
            label = Gtk.Label(css_classes=[] if name == "body" else [name])
            probes.append(label)
            self._labels[name] = label

    def font(self, style: str = "body") -> Pango.FontDescription:
        return self._labels[style].get_pango_context().get_font_description()

    def color(self, style: str) -> RGB:
        return _rgb(self._labels[style].get_color())


class Palette:
    """The colors one view draws with, for the current style."""

    def __init__(self, widget: Gtk.Widget, theme: Theme):
        manager = Adw.StyleManager.get_default()
        self.high_contrast = manager.get_high_contrast()
        self.fg: RGB = _rgb(widget.get_color(), 1.0)
        self.accent_bg: RGB = theme.color("draw-accent-bg")
        self.accent_fg: RGB = theme.color("draw-accent-fg")
        self.error: RGB = theme.color("error")
        self.warning: RGB = theme.color("warning")
        self.dim: RGB = theme.color("draw-secondary")  # secondary text
        self.line: RGB = theme.color("draw-line")  # separators
        self.fill: RGB = theme.color("draw-fill")  # events
        self.edge: RGB = theme.color("draw-edge")  # outlines: travel time, declined events
        self.view: RGB = theme.color("draw-view")  # the grid
        self.off: RGB = theme.color("draw-off")  # time off: evenings, weekends, other months
        self.shade: RGB = theme.color("draw-shade")  # under what floats

    def fg_alpha(self, alpha: float) -> RGB:
        return (*self.fg[:3], alpha)

    def accent_alpha(self, alpha: float) -> RGB:
        return (*self.accent_bg[:3], min(1.0, alpha * (2 if self.high_contrast else 1)))


# -- event colors (user data: calendar and event colors) ---------------------


@functools.lru_cache(maxsize=512)  # a handful of calendar colors, drawn thousands of times
def hex_rgb(hex_color: str) -> RGB:
    c = Gdk.RGBA()
    c.parse(hex_color)
    return (c.red, c.green, c.blue, 1.0)


# -- primitives --------------------------------------------------------------


def rounded_rect(cr, x, y, w, h, r):
    r = max(0, min(r, w / 2, h / 2))
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    cr.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)
    cr.close_path()


def fill_rect(cr, x, y, w, h, rgba: RGB, radius: float = 0):
    cr.set_source_rgba(*rgba)
    if radius:
        rounded_rect(cr, x, y, w, h, radius)
    else:
        cr.rectangle(x, y, w, h)
    cr.fill()


def stroke_rect(cr, x, y, w, h, rgba: RGB, radius: float = 0, width: float = 2):
    cr.set_source_rgba(*rgba)
    cr.set_line_width(width)
    rounded_rect(cr, x + width / 2, y + width / 2, w - width, h - width, radius)
    cr.stroke()


def hline(cr, x0, x1, y, rgba: RGB):
    cr.set_source_rgba(*rgba)
    cr.set_line_width(1)
    cr.move_to(x0, math.floor(y) + 0.5)
    cr.line_to(x1, math.floor(y) + 0.5)
    cr.stroke()


def vline(cr, x, y0, y1, rgba: RGB):
    cr.set_source_rgba(*rgba)
    cr.set_line_width(1)
    cr.move_to(math.floor(x) + 0.5, y0)
    cr.line_to(math.floor(x) + 0.5, y1)
    cr.stroke()


LAYOUTS_KEPT = 3000  # text layouts kept per widget
ALIGNMENTS = {"left": Pango.Alignment.LEFT, "center": Pango.Alignment.CENTER, "right": Pango.Alignment.RIGHT}


def _layout(
    widget: Gtk.Widget,
    s: str,
    font: Pango.FontDescription | None,
    width: int = -1,
    align: str = "left",
    strike: bool = False,
) -> Pango.Layout:
    """A laid out text, reused from earlier frames when possible: laying out text
    is much slower than drawing it. Font or display changes make a new one."""
    context = widget.get_pango_context()
    cache = getattr(widget, "_din_layouts", None)
    if cache is None or cache[0] is not context or len(cache[1]) > LAYOUTS_KEPT:
        cache = widget._din_layouts = (context, {})
    key = (context.get_serial(), s, font.to_string() if font else None, width, align, strike)
    layout = cache[1].get(key)
    if layout is None:
        layout = widget.create_pango_layout(s)
        if font is not None:
            layout.set_font_description(font)
        if width >= 0:
            layout.set_width(width)
            layout.set_ellipsize(Pango.EllipsizeMode.END)
        layout.set_alignment(ALIGNMENTS[align])
        if strike:
            attributes = Pango.AttrList()
            attributes.insert(Pango.attr_strikethrough_new(True))
            layout.set_attributes(attributes)
        cache[1][key] = layout
    return layout


def text(
    cr,
    widget: Gtk.Widget,
    s: str,
    x,
    y,
    w,
    h,
    rgba: RGB,
    *,
    font: Pango.FontDescription | None = None,
    align="left",
    valign="center",
    strike=False,
):
    """Draw s inside the box (x, y, w, h), ellipsized to fit."""
    if w <= 0 or h <= 0:
        return
    layout = _layout(widget, s, font, int(w * Pango.SCALE), align, strike)
    _tw, th = layout.get_pixel_size()
    ty = {"top": y, "center": y + (h - th) / 2, "bottom": y + h - th}[valign]
    cr.save()
    cr.rectangle(x, y, w, h)
    cr.clip()
    cr.set_source_rgba(*rgba)
    cr.move_to(x, ty)
    PangoCairo.show_layout(cr, layout)
    cr.restore()


def line_height(widget: Gtk.Widget, font: Pango.FontDescription | None = None) -> int:
    return _layout(widget, "Ag", font).get_pixel_size()[1]


def text_width(widget: Gtk.Widget, s: str, font: Pango.FontDescription | None = None) -> int:
    return _layout(widget, s, font).get_pixel_size()[0]


class faded:
    """with faded(cr, on): what's drawn inside is see-through (an invitation you declined)."""

    def __init__(self, cr, on: bool, alpha: float = 0.6):
        self.cr, self.on, self.alpha = cr, on, alpha

    def __enter__(self):
        if self.on:
            self.cr.push_group()

    def __exit__(self, *_exc):
        if self.on:
            self.cr.pop_group_to_source()
            self.cr.paint_with_alpha(self.alpha)
        return False


RADIUS = 8  # an event's corners
GHOST = 0.4  # how much is left of an event at its place while it's being dragged
BAR = 4  # the width of the calendar's color bar in an event


def event_chip(cr, widget, x, y, w, h, color: str, selected: bool, look: str = "", inset: int = 6) -> RGB:
    """An event: a neutral fill with a bar in the calendar's color, inset from the edge.
    Text goes on it in the ink color, never in the calendar's color. Selected, it takes
    the accent color. look: "maybe" (it may not happen) is a dashed outline instead of a
    fill, "free" (it takes none of your time) and "declined" are solid ones.
    Returns the color for the text, which starts at chip_text_x()."""
    pal = getattr(widget, "frame_palette", None) or widget.palette()  # this frame's colors
    ink = pal.accent_fg if selected else pal.fg
    fill = pal.accent_bg if selected else pal.view if look else pal.fill
    fill_rect(cr, x, y, w, h, fill, RADIUS)
    if look == "maybe":
        dashed_rect(cr, x + 0.5, y + 0.5, w - 1, h - 1, pal.edge)
    elif look or pal.high_contrast:
        stroke_rect(cr, x, y, w, h, pal.edge, RADIUS, 1)
    bar_h = max(4, h - 8)
    bar_y = y + (h - bar_h) / 2
    if selected:  # a thin ring keeps the color apart from the accent
        fill_rect(cr, x + inset - 1, bar_y - 1, BAR + 2, bar_h + 2, (*ink[:3], 0.4), BAR / 2 + 1)
    fill_rect(cr, x + inset, bar_y, BAR, bar_h, hex_rgb(color), BAR / 2)
    return ink


def chip_text_x(x: float, inset: int = 6) -> float:
    """Where an event's text starts, after its color bar."""
    return x + inset + BAR + 5


def event_bar(
    cr,
    widget,
    x,
    y,
    w,
    h,
    color: str,
    label: str,
    selected: bool,
    font: Pango.FontDescription,
    *,
    lead: str = "",
    lead_font: Pango.FontDescription | None = None,
    warning: bool = False,
    look: str = "",
    inset: int = 6,
):
    """An event chip with its label on one line.
    lead: a quieter text before the label (its time, in the month view).
    warning: a badge at the end (its place is closed then, say)."""
    ink = event_chip(cr, widget, x, y, w, h, color, selected, look, inset)
    declined = look == "declined"
    badge = warning_badge(cr, widget, x + w - 4, y, h, ink) if warning else 0
    left, right = chip_text_x(x, inset), x + w - 6 - badge
    if lead:
        color_ = ink if selected else widget.frame_palette.dim
        text(cr, widget, lead, left, y, right - left, h, color_, font=lead_font or font, strike=declined)
        left += text_width(widget, lead + " ", lead_font or font)
    text(cr, widget, label, left, y, right - left, h, ink, font=font, strike=declined)


TASK_BOX = 14  # a task's check box in the views


def task_bar(cr, widget, x, y, w, h, label: str, font: Pango.FontDescription) -> None:
    """A task among the events: a check box (see on_task_box) and its title."""
    pal = getattr(widget, "frame_palette", None) or widget.palette()
    fill_rect(cr, x, y, w, h, pal.fill, RADIUS)
    if pal.high_contrast:
        stroke_rect(cr, x, y, w, h, pal.edge, RADIUS, 1)
    size = min(TASK_BOX, h - 4)
    stroke_rect(cr, x + 5, y + (h - size) / 2, size, size, pal.edge, 4, 1.5)
    left = x + 5 + size + 6
    text(cr, widget, label, left, y, x + w - 6 - left, h, pal.fg, font=font)


def on_task_box(x: float, box: tuple) -> bool:
    """Is x on the check box of a task drawn at box? (With some room around it.)"""
    return x < box[0] + 5 + TASK_BOX + 4


HANDLE = 8  # the size of the round handles on a selected event


def handle(cr, x, y, pal: Palette) -> None:
    """A round handle centered at (x, y): this edge can be dragged."""
    for radius, color in (
        (HANDLE / 2 + 3, pal.view),
        (HANDLE / 2 + 2, pal.accent_bg),
        (HANDLE / 2, pal.view),
    ):
        cr.set_source_rgba(*color)
        cr.arc(x, y, radius, 0, 2 * math.pi)
        cr.fill()


def warning_badge(cr, widget, right, y, h, rgba: RGB) -> float:
    """A warning sign ending at right, centered in a line of height h. Returns the room it took."""
    size = int(min(16, max(12, h - 2)))
    symbolic_icon(cr, widget, "dialog-warning-symbolic", right - size, y + (h - size) / 2, size, rgba)
    return size + 4


_icon_shapes: dict[tuple[str, int], tuple | None] = {}


def symbolic_icon(cr, widget: Gtk.Widget, name: str, x, y, size: int, rgba: RGB) -> None:
    """A symbolic icon from the theme, in rgba, the way GTK recolors them."""
    scale = widget.get_scale_factor()
    key = (name, size * scale)
    if key not in _icon_shapes:
        _icon_shapes[key] = _icon_shape(widget, name, size, scale)
    shape = _icon_shapes[key]
    if shape is None:
        return
    cr.save()
    cr.translate(x, y)
    cr.scale(1 / scale, 1 / scale)
    cr.set_source_rgba(*rgba)
    cr.mask_surface(shape[0], 0, 0)
    cr.restore()


def _icon_shape(widget: Gtk.Widget, name: str, size: int, scale: int):
    """The icon's opacity as an A8 surface (and its pixel data, kept alive with it)."""
    theme = Gtk.IconTheme.get_for_display(widget.get_display())
    file = theme.lookup_icon(name, None, size, scale, Gtk.TextDirection.NONE, 0).get_file()
    if file is None:
        return None
    px = size * scale
    try:
        pixbuf = GdkPixbuf.Pixbuf.new_from_stream_at_scale(file.read(None), px, px, True, None)
    except GLib.Error:
        return None
    if not pixbuf.get_has_alpha():
        return None
    w, h, rowstride = pixbuf.get_width(), pixbuf.get_height(), pixbuf.get_rowstride()
    pixels = pixbuf.get_pixels()
    stride = cairo.ImageSurface.format_stride_for_width(cairo.FORMAT_A8, w)
    data = bytearray(stride * h)
    for row in range(h):
        data[row * stride : row * stride + w] = pixels[row * rowstride + 3 : row * rowstride + 4 * w : 4]
    return cairo.ImageSurface.create_for_data(data, cairo.FORMAT_A8, w, h, stride), data


def dashed_rect(cr, x, y, w, h, rgba: RGB, radius: float = RADIUS, width: float = 1) -> None:
    cr.save()
    cr.set_dash([4, 3])
    stroke_rect(cr, x, y, w, h, rgba, radius, width)
    cr.restore()


def lifted_shadow(cr, x, y, w, h, pal: Palette, radius=RADIUS) -> None:
    """Under an event being dragged: it floats above the others."""
    rgba = (*pal.shade[:3], pal.shade[3] / 3)
    for by in (4, 2, 1):  # spread out softly
        fill_rect(cr, x - by, y - by + 4, w + 2 * by, h + 2 * by, rgba, radius + by)


def focus_ring(cr, x, y, w, h, pal: Palette):
    stroke_rect(cr, x + 1, y + 1, w - 2, h - 2, pal.accent_bg, RADIUS, 2)


def spoken_event(occ, calendar: str = "", day_format: str = "%A") -> str:
    """How a screen reader reads an event: its title, day, time and calendar, as
    WeekView has it ("Standup, Monday 9:00 to 9:30, Work"), then where it is and
    whether it repeats. day_format: how the day is said (the weekday, by default)."""
    day = occ.start.strftime(day_format)
    if occ.is_banner:
        last = (occ.end - timedelta(microseconds=1)).date()
        if last > occ.start.date():
            when = _("{first} to {last}, all day").format(first=day, last=last.strftime(day_format))
        else:
            when = _("{day}, all day").format(day=day)
    else:
        when = _("{day} {start} to {end}").format(day=day, start=fmt_time(occ.start), end=fmt_time(occ.end))
    if isinstance(occ, TaskMark):
        if not occ.is_banner:
            day = _("{day} {time}").format(day=day, time=fmt_time(occ.start))
        return _("{title}, task, due {day}").format(title=occ.event.title, day=day)
    parts = [occ.event.title, when]
    if calendar:
        parts.append(calendar)
    if occ.event.location:
        parts.append(occ.event.location)
    if occ.is_instance:
        parts.append(_("repeats"))
    return ", ".join(parts)


def spoken_day(d: date, count: int) -> str:
    events = _("no events") if count == 0 else ngettext("{n} event", "{n} events", count).format(n=count)
    return f"{d.strftime(date_format(N_('%A, %B %-d')))}, {events}"
