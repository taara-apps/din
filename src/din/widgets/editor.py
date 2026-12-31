# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""The event editor dialog and the recurring-event scope prompt."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import date, datetime, time, timedelta
from pathlib import PurePosixPath
from urllib.parse import unquote, urlparse

from gi.repository import Adw, GLib, Gtk

from .. import places, weather
from ..i18n import N_, _, ngettext, pgettext
from ..model import ical, repeat
from ..model.dates import fmt_day
from ..model.meetings import find_meeting
from ..model.models import EVENT_COLORS, NO_RULE, Attendee, Event, Freq, Reply, Scope
from ..places import OpeningHours, Place
from ..resources import RESOURCE_BASE
from .dialogs import FormDialog, add_row, values_first
from .draw import first_weekday, fmt_time
from .ink import Ink
from .pickers import DateButton, TimeButton
from .place_search import PlaceSearch
from .style import color_css_class

FULL_HEIGHT, REPEAT_HEIGHT = 880, 470  # the dialog's, on its first page and on Repeat

# Labels are marked with N_() and translated where they're shown.
REPEAT_CHOICES = [  # label, frequency
    (N_("Never"), Freq.NONE),
    (N_("Daily"), Freq.DAILY),
    (N_("Weekly"), Freq.WEEKLY),
    (N_("Monthly"), Freq.MONTHLY),
    (N_("Yearly"), Freq.YEARLY),
]
TRAVEL_CHOICES = [
    (N_("None"), 0),
    (N_("5 minutes"), 5),
    (N_("10 minutes"), 10),
    (N_("15 minutes"), 15),
    (N_("30 minutes"), 30),
    (N_("45 minutes"), 45),
    (N_("1 hour"), 60),
    (N_("1½ hours"), 90),
    (N_("2 hours"), 120),
]
STOPS_CHOICES = [N_("Never"), N_("On a date"), N_("After a number of times")]

REMINDER_CHOICES = [
    (N_("At start time"), 0),
    (N_("5 minutes before"), 5),
    (N_("10 minutes before"), 10),
    (N_("15 minutes before"), 15),
    (N_("30 minutes before"), 30),
    (N_("1 hour before"), 60),
    (N_("2 hours before"), 120),
    (N_("1 day before"), 1440),
    (N_("1 week before"), 10080),
]


def _interval_text(freq: str, n: int) -> str:
    return {
        Freq.DAILY: ngettext("{n} day", "{n} days", n),
        Freq.WEEKLY: ngettext("{n} week", "{n} weeks", n),
        Freq.MONTHLY: ngettext("{n} month", "{n} months", n),
        Freq.YEARLY: ngettext("{n} year", "{n} years", n),
    }.get(freq, "").format(n=n)


@dataclass
class CalendarChoice:
    uid: str
    name: str
    color: str


def reminder_label(minutes: int, start: datetime | None = None) -> str:
    """start: when the event begins, for one at its own time: "3 days before, 9:00 AM"."""
    for label, value in REMINDER_CHOICES:
        if value == minutes:
            return _(label)
    if start and minutes % 1440 and (minutes > 1440 or start.time() == time()):
        at = start - timedelta(minutes=minutes)
        n = (start.date() - at.date()).days
        return ngettext("{n} day before, {time}", "{n} days before, {time}", n).format(n=n, time=fmt_time(at))
    if minutes % 1440 == 0:
        n = minutes // 1440
        return ngettext("{n} day before", "{n} days before", n).format(n=n)
    if minutes % 60 == 0:
        n = minutes // 60
        return ngettext("{n} hour before", "{n} hours before", n).format(n=n)
    return ngettext("{n} minute before", "{n} minutes before", minutes).format(n=minutes)


UNITS = [  # of a reminder's time; the longest is four weeks
    (N_("Minutes"), 1, 24 * 60),
    (N_("Hours"), 60, 7 * 24),
    (N_("Days"), 1440, 28),
    (N_("Weeks"), 7 * 1440, 4),
]


def reminder_minutes(start: datetime, count: int, unit: int, at: time) -> int:
    """How long before start a reminder is: count of UNITS[unit], and for days and weeks
    at that time of the day."""
    minutes = count * UNITS[unit][1]
    if minutes % 1440 or unit < 2:
        return minutes
    then = datetime.combine(start.date() - timedelta(minutes=minutes), at)
    return round((start - then).total_seconds() / 60)


def custom_reminder_dialog(start: datetime, all_day: bool, on_add: Callable[[int], None]) -> FormDialog:
    """A reminder at a time of your own: how long before, and for days when that day."""
    count = Adw.SpinRow.new_with_range(1, UNITS[2][2], 1)
    count.set_title(_("How Long Before"))
    count.set_value(3)
    unit = Adw.ComboRow(title=_("Unit"), model=Gtk.StringList.new([_(name) for name, *_rest in UNITS]))
    unit.set_selected(2)
    at = Adw.ActionRow(title=pgettext("a reminder's time of day", "At"))
    line = Gtk.Box(spacing=12, margin_start=12)
    line.append(Gtk.Image(icon_name="alarm-symbolic", accessible_role=Gtk.AccessibleRole.PRESENTATION))
    sentence = Gtk.Label(xalign=0, wrap=True)
    line.append(sentence)

    def minutes() -> int:
        return reminder_minutes(start, int(count.get_value()), unit.get_selected(), clock.get_time())

    def update(*_args) -> None:
        at.set_visible(unit.get_selected() >= 2)
        then = start - timedelta(minutes=minutes())
        day = fmt_day(then)
        sentence.set_label(_("{day} at {time}").format(day=day, time=fmt_time(then)))

    def on_unit(*_args) -> None:
        count.get_adjustment().set_upper(UNITS[unit.get_selected()][2])
        update()

    clock = TimeButton(time(9) if all_day else start.time(), update)
    at.add_suffix(clock)
    at.set_activatable_widget(clock)
    count.connect("notify::value", update)
    unit.connect("notify::selected", on_unit)
    update()
    return FormDialog(_("Reminder"), "", [count, unit, at, line], _("_Add"), lambda: on_add(minutes()))


def link_label(uri: str) -> tuple[str, str]:
    """A short title and a subtitle for a link or attached file."""
    parsed = urlparse(uri)
    if parsed.scheme == "file":
        path = PurePosixPath(unquote(parsed.path))
        return path.name or str(path), str(path.parent)
    host = parsed.netloc or parsed.scheme
    rest = unquote(parsed.path).strip("/")
    return (rest.rsplit("/", 1)[-1] or host), host


def normalize_link(text: str) -> str | None:
    """A usable link from what someone typed, or None."""
    text = text.strip()
    if not text or " " in text:
        return None
    if urlparse(text).scheme in ("http", "https", "mailto", "file", "ftp", "tel"):
        return text
    return f"https://{text}" if "." in text else None


