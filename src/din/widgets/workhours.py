# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Preferences: Working Hours, a row for each day of the week."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime, time, timedelta

from gi.repository import Adw, Gtk

from ..i18n import _
from ..model import workhours
from ..model.workhours import DAY, USUAL, Hours
from .draw import first_weekday, fmt_time_range
from .pickers import TimeButton

MONDAY = date(2024, 1, 1)


def of(config) -> list[Hours | None]:
    return workhours.read(config["work-hours"], config["work-start"], config["work-end"])


def weekday_name(weekday: int) -> str:
    return (MONDAY + timedelta(days=weekday)).strftime("%A")


def _clock(minutes: int) -> time:
    return time(minutes // 60 % 24, minutes % 60)


def describe(days: list[Hours | None]) -> str:
    """ "Monday to Friday, 9:00 AM – 5:00 PM"."""
    working = [i for i, day in enumerate(days) if day]
    if not working:
        return _("Every day off")
    names = []
    for first, last in workhours.runs(working):
        if last - first >= 2:
            names.append(_("{day} to {other}").format(day=weekday_name(first), other=weekday_name(last)))
        else:
            names += [weekday_name(i) for i in range(first, last + 1)]
    when = ", ".join(names)
    if len({days[i] for i in working}) > 1:
        return _("{days}, at different times").format(days=when)
    start, end = days[working[0]]
    times = fmt_time_range(*(datetime.combine(MONDAY, _clock(m)) for m in (start, end)))
    return _("{days}, {times}").format(days=when, times=times)


class WorkHoursPage(Adw.PreferencesPage):
    def __init__(self, config, on_change: Callable[[], None], narrow: bool = False):
        """narrow: short names for the days, on a phone."""
        super().__init__()
        self._config, self._on_change = config, on_change
        self._days, self._narrow = of(config), narrow
        group = Adw.PreferencesGroup()
        first = first_weekday()
        for i in range(7):
            group.add(self._row((first + i) % 7))
        self.add(group)
        note = Gtk.Box(spacing=12, margin_start=8)
        note.append(
            Gtk.Image(
                icon_name="dialog-information-symbolic",
                css_classes=["dimmed"],
                valign=Gtk.Align.START,
                accessible_role=Gtk.AccessibleRole.PRESENTATION,
            )
        )
        text = _(
            "Time outside these hours is left out when you copy your free times, "
            "and can be shaded in the day and week views."
        )
        note.append(Gtk.Label(label=text, wrap=True, xalign=0, css_classes=["caption", "dimmed"]))
        below = Adw.PreferencesGroup()
        below.add(note)
        self.add(below)

    def _row(self, weekday: int) -> Adw.ActionRow:
        hours = self._days[weekday]
        name = weekday_name(weekday)
        row = Adw.ActionRow(title=(MONDAY + timedelta(days=weekday)).strftime("%a") if self._narrow else name)
        off = Gtk.Label(label=_("Day off"), css_classes=["caption", "dimmed"])
        start, end = (TimeButton(_clock(m), lambda: changed()) for m in hours or USUAL)
        start.update_property([Gtk.AccessibleProperty.LABEL], [_("Start, {day}").format(day=name)])
        end.update_property([Gtk.AccessibleProperty.LABEL], [_("End, {day}").format(day=name)])
        works = Gtk.Switch(active=hours is not None, valign=Gtk.Align.CENTER)

        def changed(*_args) -> None:
            for widget, shown in (
                (off, not works.get_active()),
                (start, works.get_active()),
                (end, works.get_active()),
            ):
                widget.set_visible(shown)
            a, b = (t.get_time().hour * 60 + t.get_time().minute for t in (start, end))
            b = b or DAY  # until midnight
            wrong = works.get_active() and a >= b
            (end.add_css_class if wrong else end.remove_css_class)("error")
            if wrong:
                return  # not kept until it makes sense
            self._days[weekday] = (a, b) if works.get_active() else None
            stored = workhours.stored(self._days)
            if [tuple(day) for day in self._config["work-hours"]] != stored:
                self._config["work-hours"] = stored
                self._on_change()

        for widget in (off, start, end, works):
            row.add_suffix(widget)
        row.set_activatable_widget(works)
        for widget, shown in ((off, hours is None), (start, hours is not None), (end, hours is not None)):
            widget.set_visible(shown)
        works.connect("notify::active", changed)
        return row
