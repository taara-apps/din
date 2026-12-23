# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""The sidebar's month: its name with arrows to the previous and next month, week
numbers, today in the accent circle, a dot under days with events, and the
selected week as a band. Built from GTK widgets and Taara's named colors
(style.css), so it follows the light and dark styles."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, timedelta

from gi.repository import Gdk, Gtk, Pango

from ..i18n import _
from ..model.dates import fmt_day
from .draw import month_weeks, row_week_number, week_start

WEEKS = 6  # rows a month can need; the ones it doesn't are hidden


def _add_months(d: date, months: int) -> date:
    index = d.year * 12 + d.month - 1 + months
    return date(index // 12, index % 12 + 1, 1)


class MiniCalendar(Gtk.Box):
    def __init__(
        self,
        on_pick: Callable[[date], None],
        marks: Callable[[date, date], set[date]] = lambda _first, _last: set(),
        week_numbers: bool = True,
    ):
        """on_pick: a day was clicked. marks(first, last): the days with events. Without
        week numbers it picks a date: one day is selected, not its week."""
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=0, css_classes=["mini-calendar"])
        self.update_property([Gtk.AccessibleProperty.LABEL], [_("Calendar")])
        self._on_pick, self._marks, self._week_numbers = on_pick, marks, week_numbers
        self._selected = date.today()
        self._shown = self._selected.replace(day=1)  # the month on display

        header = Gtk.Box(margin_start=8)
        self._month = Gtk.Label(
            xalign=0, hexpand=True, ellipsize=Pango.EllipsizeMode.END, css_classes=["mini-month"]
        )
        header.append(self._month)
        for icon, tooltip, step in (
            ("go-previous-symbolic", _("Previous Month"), -1),
            ("go-next-symbolic", _("Next Month"), 1),
        ):
            button = Gtk.Button(icon_name=icon, tooltip_text=tooltip, css_classes=["flat", "circular"])
            button.connect("clicked", lambda _b, s=step: self._move(s))
            header.append(button)
        self.append(header)
        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", self._on_key)
        self.add_controller(keys)
        self._rows = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.append(self._rows)
        self.rebuild()

    # -- what the window tells it ------------------------------------------------

    def select(self, d: date) -> None:
        """The date the window is showing: its month comes into view, its week is banded."""
        if d == self._selected and d.replace(day=1) == self._shown:
            return
        self._selected, self._shown = d, d.replace(day=1)
        self.rebuild()

    def _build(self) -> None:
        """The widgets, made once: rebuild() only changes their text and style."""
        head = Gtk.Box(css_classes=["weekdays"])
        if self._week_numbers:
            head.append(Gtk.Box(css_classes=["week-number-space"]))
        names = Gtk.Box(homogeneous=True, hexpand=True)
        self._names = [Gtk.Label(css_classes=[]) for _i in range(7)]
        for label in self._names:
            names.append(label)
        head.append(names)
        self._rows.append(head)
        self._weeks = []  # (row, week number, [day buttons])
        for _w in range(WEEKS):
            row = Gtk.Box(css_classes=["week"])
            number = Gtk.Label(valign=Gtk.Align.CENTER, css_classes=["week-number"])
            if self._week_numbers:
                row.append(number)
            cells = Gtk.Box(homogeneous=True, hexpand=True)
            buttons = []
            for _d in range(7):
                content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, valign=Gtk.Align.CENTER)
                button = Gtk.Button(child=content, halign=Gtk.Align.CENTER, css_classes=["flat", "day"])
                button.number = Gtk.Label()
                button.dot = Gtk.Box(halign=Gtk.Align.CENTER, css_classes=["mark"])
                content.append(button.number)
                content.append(button.dot)
                button.connect("clicked", lambda b: self._on_pick(b.day))
                cells.append(button)
                buttons.append(button)
            row.append(cells)
            self._rows.append(row)
            self._weeks.append((row, number, buttons))

    def rebuild(self) -> None:
        """Show the month again (after a change of month, the events, the date or the
        settings). Does nothing when what it shows is the same."""
        first = self._shown
        start = week_start(first)
        days = [start + timedelta(days=n) for n in range(7 * WEEKS)]
        marked = self._marks(days[0], days[-1] + timedelta(days=1))
        today = date.today()
        state = (first, start, self._selected, today, frozenset(marked))
        if state == getattr(self, "_state", None):
            return
        self._state = state
        if not getattr(self, "_weeks", None):
            self._build()
        self._month.set_label(first.strftime("%B %Y"))
        weeks = month_weeks(first)
        for label, d in zip(
            self._names, days[:7], strict=False
        ):  # one letter each, in the locale's language and order
            label.set_label(d.strftime("%a")[:1].upper())
            label.update_property([Gtk.AccessibleProperty.LABEL], [d.strftime("%A")])
        for w, (row, number, buttons) in enumerate(self._weeks):
            week = days[7 * w : 7 * w + 7]
            row.set_visible(w < weeks)
            (row.add_css_class if self._selected in week else row.remove_css_class)("selected")
            n = row_week_number(week[0])
            number.set_label(str(n))
            number.update_property([Gtk.AccessibleProperty.LABEL], [_("Week {n}").format(n=n)])
            for button, d in zip(buttons, week, strict=False):
                self._show_day(button, d, d in marked, today)

    def _show_day(self, button: Gtk.Button, d: date, has_events: bool, today: date) -> None:
        button.day = d
        button.number.set_label(str(d.day))
        button.dot.set_opacity(1 if has_events else 0)  # keeps its room, so numbers don't jump
        muted = d.month != self._shown.month
        (button.add_css_class if muted else button.remove_css_class)("muted")
        (button.add_css_class if d == today else button.remove_css_class)("today")
        if not self._week_numbers:
            (button.add_css_class if d == self._selected else button.remove_css_class)("picked")
        spoken = fmt_day(d)
        if d == today:
            spoken = _("Today, {day}").format(day=spoken)
        if has_events:
            spoken = _("{day}, has events").format(day=spoken)
        button.update_property([Gtk.AccessibleProperty.LABEL], [spoken])

    def focus_day(self) -> None:
        """The keyboard starts at the selected day."""
        for _row, _number, buttons in self._weeks:
            for button in buttons:
                if button.day == self._selected:
                    button.grab_focus()

    def _on_key(self, _controller, keyval: int, _code, state: Gdk.ModifierType) -> bool:
        """Page Up and Page Down: a month; with Shift, a year."""
        step = {Gdk.KEY_Page_Up: -1, Gdk.KEY_Page_Down: 1}.get(keyval)
        if step is None or self._week_numbers:  # in the sidebar they move the calendar itself
            return False
        self._move(step * (12 if state & Gdk.ModifierType.SHIFT_MASK else 1))
        return True

    def _move(self, months: int) -> None:
        self._shown = _add_months(self._shown, months)
        self.rebuild()