# An email address, without what doesn't belong in one (separators, quotes, brackets).
EMAIL = re.compile(r"[^@\s;,:\"<>()\[\]\\]+@[^@\s;,:\"<>()\[\]\\]+\.[^@\s;,:\"<>()\[\]\\]+")
# Links open in their app at once; any other kind asks first. Events can come from
# anyone (an invitation), and an address can start an app ("ssh:", "smb:", "steam:"…) or
# open any file on the computer ("file:").
SAFE_SCHEMES = {"http", "https", "mailto", "tel", "ftp", "maps"}
REPLY_TEXTS = {  # an attendee's answer: what the row says, and its icon
    Reply.YES: (N_("Going"), "object-select-symbolic"),
    Reply.MAYBE: (N_("Maybe"), "dialog-question-symbolic"),
    Reply.NO: (N_("Not going"), "window-close-symbolic"),
    Reply.DELEGATED: (N_("Sent someone else"), "avatar-default-symbolic"),
    Reply.NONE: (N_("No reply yet"), "avatar-default-symbolic"),
}


def open_uri(uri: str, parent: Gtk.Widget, fallback: str | None = None) -> None:
    """Open a link in the default app; try fallback if nothing handles it. Links
    that aren't web, email, phone or map links ask first."""

    def done(launcher, result):
        try:
            launcher.launch_finish(result)
        except GLib.Error:
            if fallback:
                open_uri(fallback, parent)

    def launch():
        Gtk.UriLauncher(uri=uri).launch(parent.get_root(), None, done)

    if (GLib.Uri.peek_scheme(uri) or "") in SAFE_SCHEMES:
        launch()
        return
    alert = Adw.AlertDialog(
        heading=_("Open This Link?"),
        body=_("“{link}” opens in another app. Only open links you trust.").format(link=uri),
    )
    alert.add_response("cancel", _("_Cancel"))
    alert.add_response("open", _("_Open"))
    alert.set_close_response("cancel")
    alert.connect("response", lambda _a, response: response == "open" and launch())
    alert.present(parent)


# "The second Tuesday": ordinals with the weekday, so languages can reorder them.
ORDINALS = {
    1: N_("The first {weekday}"),
    2: N_("The second {weekday}"),
    3: N_("The third {weekday}"),
    4: N_("The fourth {weekday}"),
    5: N_("The fifth {weekday}"),
    -1: N_("The last {weekday}"),
}


def _week_of_month(d: date) -> tuple[int, bool]:
    """Which occurrence of its weekday d is in its month, and whether it's the last."""
    n = (d.day - 1) // 7 + 1
    return n, (d + timedelta(days=7)).month != d.month


def overlap_text(titles: list[str]) -> str:
    """ "Overlaps with “Client call”", for the events already at a time."""
    if len(titles) == 1:
        return _("Overlaps with “{title}”").format(title=titles[0])
    return ngettext(
        "Overlaps with “{title}” and {n} more",
        "Overlaps with “{title}” and {n} more",
        len(titles) - 1,
    ).format(title=titles[0], n=len(titles) - 1)


