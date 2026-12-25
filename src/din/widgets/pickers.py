# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""DateTimePicker: a date button that opens a month, and a time button that opens wheels."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime, time

from gi.repository import Gtk

from ..i18n import N_, _
from ..model.dates import date_format
from .draw import fmt_time, uses_12h_clock
from .letgo import weakly
from .minicalendar import MiniCalendar
from .wheel import Wheel


def fmt_date(d: date) -> str:
    """Short enough for narrow screens; the year only when it isn't this year."""
    return d.strftime(
        date_format(N_("%a, %b %-d")) if d.year == date.today().year else date_format(N_("%a, %b %-d, %Y"))
    )


class DateButton(Gtk.MenuButton):
    """Shows a date; opens a month to change it."""

    def __init__(self, d: date, on_change: Callable[[], None]):
        super().__init__(valign=Gtk.Align.CENTER, tooltip_text=_("Choose Date"), css_classes=["value"])
        self._label = Gtk.Label()
        self.set_child(self._label)  # no arrow, as with set_label()
        self._on_change = on_change
        self._month: MiniCalendar | None = None  # made when it's first opened
        self.set_popover(Gtk.Popover(has_arrow=False, css_classes=["date-picker"]))
        self.get_popover().connect("show", lambda _p: self._show_month())
        self.set_date(d)

    def let_go(self) -> None:
        """Done with: the callback keeps its dialog (see letgo.py)."""
        self._on_change = lambda: None

    def _show_month(self) -> None:
        if self._month is None:
            self._month = MiniCalendar(weakly(self._picked), week_numbers=False)
            self.get_popover().set_child(self._month)
        self._month.select(self._date)
        self._month.focus_day()

    def get_date(self) -> date:
        return self._date

    def set_date(self, d: date) -> None:
        self._date = d
        self._label.set_label(fmt_date(d))

    def _picked(self, d: date) -> None:
        self.set_date(d)
        self.get_popover().popdown()
        self._on_change()


class TimeButton(Gtk.MenuButton):
    """Shows a time; opens a wheel each for the hour and the minute, and for AM and PM on
    a 12-hour clock."""

    def __init__(self, t: time, on_change: Callable[[], None]):
        super().__init__(valign=Gtk.Align.CENTER, tooltip_text=_("Choose Time"), css_classes=["value"])
        self._label = Gtk.Label(css_classes=["numeric"])
        self.set_child(self._label)
        self._on_change = on_change
        self._time = t.replace(second=0, microsecond=0)
        self._wheels: tuple[Wheel, Wheel, Wheel | None] | None = None  # made when it's first opened
        self.set_popover(Gtk.Popover(has_arrow=False, css_classes=["time-picker"]))
        self.get_popover().connect("show", lambda _p: self._show_wheels())
        self._update_label()

    def let_go(self) -> None:
        """Done with: the callback keeps its dialog (see letgo.py)."""
        self._on_change = lambda: None

    def _show_wheels(self) -> None:
        if self._wheels is None:
            self._build()
        self._turn_wheels()
        self._wheels[0].grab_focus()

    def _build(self) -> None:
        twelve = uses_12h_clock()
        # 7:05 on a 12-hour clock, 07:05 on a 24-hour one.
        hours = Wheel(
            _("Hour"),
            [12, *range(1, 12)] if twelve else list(range(24)),
            str if twelve else "{:02d}".format,
            self._turned,
        )
        minutes = Wheel(
            _("Minute"), list(range(0, 60, 5)), "{:02d}".format, self._turned, accept=lambda n: n < 60
        )
        half = None
        if twelve:
            half = Wheel(_("AM or PM"), [0, 1], lambda n: _("PM") if n else _("AM"), self._turned, wrap=False)
        self._wheels = (hours, minutes, half)
        wheels = Gtk.Box(homogeneous=True, css_classes=["wheels"])
        for wheel in self._wheels:
            if wheel is not None:
                wheels.append(wheel)
        band = Gtk.Box(valign=Gtk.Align.CENTER, css_classes=["wheel-band"], can_target=False)
        overlay = Gtk.Overlay(child=band)
        overlay.add_overlay(wheels)
        overlay.set_measure_overlay(wheels, True)
        done = Gtk.Button(
            label=_("_Done"), use_underline=True, halign=Gtk.Align.END, css_classes=["suggested-action"]
        )
        done.connect("clicked", lambda _b: self.get_popover().popdown())
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.append(overlay)
        box.append(done)
        self.get_popover().set_child(box)
        self.get_popover().set_default_widget(done)

    def _turn_wheels(self) -> None:
        hours, minutes, half = self._wheels
        hours.set_value((self._time.hour % 12 or 12) if half else self._time.hour)
        minutes.set_value(self._time.minute)
        if half:
            half.set_value(int(self._time.hour >= 12))

    def get_time(self) -> time:
        return self._time

    def set_time(self, t: time) -> None:
        # Callers that must not react to this change guard it themselves.
        self._time = t.replace(second=0, microsecond=0)
        if self._wheels is not None:
            self._turn_wheels()
        self._update_label()
        self._on_change()

    def _update_label(self) -> None:
        self._label.set_label(fmt_time(datetime.combine(date.today(), self._time)))

    def _turned(self) -> None:
        hours, minutes, half = self._wheels
        hour = hours.get_value()
        if half:
            hour = hour % 12 + 12 * half.get_value()
        self._time = time(hour, minutes.get_value())
        self._update_label()
        self._on_change()
