# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Copy My Free Times: when you're free on the next days, as text to paste in a message."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime, time, timedelta

from gi.repository import Adw, Gtk

from ..i18n import N_, _
from ..model import ical, workhours
from ..model.dates import date_format
from ..model.freetimes import Span, free_times, next_days
from ..model.workhours import USUAL, Hours
from .dialogs import FormDialog
from .draw import fmt_time_range
from .pickers import TimeButton

DAYS = [  # label, how many, only Monday to Friday
    (N_("Next 3 workdays"), 3, True),
    (N_("Next 5 workdays"), 5, True),
    (N_("Next 10 workdays"), 10, True),
    (N_("Next 7 days"), 7, False),
]
LEAST = [(N_("30 minutes"), 30), (N_("1 hour"), 60), (N_("2 hours"), 120), (N_("3 hours"), 180)]
ROOM = timedelta(minutes=15)


def as_text(free: dict[date, list[Span]], tzid: str) -> str:
    """The message: a line for each day that has free time, in tzid's time."""
    place = ical.zone_label(tzid).rsplit("/", 1)[-1]
    days: dict[date, list[str]] = {}  # there: a time can be on another day than here
    for start, end in (span for spans in free.values() for span in spans):
        start, end = ical.to_zone(start, tzid), ical.to_zone(end, tzid)
        days.setdefault(start.date(), []).append(fmt_time_range(start, end))
    lines = [
        _("{day}: {times}").format(day=day.strftime(date_format(N_("%a, %b %-d"))), times=", ".join(times))
        for day, times in days.items()
    ]
    if not lines:
        return _("I’m not free on these days.")
    return "\n".join([_("I’m free at these times ({place}):").format(place=place), "", *lines])


def free_times_dialog(
    busy: Callable[[datetime, datetime], list[Span]],
    week: list[Hours | None],
    on_copy: Callable[[str], None],
) -> FormDialog:
    """busy: the times that are taken between two moments. week: the working hours."""
    known = [hours for hours in week if hours] or [USUAL]
    opens, closes = min(start for start, _end in known), max(end for _start, end in known)
    # Midnight is no time of the same day: a day that ends then ends a minute before.
    opens, closes = (time(*divmod(min(m, 24 * 60 - 1), 60)) for m in (opens, closes))
    days = Adw.ComboRow(title=_("Days"), model=Gtk.StringList.new([_(label) for label, *_rest in DAYS]))
    least = Adw.ComboRow(title=_("At Least"), model=Gtk.StringList.new([_(label) for label, _m in LEAST]))
    least.set_selected(1)
    room = Adw.SwitchRow(title=_("Leave Room Around Events"), subtitle=_("15 minutes before and after"))
    zones, here = ical.all_tzids(), ical.local_tzid()
    if here not in zones:
        zones.insert(0, here)
    zone = Adw.ComboRow(
        title=_("Time Zone"),
        model=Gtk.StringList.new([ical.zone_label(z) for z in zones]),
        expression=Gtk.PropertyExpression.new(Gtk.StringObject, None, "string"),
        enable_search=True,
        search_match_mode=Gtk.StringFilterMatchMode.SUBSTRING,
    )
    zone.set_selected(zones.index(here))
    text = Gtk.TextView(
        wrap_mode=Gtk.WrapMode.WORD_CHAR,
        accepts_tab=False,
        top_margin=12,
        bottom_margin=12,
        left_margin=12,
        right_margin=12,
        height_request=130,
    )
    text.update_property([Gtk.AccessibleProperty.LABEL], [_("Text to Paste")])

    def update(*_args) -> None:
        _label, count, workdays = DAYS[days.get_selected()]
        dates = next_days(date.today(), count, workhours.workdays(week) if workdays else range(7))
        start = datetime.combine(dates[0], time())
        taken = busy(start - ROOM, datetime.combine(dates[-1], time()) + timedelta(days=1) + ROOM)
        between = sorted((first.get_time(), last.get_time()))
        long = timedelta(minutes=LEAST[least.get_selected()][1])
        around = ROOM if room.get_active() else timedelta()
        free = {}
        for day in dates:
            opens_at, closes_at = between
            hours = week[day.weekday()]
            if hours and between == [opens, closes]:  # not changed here: each day's own
                opens_at, closes_at = (time(*divmod(min(m, 24 * 60 - 1), 60)) for m in hours)
            free |= free_times(taken, [day], opens_at, closes_at, long, around)
        text.get_buffer().set_text(as_text(free, zones[zone.get_selected()]))

    def copy() -> None:
        buffer = text.get_buffer()
        on_copy(buffer.get_text(buffer.get_start_iter(), buffer.get_end_iter(), False))

    first, last = TimeButton(opens, update), TimeButton(closes, update)
    between = Adw.ActionRow(title=_("Between"))
    between.add_suffix(first)
    between.add_suffix(last)
    between.set_activatable_widget(first)
    for row in (days, least, zone):
        row.connect("notify::selected", update)
    room.connect("notify::active", update)
    update()

    result = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
    result.append(Gtk.Label(label=_("Text to Paste"), xalign=0, margin_start=4, css_classes=["heading"]))
    result.append(Gtk.Frame(child=text))
    note = Gtk.Box(spacing=12, margin_start=4)
    lock = Gtk.Image(icon_name="channel-secure-symbolic", valign=Gtk.Align.START, css_classes=["dimmed"])
    note.append(lock)
    note.append(
        Gtk.Label(
            label=_(
                "Nothing is shared or sent. The text is copied for you to paste wherever you like. "
                "All-day events don’t count as busy."
            ),
            xalign=0,
            wrap=True,
            css_classes=["caption", "dimmed"],
        )
    )
    return FormDialog(
        _("Copy My Free Times"), "", [days, between, least, room, zone, result, note], _("_Copy"), copy
    )