@Gtk.Template(resource_path=f"{RESOURCE_BASE}/ui/editor.ui")
class EventEditor(Adw.Dialog):
    __gtype_name__ = "DinEventEditor"

    header: Adw.HeaderBar = Gtk.Template.Child()
    cancel_button: Gtk.Button = Gtk.Template.Child()
    save_button: Gtk.Button = Gtk.Template.Child()
    readonly_banner: Adw.Banner = Gtk.Template.Child()
    title_row: Adw.EntryRow = Gtk.Template.Child()
    location_row: Adw.EntryRow = Gtk.Template.Child()
    map_button: Gtk.Button = Gtk.Template.Child()
    weather_row: Adw.ActionRow = Gtk.Template.Child()
    weather_icon: Gtk.Image = Gtk.Template.Child()
    hours_row: Adw.ActionRow = Gtk.Template.Child()
    hours_icon: Gtk.Image = Gtk.Template.Child()
    meeting_row: Adw.ActionRow = Gtk.Template.Child()
    show_as_row: Adw.ComboRow = Gtk.Template.Child()
    guests_group: Adw.PreferencesGroup = Gtk.Template.Child()
    private_row: Adw.SwitchRow = Gtk.Template.Child()
    count_down_row: Adw.SwitchRow = Gtk.Template.Child()
    join_button: Gtk.Button = Gtk.Template.Child()
    overlap_row: Adw.ActionRow = Gtk.Template.Child()
    travel_row: Adw.ComboRow = Gtk.Template.Child()
    travel_minutes_row: Adw.SpinRow = Gtk.Template.Child()
    links_group: Adw.PreferencesGroup = Gtk.Template.Child()
    add_link_row: Adw.ActionRow = Gtk.Template.Child()
    attach_row: Adw.ActionRow = Gtk.Template.Child()
    all_day_row: Adw.SwitchRow = Gtk.Template.Child()
    start_row: Adw.ActionRow = Gtk.Template.Child()
    end_row: Adw.ActionRow = Gtk.Template.Child()
    tz_row: Adw.ComboRow = Gtk.Template.Child()
    nav: Adw.NavigationView = Gtk.Template.Child()
    event_page: Adw.NavigationPage = Gtk.Template.Child()
    repeat_summary_row: Adw.ActionRow = Gtk.Template.Child()
    repeat_sentence: Gtk.Label = Gtk.Template.Child()
    repeat_row: Adw.ComboRow = Gtk.Template.Child()
    interval_row: Adw.SpinRow = Gtk.Template.Child()
    weekday_row: Adw.PreferencesRow = Gtk.Template.Child()
    weekday_box: Gtk.Box = Gtk.Template.Child()
    monthly_row: Adw.ComboRow = Gtk.Template.Child()
    ends_row: Adw.ComboRow = Gtk.Template.Child()
    until_row: Adw.ActionRow = Gtk.Template.Child()
    count_row: Adw.SpinRow = Gtk.Template.Child()
    reminders_group: Adw.PreferencesGroup = Gtk.Template.Child()
    add_reminder_row: Adw.ActionRow = Gtk.Template.Child()
    calendar_row: Adw.ComboRow = Gtk.Template.Child()
    color_box: Adw.WrapBox = Gtk.Template.Child()
    notes_view: Gtk.TextView = Gtk.Template.Child()
    delete_group: Adw.PreferencesGroup = Gtk.Template.Child()
    delete_row: Adw.ButtonRow = Gtk.Template.Child()
    template_group: Adw.PreferencesGroup = Gtk.Template.Child()
    template_row: Adw.ButtonRow = Gtk.Template.Child()

    def __init__(
        self,
        event: Event,
        *,
        heading: str,
        calendars: list[CalendarChoice],
        on_save: Callable[[Event], None],
        on_delete: Callable[[], None] | None = None,
        calendar_color: str | None = None,
        new: bool = False,
        overlaps: Callable[[datetime, datetime], list[str]] | None = None,
        online: bool = False,
        near: tuple[float, float] | None = None,
        me: Callable[[str | None], str | None] | None = None,
        on_count_down: Callable[[bool], None] | None = None,
        on_template: Callable[[Event, Gtk.Widget], None] | None = None,
        on_times: Callable[[tuple[datetime, datetime] | None], None] | None = None,
        find_time: Callable[..., Adw.NavigationPage] | None = None,
    ):
        """online: look up the location (suggestions, forecast, opening hours);
        near: where to look first. me(calendar uid): your email in that calendar's
        account, for invitations (None where it can't send any). on_count_down: for an
        event that's there already: "Count Down" (Event.counted) was turned on or off. on_template: Save as
        Template…, with the event as it is in the editor and what to show a dialog on.
        on_times: when the event would be, now and after each change (None: all day).
        find_time: makes the page with times that suit the guests (Window._find_time)."""
        super().__init__(title=heading)
        self.event_page.set_title(heading)
        self.repeat_summary_row.connect("activated", lambda _r: self.nav.push_by_tag("repeat"))
        self._growing = Adw.TimedAnimation.new(
            self, 0, 0, 220, Adw.PropertyAnimationTarget.new(self, "content-height")
        )
        self.nav.connect("notify::visible-page", lambda *_args: self._fit_page())
        self._overlaps, self._on_times, self._find_time = overlaps, on_times, find_time
        self._online, self._near = online, near
        self._geo, self._place = event.geo, event.place  # where the location is, when known
        self._place_timer = 0
        self._place_generation = 0  # to drop answers about an older location or time
        self._links: list[str] = list(event.attachments)
        self._link_rows: list[Adw.ActionRow] = []
        self._event = event
        self._on_save = on_save
        self._on_delete = on_delete
        self._loading = True
        self._readonly = event.readonly
        self._tzid = event.tzid or ical.local_tzid()
        self._monthly_options: list = []
        self._weekday_buttons: list[Gtk.ToggleButton] = []
        self._reminder_rows: list[Adw.ComboRow] = []

        self.cancel_button.connect("clicked", lambda _b: self.close())
        self.save_button.connect("clicked", lambda _b: self._save())
        if new:
            self.save_button.set_label(_("_Add"))
        if self._readonly:
            # Nothing to save: just the standard close button.
            self.cancel_button.set_visible(False)
            self.save_button.set_visible(False)
            self.header.set_show_end_title_buttons(True)
            self.readonly_banner.set_revealed(True)
        else:
            self.set_default_widget(self.save_button)
            self.set_focus(self.title_row)

        self.title_row.set_text(event.title)
        self.location_row.set_text(event.location)
        self._setup_schedule(event)
        self._setup_repeat(event)
        for minutes in event.reminders:
            self._add_reminder(minutes)
        self.add_reminder_row.connect("activated", lambda _r: self._add_reminder(10))
        self._setup_calendar(event, calendars, calendar_color)
        # Guests: who's invited, their answers, and yours.
        self._me_for = me or (lambda _uid: None)
        event.load_people()
        self._organizer = event.organizer
        self._attendees = [replace(a) for a in event.attendees]
        self._guest_rows: list[Gtk.Widget] = []
        self.calendar_row.connect("notify::selected", lambda *_args: self._show_guests())
        self._show_guests()
        self.notes_view.get_buffer().set_text(event.notes)
        self.show_as_row.set_selected(2 if event.tentative else 0 if event.busy else 1)
        self.private_row.set_active(event.private)
        self._new, self._on_count_down = new, on_count_down
        self.count_down_row.set_active(event.counted)
        if self._readonly:  # it's not part of the event, so this works, at once
            self.count_down_row.connect(
                "notify::active", lambda row, _p: on_count_down and on_count_down(row.get_active())
            )
        # A video meeting link anywhere in the event: a Join button.
        self._meeting_url = ""
        self.join_button.connect("clicked", lambda _b: open_uri(self._meeting_url, self))
        self.location_row.connect("changed", lambda *_args: self._update_meeting())
        self.notes_view.get_buffer().connect("changed", lambda *_args: self._update_meeting())
        self.delete_group.set_visible(bool(on_delete) and not self._readonly)
        self.delete_row.connect("activated", lambda _r: self._delete())
        self.template_group.set_visible(bool(on_template) and not self._readonly)
        self.template_row.connect("activated", lambda _r: on_template(self.result_event(), self))
        self.map_button.connect("clicked", lambda _b: self._show_map())
        self.location_row.connect("changed", lambda *_args: self._update_map_button())
        self._update_map_button()
        self._place_search = None
        if online and not self._readonly:
            self._place_search = PlaceSearch(
                self.location_row,
                self._on_place_picked,
                near=lambda: self._near,
                enabled=lambda: self._online,
            )
        self.location_row.connect("changed", lambda *_args: self._on_location_typed())
        self.add_link_row.connect("activated", lambda _r: self._ask_link())
        self.attach_row.connect("activated", lambda _r: self._ask_file())
        if event.url:
            self._add_link_row(event.url, removable=False)
        for uri in self._links:
            self._add_link_row(uri)
        self._update_meeting()

        # As shown in the pickers: an all-day end is the last day itself, not the day after.
        self._duration = self._end() - self._start()
        self._loading = False
        self._update_repeat_rows()  # first: what follows reads the rule from them
        self._on_all_day_changed()
        self._initial_rule = self._rule()  # to tell whether the repeat rule was changed
        self._validate()
        self._initial = self.result_event()
        if self._readonly:
            self._make_readonly()
        else:
            confirm_discard(
                self,
                self.result_event,
                _("Discard Event?") if new else _("Discard Changes?"),
                _("The new event won’t be added.")
                if new
                else _("Your changes to this event won’t be saved."),
            )

    def _fit_page(self) -> None:
        """The Repeat page is short: the dialog is as tall as it needs, and grows back."""
        full = self.nav.get_visible_page().get_tag() != "repeat"
        self._growing.set_value_from(self.get_content_height())
        self._growing.set_value_to(FULL_HEIGHT if full else REPEAT_HEIGHT)
        self._growing.play()

    def _make_readonly(self) -> None:
        """Nothing can be changed, but links and the map still open."""
        for row in (self.title_row, self.location_row):
            row.set_editable(False)
        self.notes_view.set_editable(False)
        for widget in (
            self.all_day_row,
            self.start_row,
            self.end_row,
            self.tz_row,
            self.travel_row,
            self.travel_minutes_row,
            self.repeat_row,
            self.interval_row,
            self.weekday_row,
            self.monthly_row,
            self.ends_row,
            self.until_row,
            self.count_row,
            self.reminders_group,
            self.calendar_row,
            self.color_box,
            self.show_as_row,
            self.private_row,
        ):
            widget.set_sensitive(False)
        self.add_link_row.set_visible(False)
        self.attach_row.set_visible(False)
        self.links_group.set_visible(bool(self._link_rows))

    # -- setup --------------------------------------------------------------------

    def _there(self, at: datetime) -> datetime:
        """A time here, in the event's time zone."""
        return ical.to_zone(at, self._tzid, self._event.zone)

    def _here(self, at: datetime) -> datetime:
        """A time in the event's time zone, here."""
        return ical.from_zone(at, self._tzid, self._event.zone)

    def _setup_schedule(self, ev: Event) -> None:
        self.all_day_row.set_active(ev.all_day)
        self.all_day_row.connect("notify::active", lambda *_args: self._on_all_day_changed(toggled=True))

        # The pickers show wall-clock time in the event's time zone.
        start = ev.start if ev.all_day else self._there(ev.start)
        end = ev.end if ev.all_day else self._there(ev.end)
        if ev.all_day:  # stored exclusive (midnight after the last day), shown inclusive
            end = max(end - timedelta(days=1), start)
        self._start_date, self._start_time = self._when(self.start_row, start, self._on_start_changed)
        self._end_date, self._end_time = self._when(self.end_row, end, self._on_end_changed)

        # The presets, then "Custom…", which shows a row to type any number of minutes.
        values = [v for _label, v in TRAVEL_CHOICES]
        self._travel_values = values
        self.travel_row.set_model(
            Gtk.StringList.new([_(label) for label, _v in TRAVEL_CHOICES] + [_("Custom…")])
        )
        if ev.travel_minutes in values:
            self.travel_row.set_selected(values.index(ev.travel_minutes))
        else:
            self.travel_minutes_row.set_value(ev.travel_minutes)
            self.travel_row.set_selected(len(values))
        self._on_travel_changed()
        self.travel_row.connect("notify::selected", lambda *_args: self._on_travel_changed(True))

        zones = ical.all_tzids()
        if self._tzid not in zones:
            zones.insert(0, self._tzid)
        self._zones = zones
        self.tz_row.set_model(Gtk.StringList.new([ical.zone_label(z) for z in zones]))
        self.tz_row.set_expression(Gtk.PropertyExpression.new(Gtk.StringObject, None, "string"))
        self.tz_row.set_selected(zones.index(self._tzid))
        self.tz_row.connect("notify::selected", lambda *_args: self._on_tz_changed())

    @staticmethod
    def _when(row: Adw.ActionRow, dt: datetime, on_change):
        date_button = DateButton(dt.date(), on_change)
        time_button = TimeButton(dt.time(), on_change)
        row.add_suffix(date_button)
        row.add_suffix(time_button)
        row.set_activatable_widget(date_button)  # the row's mnemonic opens the date picker
        return date_button, time_button

    def _setup_repeat(self, ev: Event) -> None:
        self._custom_rule = ev.rrule_extra if ev.freq == Freq.NONE else ""
        labels = [_(c[0]) for c in REPEAT_CHOICES]
        if self._custom_rule:
            labels.append(_("Custom (Kept as Is)"))
        self.repeat_row.set_model(Gtk.StringList.new(labels))
        if self._custom_rule:
            self.repeat_row.set_selected(len(REPEAT_CHOICES))
        else:
            self.repeat_row.set_selected(next(i for i, c in enumerate(REPEAT_CHOICES) if c[1] == ev.freq))
        self.repeat_row.connect("notify::selected", lambda *_args: self._on_freq_changed())
        self.interval_row.set_value(ev.interval)
        self.interval_row.set_numeric(False)
        self.interval_row.connect("output", self._write_interval)
        focus = Gtk.EventControllerFocus()
        self._typing_interval = False
        focus.connect("enter", lambda _c: self._type_interval(True))
        focus.connect("leave", lambda _c: GLib.idle_add(self._type_interval, False))
        self.interval_row.add_controller(focus)
        self.interval_row.connect("notify::value", lambda *_args: self._update_repeat_rows())

        chosen = {d for d, n in ev.byday if n == 0} or {ev.start.weekday()}
        monday = date(2026, 9, 21)  # any Monday, just for day names
        self._weekday_buttons = []
        for i in range(7):
            wd = (i + first_weekday()) % 7
            day = monday + timedelta(days=wd)
            button = Gtk.ToggleButton(
                label=day.strftime("%a")[:1].upper(),
                active=wd in chosen,
                tooltip_text=day.strftime("%A"),
                halign=Gtk.Align.CENTER,
                css_classes=["circular", "weekday"],
            )
            button.update_property([Gtk.AccessibleProperty.LABEL], [day.strftime("%A")])
            button.weekday = wd
            button.connect("toggled", lambda *_args: self._validate())
            self._weekday_buttons.append(button)
            self.weekday_box.append(button)

        self._initial_monthly = [b for b in ev.byday if b[1] != 0]
        self.ends_row.set_model(Gtk.StringList.new([_(c) for c in STOPS_CHOICES]))
        self.ends_row.set_selected(2 if ev.count else 1 if ev.until else 0)
        self.ends_row.connect("notify::selected", lambda *_args: self._update_repeat_rows())
        self._until_date = DateButton(
            ev.until or (ev.start + timedelta(days=90)).date(), self._update_repeat_sentence
        )
        self.until_row.add_suffix(self._until_date)
        self.until_row.set_activatable_widget(self._until_date)
        self.count_row.set_value(ev.count or 10)
        self.count_row.connect("notify::value", lambda *_args: self._update_repeat_sentence())

    def _add_reminder(self, minutes: int) -> None:
        row = Adw.ComboRow(title=_("Reminder"))
        self._fill_reminder(row, minutes)
        row.connect("notify::selected", lambda *_args: self._on_reminder_picked(row))
        remove = Gtk.Button(
            icon_name="window-close-symbolic",
            valign=Gtk.Align.CENTER,
            tooltip_text=_("Remove Reminder"),
            css_classes=["flat"],
        )
        remove.connect("clicked", lambda _b: self._remove_reminder(row))
        row.add_suffix(remove)
        # Keep "Add Reminder" last.
        self.reminders_group.remove(self.add_reminder_row)
        self.reminders_group.add(row)
        self.reminders_group.add(self.add_reminder_row)
        self._reminder_rows.append(row)
        values_first(row)

    def _fill_reminder(self, row: Adw.ComboRow, minutes: int) -> None:
        """The usual times, this one if it's another, and Custom…"""
        row.minutes, row.filling = minutes, True
        row.values = [v for _label, v in REMINDER_CHOICES]
        if minutes not in row.values:
            row.values.append(minutes)
        labels = [reminder_label(v, self._starts()) for v in row.values]
        row.set_model(Gtk.StringList.new([*labels, _("Custom…")]))
        row.set_selected(row.values.index(minutes))
        row.filling = False

    def _on_reminder_picked(self, row: Adw.ComboRow) -> None:
        if row.filling:
            return
        if row.get_selected() < len(row.values):
            row.minutes = row.values[row.get_selected()]
            return
        # Not right now: the row is still busy with its list, and replacing it crashes GTK.
        GLib.idle_add(self._ask_reminder, row)

    def _ask_reminder(self, row: Adw.ComboRow) -> None:
        self._fill_reminder(row, row.minutes)  # as it was, unless one is chosen
        dialog = custom_reminder_dialog(
            self._starts(), self.all_day_row.get_active(), lambda minutes: self._fill_reminder(row, minutes)
        )
        dialog.present(self)

    def _relabel_reminders(self) -> None:
        """Reminders for a time of the day say which: that follows the event's start."""
        for row in self._reminder_rows:
            self._fill_reminder(row, row.minutes)

    def _starts(self) -> datetime:
        """When reminders count from: an all-day event starts at midnight."""
        if self.all_day_row.get_active():
            return datetime.combine(self._start_date.get_date(), time())
        return self._start()

    def _busy(self) -> bool:
        """Tentative doesn't say either way: it stays as it was."""
        chosen = self.show_as_row.get_selected()
        return self._event.busy if chosen == 2 else chosen == 0

    def _remove_reminder(self, row: Adw.ComboRow) -> None:
        self._reminder_rows.remove(row)
        self.reminders_group.remove(row)

    def _setup_calendar(self, ev: Event, calendars: list[CalendarChoice], calendar_color: str | None) -> None:
        if ev.calendar and ev.calendar not in [c.uid for c in calendars]:
            calendars = calendars + [
                CalendarChoice(ev.calendar, _("Read-only calendar"), calendar_color or EVENT_COLORS[-1][1])
            ]
        self._calendar_choices = calendars
        self.calendar_row.set_model(Gtk.StringList.new([c.name for c in calendars]))
        uids = [c.uid for c in calendars]
        self.calendar_row.set_selected(uids.index(ev.calendar) if ev.calendar in uids else 0)

        self._color = ev.color
        default = Gtk.ToggleButton(
            tooltip_text=_("Calendar Color"),
            active=ev.color is None,
            css_classes=["event-color", color_css_class(calendar_color or EVENT_COLORS[0][1])],
        )
        default.connect("toggled", self._on_color_toggled, None)
        self._on_color_toggled(default, None)
        self.color_box.append(default)
        colors = list(EVENT_COLORS)
        if ev.color and ev.color not in (c[1] for c in colors):
            colors.append((N_("Custom"), ev.color))
        for name, hex_color in colors:
            button = Gtk.ToggleButton(
                tooltip_text=_(name),
                active=hex_color == ev.color,
                group=default,
                css_classes=["event-color", color_css_class(hex_color)],
            )
            button.connect("toggled", self._on_color_toggled, hex_color)
            self._on_color_toggled(button, hex_color)
            self.color_box.append(button)

    # -- location and links -------------------------------------------------------

    # -- guests ---------------------------------------------------------------------

    def _me(self) -> str | None:
        return self._me_for(self._calendar_choices[self.calendar_row.get_selected()].uid)

    def _can_invite(self) -> bool:
        """Only in an account that sends invitations, and only to your own events."""
        me = self._me()
        return not self._readonly and me is not None and (self._organizer is None or self._organizer.is_(me))

    def _show_guests(self) -> None:
        for row in self._guest_rows:
            self.guests_group.remove(row)
        self._guest_rows = []
        me, can_invite = self._me(), self._can_invite()
        probe = Event(
            "", datetime.now(), datetime.now(), organizer=self._organizer, attendees=self._attendees
        )
        my_reply = probe.my_reply(me)
        self.guests_group.set_visible(bool(self._attendees) or can_invite)
        self.guests_group.set_description(
            _("Your calendar’s account sends the invitations when you’re done.") if can_invite else None
        )

        if my_reply is not None and not self._readonly:  # someone else invited you
            going = Adw.ActionRow(title=_("Going?"))
            answers = Adw.ToggleGroup(valign=Gtk.Align.CENTER, css_classes=["round"])
            for name, label in ((Reply.YES, _("Yes")), (Reply.MAYBE, _("Maybe")), (Reply.NO, _("No"))):
                answers.add(Adw.Toggle(name=name, label=label))
            if my_reply in (Reply.YES, Reply.MAYBE, Reply.NO):
                answers.set_active_name(my_reply)
            else:  # not answered yet: none of them
                answers.set_active(Gtk.INVALID_LIST_POSITION)
            answers.connect("notify::active-name", lambda g, _p: self._reply(g.get_active_name()))
            going.add_suffix(Ink(answers, valign=Gtk.Align.CENTER))
            self._add_guest_row(going)

        organizer = self._organizer
        if organizer is not None and self._attendees:
            role = _("Organizer") + (" · " + _("You") if organizer.is_(me) else "")
            self._add_guest_row(self._person_row(organizer, role, "avatar-default-symbolic"))
        for person in self._attendees:
            if organizer is not None and person.is_(organizer.email):
                continue  # listed as the organizer
            text, icon = REPLY_TEXTS.get(person.reply, REPLY_TEXTS[Reply.NONE])
            status = _(text) + (" · " + _("You") if person.is_(me) else "")
            row = self._person_row(person, status, icon)
            if can_invite:
                remove = Gtk.Button(
                    icon_name="window-close-symbolic",
                    valign=Gtk.Align.CENTER,
                    tooltip_text=_("Remove Guest"),
                    css_classes=["flat"],
                )
                remove.connect("clicked", lambda _b, who=person: self._remove_guest(who))
                row.add_suffix(remove)
            self._add_guest_row(row)
        if can_invite:
            self._add_guest_row(add_row(_("_Add Guest…"), "contact-new-symbolic", self._ask_guest))
        self._find_row = None
        if can_invite and self._find_time and self._others():
            self._find_row = Adw.ActionRow(
                title=_("_Find a Time"),
                subtitle=_("Asks your calendar’s account when your guests are free"),
                use_underline=True,
                activatable=True,
                visible=not self.all_day_row.get_active(),
            )
            self._find_row.add_suffix(
                Gtk.Image(icon_name="go-next-symbolic", accessible_role=Gtk.AccessibleRole.PRESENTATION)
            )
            self._find_row.connect("activated", lambda _r: self._show_times())
            self._add_guest_row(self._find_row)

    def _others(self) -> dict[str, str]:
        """The guests but you: their names, by address in small letters."""
        me = self._me()
        return {a.email.casefold(): a.label for a in self._attendees if not a.is_(me)}

    def _show_times(self) -> None:
        """Find a Time: a page with the times that suit everyone."""
        notes = []
        if self._freq() != Freq.NONE:
            notes.append(_("Only the first time is checked, not the times it repeats."))
        if self._tzid != ical.local_tzid():
            notes.append(_("These are times where you are, not in the event’s time zone."))
        start, end = (self._here(at) for at in (self._start(), self._end()))
        self.nav.push(
            self._find_time(
                self._calendar_choices[self.calendar_row.get_selected()].uid,
                self._event.uid,
                (self._event.start, self._event.end),
                {a.email.casefold() for a in self._event.attendees if a.reply != Reply.NO},
                self._others(),
                start.date(),
                max(end - start, timedelta(0)),
                self._take_time,
                notes,
            )
        )

    def _take_time(self, start: datetime) -> None:
        """A time was chosen: the event moves there, as long as it was."""
        start = self._there(start)
        self._loading = True
        self._start_date.set_date(start.date())
        self._start_time.set_time(start.time())
        self._loading = False
        self._on_start_changed()  # the end follows
        self.nav.pop()

    def _add_guest_row(self, row: Gtk.Widget) -> None:
        self.guests_group.add(row)
        self._guest_rows.append(row)

    def _person_row(self, person: Attendee, status: str, icon: str) -> Adw.ActionRow:
        row = Adw.ActionRow(
            title=person.label,
            subtitle=status,
            use_markup=False,
            tooltip_text=person.email if person.name else None,
        )
        row.add_prefix(Adw.Avatar(size=32, text=person.label, show_initials=True))
        row.add_suffix(
            Gtk.Image(icon_name=icon, css_classes=["dimmed"], accessible_role=Gtk.AccessibleRole.PRESENTATION)
        )
        return row

    def _reply(self, answer: str | None) -> None:
        me = self.attendee_me()
        if me is not None and answer:
            me.reply = answer

    def attendee_me(self) -> Attendee | None:
        me = self._me()
        return next((a for a in self._attendees if a.is_(me)), None)

    def _remove_guest(self, person: Attendee) -> None:
        self._attendees = [a for a in self._attendees if a is not person]
        self._show_guests()

    def _ask_guest(self) -> None:
        email = Adw.EntryRow(
            title=_("_Email Address"),
            use_underline=True,
            activates_default=True,
            input_purpose=Gtk.InputPurpose.EMAIL,
        )
        name = Adw.EntryRow(
            title=_("_Name (Optional)"),
            use_underline=True,
            activates_default=True,
            input_purpose=Gtk.InputPurpose.NAME,
        )

        def valid() -> bool:
            address = email.get_text().strip()
            return EMAIL.fullmatch(address) is not None and not any(a.is_(address) for a in self._attendees)

        def add():
            if valid():
                self._attendees.append(Attendee(email.get_text().strip(), name.get_text().strip()))
                self._show_guests()

        dialog = FormDialog(
            _("Add Guest"),
            _("They’ll get an invitation from your calendar’s account."),
            [email, name],
            _("_Add"),
            add,
        )
        dialog.set_ready(False)
        email.connect("changed", lambda _e: dialog.set_ready(valid()))
        dialog.present(self)
        email.grab_focus()

    def _update_meeting(self) -> None:
        buffer = self.notes_view.get_buffer()
        notes = buffer.get_text(buffer.get_start_iter(), buffer.get_end_iter(), False)
        probe = Event(
            title="",
            start=datetime.now(),
            end=datetime.now(),
            url=self._event.url,
            location=self.location_row.get_text(),
            notes=notes,
            attachments=list(self._links),
        )
        meeting = find_meeting(probe)
        self.meeting_row.set_visible(meeting is not None)
        if meeting:
            self._meeting_url = meeting.url
            self.meeting_row.set_title(meeting.service)
            self.meeting_row.set_tooltip_text(meeting.url)

    def _update_map_button(self) -> None:
        place = self.location_row.get_text().strip()
        # A place, not a meeting link or other web address: those don't go on a map.
        self.map_button.set_visible(bool(place) and "://" not in place)

    def _show_map(self) -> None:
        place = self.location_row.get_text().strip()
        query = GLib.Uri.escape_string(place, None, False)
        # GNOME Maps if installed, otherwise OpenStreetMap in the browser.
        open_uri(f"maps:q={query}", self, fallback=f"https://www.openstreetmap.org/search?query={query}")

    def _add_link_row(self, uri: str, removable: bool = True) -> None:
        title, subtitle = link_label(uri)
        row = Adw.ActionRow(
            title=title, subtitle=subtitle, use_markup=False, activatable=True, tooltip_text=uri
        )
        row.add_prefix(
            Gtk.Image(
                icon_name="mail-attachment-symbolic" if uri.startswith("file:") else "insert-link-symbolic",
                accessible_role=Gtk.AccessibleRole.PRESENTATION,
            )
        )
        row.connect("activated", lambda _r: open_uri(uri, self))
        row.add_suffix(
            Gtk.Image(icon_name="adw-external-link-symbolic", accessible_role=Gtk.AccessibleRole.PRESENTATION)
        )
        if removable and not self._readonly:
            remove = Gtk.Button(
                icon_name="window-close-symbolic",
                valign=Gtk.Align.CENTER,
                tooltip_text=_("Remove Link"),
                css_classes=["flat"],
            )
            remove.connect("clicked", lambda _b: self._remove_link(row, uri))
            row.add_suffix(remove)
        # Keep the "add" buttons last.
        for button in (self.add_link_row, self.attach_row):
            self.links_group.remove(button)
        self.links_group.add(row)
        for button in (self.add_link_row, self.attach_row):
            self.links_group.add(button)
        self._link_rows.append(row)
        self._update_meeting()

    def _remove_link(self, row: Adw.ActionRow, uri: str) -> None:
        self._links.remove(uri)
        self._link_rows.remove(row)
        self.links_group.remove(row)
        self._update_meeting()

    def _ask_link(self) -> None:
        entry = Adw.EntryRow(title=_("_Link"), use_underline=True, activates_default=True)

        def add():
            link = normalize_link(entry.get_text())
            if link and link not in self._links:
                self._links.append(link)
                self._add_link_row(link)

        dialog = FormDialog(
            _("Add Link"), _("Add a web page or other link to the event."), [entry], _("_Add"), add
        )
        dialog.set_ready(False)
        entry.connect("changed", lambda e: dialog.set_ready(normalize_link(e.get_text()) is not None))
        dialog.present(self)
        entry.grab_focus()

    def _ask_file(self) -> None:
        def on_file(dialog, result):
            try:
                file = dialog.open_finish(result)
            except GLib.Error:
                return  # cancelled
            uri = file.get_uri()
            if uri not in self._links:
                self._links.append(uri)
                self._add_link_row(uri)

        Gtk.FileDialog(title=_("Attach File")).open(self.get_root(), None, on_file)

    def _update_overlaps(self) -> None:
        titles, times = [], None
        if not self.all_day_row.get_active() and not self._readonly:
            start, end = self._here(self._start()), self._here(self._end())
            if end > start:
                times = start, end
                titles = self._overlaps(start, end) if self._overlaps else []
        if self._on_times:
            self._on_times(times)
        if titles:
            self.overlap_row.set_title(overlap_text(titles))
        self.overlap_row.set_visible(bool(titles))

    # -- behaviour --------------------------------------------------------------

    def _on_color_toggled(self, button: Gtk.ToggleButton, hex_color: str | None) -> None:
        # The "calendar color" swatch shows a calendar icon, and the chosen one a
        # check mark, so the choice doesn't rely on color alone.
        icon = (
            "object-select-symbolic"
            if button.get_active()
            else ("x-office-calendar-symbolic" if hex_color is None else None)
        )
        button.set_child(Gtk.Image(icon_name=icon) if icon else None)
        if button.get_active():
            self._color = hex_color

    def _start(self) -> datetime:
        return datetime.combine(self._start_date.get_date(), self._start_time.get_time())

    def _end(self) -> datetime:
        return datetime.combine(self._end_date.get_date(), self._end_time.get_time())

    def _set_end(self, dt: datetime) -> None:
        self._loading = True
        self._end_date.set_date(dt.date())
        self._end_time.set_time(dt.time())
        self._loading = False

    def _custom_travel(self) -> bool:
        return self.travel_row.get_selected() == len(self._travel_values)

    def _on_travel_changed(self, picked: bool = False) -> None:
        custom = self._custom_travel() and self.travel_row.get_visible()
        self.travel_minutes_row.set_visible(custom)
        if custom and picked:
            self.travel_minutes_row.grab_focus()

    def _travel_minutes(self) -> int:
        if self._custom_travel():
            return int(self.travel_minutes_row.get_value())
        return self._travel_values[self.travel_row.get_selected()]

    def _on_all_day_changed(self, toggled: bool = False) -> None:
        all_day = self.all_day_row.get_active()
        self._start_time.set_visible(not all_day)
        self._end_time.set_visible(not all_day)
        self.tz_row.set_visible(not all_day)
        self.travel_row.set_visible(not all_day)
        if self._find_row:
            self._find_row.set_visible(not all_day)
        self._on_travel_changed()
        if toggled and not all_day:
            self._loading = True
            self._start_time.set_time(time(9))
            self._loading = False
            self._set_end(self._start() + timedelta(hours=1))
            self._duration = timedelta(hours=1)
        self._relabel_reminders()
        self._update_tz_hint()
        self._validate()

    # -- the location: forecast and opening hours -------------------------------------

    def _on_place_picked(self, place: Place) -> None:
        self._geo = (place.lat, place.lon)
        self._place = place.osm if place.is_establishment else ""
        self._update_place_info()

    def _on_location_typed(self) -> None:
        if self._loading or (self._place_search and self._place_search._quiet):
            return
        # Typed by hand: the picked place (if any) no longer matches.
        self._geo, self._place = None, ""
        self._schedule_place_info(1000)

    def _schedule_place_info(self, delay_ms: int = 300) -> None:
        if self._place_timer:
            GLib.source_remove(self._place_timer)

        def run():
            self._place_timer = 0
            self._update_place_info()
            return GLib.SOURCE_REMOVE

        self._place_timer = GLib.timeout_add(delay_ms, run)

    def _update_place_info(self) -> None:
        """The forecast when the event starts and, for shops and the like, whether
        they're open then. For a location typed by hand, its best match is used."""
        self._place_generation += 1
        generation = self._place_generation
        text = self.location_row.get_text().strip()
        start, end = self._start(), self._end()
        all_day = self.all_day_row.get_active()
        if all_day:
            start = datetime.combine(self._start_date.get_date(), time(12))
        if not self._online or not places.worth_looking_up(text) or end < datetime.now():
            self.weather_row.set_visible(False)
            self.hours_row.set_visible(False)
            return

        def current() -> bool:
            return generation == self._place_generation

        def show_weather(forecast) -> None:
            if not current():
                return
            cond = forecast and (forecast.days.get(start.date()) if all_day else forecast.at(start))
            self.weather_row.set_visible(bool(cond))
            if cond:
                self.weather_icon.set_from_icon_name(cond.icon)
                temperature = cond.range_text if all_day else cond.temperature_text
                summary = cond.summary[:1].lower() + cond.summary[1:]  # "57°, partly cloudy"
                self.weather_row.set_title(
                    _("{temperature}, {summary}").format(temperature=temperature, summary=summary)
                )

        def show_place(found) -> None:
            """What the place is and, for a business, whether it's open then."""
            if not current():
                return
            if found is None or not found.kind:  # an address, a town…: nothing to say
                self.hours_row.set_visible(False)
                return
            hours = OpeningHours.parse(found.hours) if found.hours else None
            if all_day:
                fine, status = None, found.name or found.kind
            elif hours:
                fine, status = hours.status(start, end)
            else:
                fine, status = None, _("Opening hours not listed")
            self.hours_row.set_title(status)
            summary = found.summary
            if found.hours and not hours:  # hours Din can't read: as they're listed
                summary = f"{summary}\n{found.hours}" if summary else found.hours
            self.hours_row.set_subtitle(summary)
            self.hours_icon.set_from_icon_name(
                {
                    True: "object-select-symbolic",
                    False: "dialog-warning-symbolic",
                    None: "dialog-information-symbolic",
                }[fine]
            )
            (self.hours_icon.add_css_class if fine is False else self.hours_icon.remove_css_class)("warning")
            self.hours_row.set_visible(True)

        def located(lat: float, lon: float, osm: str) -> None:
            if not current():
                return
            weather.forecast(lat, lon, show_weather)
            if osm:
                places.details(osm, show_place)
            else:
                self.hours_row.set_visible(False)

        if self._geo:
            located(*self._geo, self._place)
        else:

            def matched(place) -> None:
                if place is None:
                    self.weather_row.set_visible(False)
                    self.hours_row.set_visible(False)
                    return
                business = place.is_establishment and places.names_match(text, place)
                located(place.lat, place.lon, place.osm if business else "")

            places.find(text, self._near, matched)

    def _on_start_changed(self) -> None:
        if self._loading:
            return
        # Moving the start keeps the duration, like other calendar apps.
        self._set_end(self._start() + self._duration)
        self._update_monthly_choices()
        self._update_tz_hint()
        self._relabel_reminders()
        self._validate()

    def _on_end_changed(self) -> None:
        if self._loading:
            return
        if self._end() >= self._start():
            self._duration = self._end() - self._start()
        self._validate()

    def _on_tz_changed(self) -> None:
        # Keep the wall-clock time; it's now in the newly chosen zone.
        self._tzid = self._zones[self.tz_row.get_selected()]
        self._update_tz_hint()
        self._validate()

    def _update_tz_hint(self) -> None:
        if self.all_day_row.get_active() or self._tzid == ical.local_tzid():
            self.tz_row.set_subtitle("")
            return
        start_local = self._here(self._start())
        self.tz_row.set_subtitle(
            _("Your time: {day} {time}").format(day=start_local.strftime("%a"), time=fmt_time(start_local))
        )

    def _freq(self) -> str | None:
        """The chosen frequency, or None for a kept custom rule."""
        i = self.repeat_row.get_selected()
        return REPEAT_CHOICES[i][1] if i < len(REPEAT_CHOICES) else None

    def _on_freq_changed(self) -> None:
        self._update_repeat_rows()
        self._validate()

    def _update_monthly_choices(self) -> None:
        d = self._start_date.get_date()
        n, is_last = _week_of_month(d)
        day = d.strftime("%A")
        options = [
            (_("Day {n}").format(n=d.day), ("day", d.day)),
            (_(ORDINALS[n]).format(weekday=day), ("nth", n)),
        ]
        if is_last:
            options.append((_(ORDINALS[-1]).format(weekday=day), ("nth", -1)))
        previous = (
            self._monthly_options[self.monthly_row.get_selected()][1] if self._monthly_options else None
        )
        self._monthly_options = options
        self.monthly_row.set_model(Gtk.StringList.new([o[0] for o in options]))
        keys = [o[1] for o in options]
        if previous in keys:
            self.monthly_row.set_selected(keys.index(previous))
        elif previous and previous[0] == "nth":
            self.monthly_row.set_selected(len(options) - 1 if previous[1] == -1 and is_last else 1)
        else:
            self.monthly_row.set_selected(0)

    def _update_repeat_rows(self) -> None:
        if not self._monthly_options:
            self._update_monthly_choices()
            if self._initial_monthly:
                want = ("nth", self._initial_monthly[0][1])
                keys = [o[1] for o in self._monthly_options]
                if want in keys:
                    self.monthly_row.set_selected(keys.index(want))
        freq = self._freq()
        editable = freq not in (None, Freq.NONE)
        self.interval_row.update()  # "2 weeks"
        self.interval_row.set_visible(editable)
        self.weekday_row.set_visible(freq == Freq.WEEKLY)
        self.monthly_row.set_visible(freq == Freq.MONTHLY)
        self.ends_row.set_visible(editable)
        stops = self.ends_row.get_selected()
        self.until_row.set_visible(editable and stops == 1)
        self.count_row.set_visible(editable and stops == 2)
        self._update_repeat_sentence()

    def _write_interval(self, row: Adw.SpinRow) -> bool:
        """ "2 weeks", but only the number while it can be typed."""
        n = int(row.get_value())
        text = str(n) if self._typing_interval else _interval_text(self._freq(), n)
        if row.get_text() != text:
            row.set_text(text)
        return True

    def _type_interval(self, typing: bool) -> bool:
        self._typing_interval = typing
        self._write_interval(self.interval_row)
        return GLib.SOURCE_REMOVE

    def _update_repeat_sentence(self) -> None:
        """The same plain sentence under the Repeat page's rows and on the form's Repeat row."""
        if not self._weekday_buttons or not hasattr(self, "_start_date"):
            return  # still being set up
        rule = self._rule()
        ev = self._event.clone(**rule) if rule is not None else self._event
        text = repeat.sentence(ev, self._start_date.get_date())
        self.repeat_sentence.set_label(text)
        self.repeat_summary_row.set_subtitle(text)

    def _validate(self) -> None:
        self._update_overlaps()
        self._schedule_place_info()  # the times changed
        if self.all_day_row.get_active():
            valid = self._end_date.get_date() >= self._start_date.get_date()
        else:
            valid = self._end() >= self._start()
        (self.end_row.remove_css_class if valid else self.end_row.add_css_class)("error")
        self.end_row.set_subtitle("" if valid else _("Ends before it starts"))
        self._update_repeat_sentence()
        weekly_ok = self._freq() != Freq.WEEKLY or any(b.get_active() for b in self._weekday_buttons)
        self.save_button.set_sensitive(valid and weekly_ok and not self._readonly)

    def result_event(self) -> Event:
        """The edited event. Keeps the original identity and iCalendar data."""
        all_day = self.all_day_row.get_active()
        if all_day:
            start = datetime.combine(self._start_date.get_date(), time())
            end = datetime.combine(self._end_date.get_date() + timedelta(days=1), time())
            tzid = None
        else:
            tzid = self._tzid
            start = self._here(self._start())
            end = self._here(self._end())
        buffer = self.notes_view.get_buffer()
        notes = buffer.get_text(buffer.get_start_iter(), buffer.get_end_iter(), False)
        ev = self._event.clone(
            title=self.title_row.get_text().strip() or _("Untitled Event"),
            start=start,
            end=end,
            all_day=all_day,
            tzid=tzid,
            location=self.location_row.get_text().strip(),
            notes=notes.strip(),
            color=self._color,
            reminders=sorted({r.minutes for r in self._reminder_rows}),
            attachments=list(self._links),
            travel_minutes=0 if all_day else self._travel_minutes(),
            geo=self._geo,
            place=self._place,
            calendar=self._calendar_choices[self.calendar_row.get_selected()].uid,
            busy=self._busy(),
            tentative=self.show_as_row.get_selected() == 2,
            private=self.private_row.get_active(),
            counted=self.count_down_row.get_active(),
            organizer=self._organizer,
            attendees=[replace(a) for a in self._attendees],
        )
        ev.uid, ev.raw = self._event.uid, self._event.raw

        rule = self._rule()
        if rule is None or rule == self._initial_rule:
            # A custom rule, or one left as it was: keep it verbatim (implicit days,
            # RRULE parts we don't edit), so it still matches the series.
            return ev
        return ev.set_rule(rule)

    def _rule(self) -> dict | None:
        """The repeat rule as chosen in the editor, or None for a kept custom rule."""
        freq = self._freq()
        if freq is None:
            return None
        rule = NO_RULE | {"freq": freq, "byday": []}
        if freq == Freq.NONE:
            return rule
        rule["interval"] = int(self.interval_row.get_value())
        if freq == Freq.WEEKLY:
            rule["byday"] = [(b.weekday, 0) for b in self._weekday_buttons if b.get_active()]
        elif freq == Freq.MONTHLY:
            kind, n = self._monthly_options[self.monthly_row.get_selected()][1]
            if kind == "nth":  # the weekday of the start date as shown (in the event's zone)
                rule["byday"] = [(self._start_date.get_date().weekday(), n)]
            else:
                rule["bymonthday"] = n
        elif freq == Freq.YEARLY and self._event.freq == Freq.YEARLY:
            rule["rrule_extra"] = self._event.rrule_extra  # e.g. BYMONTH we don't edit
        stops = self.ends_row.get_selected()
        rule["until"] = self._until_date.get_date() if stops == 1 else None
        rule["count"] = int(self.count_row.get_value()) if stops == 2 else None
        return rule

    def _save(self) -> None:
        if not self.save_button.get_sensitive():
            return
        event = self.result_event()
        self.force_close()
        if self._on_count_down and event.counted != self._initial.counted:
            self._on_count_down(event.counted)
        # Nothing else changed: don't write it again, or ask which repeats to change.
        if self._new or event != replace(self._initial, counted=event.counted):
            self._on_save(event)

    def _delete(self) -> None:
        self.force_close()
        self._on_delete()


