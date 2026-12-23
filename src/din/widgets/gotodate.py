# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Go to Date: type a date the way you'd say it, or pick it in the month under it."""

from __future__ import annotations

from collections.abc import Callable
from contextlib import suppress
from datetime import date, datetime

from gi.repository import Adw, GLib, Gtk

from ..i18n import N_, _
from ..model.dates import date_format, month_first
from ..model.quickadd import parse
from .dialogs import FormDialog


def parse_date(text: str, today: datetime | None = None) -> date | None:
    """The day text names ("december 3", "next friday"), or None if it names none."""
    now = today or datetime.now()
    found = parse(text, now, month_first=month_first())
    if not any(kind == "date" for _a, _b, kind in found.parts):
        return None
    day = found.start.date()
    # New events are for later, so without a year "december 3" is the next one; to go
    # somewhere, it's the nearest.
    if (day - now.date()).days > 183 and str(day.year) not in text:
        with suppress(ValueError):  # February 29
            return day.replace(year=day.year - 1)
    return day


def _full(day: date) -> str:
    return day.strftime(date_format(N_("%A, %B %-d, %Y")))


def go_to_date_dialog(current: date, on_go: Callable[[date], None]) -> FormDialog:
    chosen = current
    entry = Adw.EntryRow(title=_("_Date"), use_underline=True)
    name = Gtk.Label(label=_full(current), xalign=0, margin_start=4, css_classes=["strong"])
    month = Gtk.Calendar(css_classes=["wide"])

    def show_day() -> None:
        month.handler_block(handler)
        month.select_day(GLib.DateTime.new_local(chosen.year, chosen.month, chosen.day, 0, 0, 0))
        month.handler_unblock(handler)

    def typed(_row) -> None:
        nonlocal chosen
        text = entry.get_text().strip()
        day = parse_date(text) if text else current
        dialog.set_ready(day is not None)
        name.set_label(_full(day) if day else _("Not a date Din knows"))
        if day:
            chosen = day
            show_day()

    def picked(_calendar) -> None:
        nonlocal chosen
        d = month.get_date()
        chosen = date(d.get_year(), d.get_month(), d.get_day_of_month())
        name.set_label(_full(chosen))
        dialog.set_ready(True)

    handler = month.connect("day-selected", picked)
    dialog = FormDialog(_("Go to Date"), "", [entry, name, month], _("_Go"), lambda: on_go(chosen))
    dialog.set_content_width(360)
    entry.connect("changed", typed)
    show_day()
    return dialog