def confirm_discard(dialog: Adw.Dialog, current: Callable[[], object], heading: str, body: str) -> None:
    """Cancel or Escape on a dialog with changes asks first ("Discard Event?").
    current: what the dialog would save now; compared with what it showed at first.
    Saving and deleting close with force_close(), so they never ask."""
    initial = current()

    def attempt(_dialog):
        if current() == initial:
            dialog.force_close()
            return
        alert = Adw.AlertDialog(heading=heading, body=body)
        alert.add_response("cancel", _("_Keep Editing"))
        alert.add_response("discard", _("_Discard"))
        alert.set_response_appearance("discard", Adw.ResponseAppearance.DESTRUCTIVE)
        alert.set_close_response("cancel")
        alert.connect("response", lambda _a, r: r == "discard" and dialog.force_close())
        alert.present(dialog)

    dialog.set_can_close(False)
    dialog.connect("close-attempt", attempt)


SCOPE_TEXTS = {  # kind: heading, body without and with "this and following", then the responses
    "change": (
        N_("Change Only This Event?"),
        N_("“{title}” repeats. Change just this one, or all of them."),
        N_("“{title}” repeats. Change just this one, this and the ones after it, or all of them."),
        (N_("Change _This Event"), N_("Change This and _Following Events"), N_("Change _All Events")),
    ),
    "move": (
        N_("Move Only This Event?"),
        N_("“{title}” repeats. Move just this one, or all of them."),
        N_("“{title}” repeats. Move just this one, this and the ones after it, or all of them."),
        (N_("Move _This Event"), N_("Move This and _Following Events"), N_("Move _All Events")),
    ),
    "delete": (
        N_("Delete Only This Event?"),
        N_("“{title}” repeats. Delete just this one, or all of them."),
        N_("“{title}” repeats. Delete just this one, this and the ones after it, or all of them."),
        (N_("Delete _This Event"), N_("Delete This and _Following Events"), N_("Delete _All Events")),
    ),
}


def ask_scope(
    parent: Gtk.Widget, kind: str, title: str, callback: Callable[[str | None], None], following: bool = True
) -> None:
    """Ask which of a repeating event's occurrences a change is for: this one, this and
    the following, or all (AlertDialog, Cancel last).

    kind: "change", "move" or "delete". following: there are earlier ones too, so "this
    and following" isn't the same as all. Calls callback with a Scope value, or None
    when cancelled.
    """
    heading, body, body_following, (this, rest, every) = SCOPE_TEXTS[kind]
    dialog = Adw.AlertDialog(
        heading=_(heading), body=_(body_following if following else body).format(title=title)
    )
    dialog.add_response("cancel", _("_Cancel"))
    dialog.add_response(Scope.ALL, _(every))
    if following:
        dialog.add_response(Scope.FUTURE, _(rest))
    dialog.add_response(Scope.THIS, _(this))
    dialog.set_response_appearance(
        Scope.THIS,
        Adw.ResponseAppearance.DESTRUCTIVE if kind == "delete" else Adw.ResponseAppearance.SUGGESTED,
    )
    dialog.set_default_response(Scope.THIS)
    dialog.set_close_response("cancel")
    dialog.connect("response", lambda _d, r: callback(None if r == "cancel" else r))
    dialog.present(parent)
