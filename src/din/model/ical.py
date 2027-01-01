# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Conversion between Din events and iCalendar (libical) components.

Unknown properties (attendees, organizer, custom X- fields, unsupported RRULE
parts) are preserved: edits start from a clone of the original component.
"""

from __future__ import annotations

import hashlib
import os
import re
import time as clock
import uuid
from collections.abc import Callable, Iterable
from datetime import UTC, date, datetime, time, timedelta

import gi

gi.require_version("ICalGLib", "3.0")
gi.require_version("ECal", "2.0")
from gi.repository import ECal, GLib
from gi.repository import ICalGLib as I

from .models import WEEKDAY_CODES, Attendee, Event, Freq, Reply, Task

# Repeat rules can be written to take forever ("every second since 1970"), and files
# come from anyone. No real calendar needs more than this:
MAX_STEPS = 600_000  # instances stepped through (hourly since 1970)
MAX_INSTANCES = 40_000  # instances returned at once (every 15 minutes for a year)
MAX_LINE = 2_000_000  # libical takes four times as long for a line twice as long
MAX_LINES = MAX_LINE**2  # so this is what all of them may come to, each times itself
MAX_DEPTH = 50  # parts inside parts: a calendar has three or four, and thousands would end the program
EMPTY_ERROR = "No value for "  # how libical's errors about an empty field begin
PRODID = "-//Taara//Din//EN"  # says which program wrote a calendar

Resolver = Callable[[str], "I.Timezone | None"]


# -- time zones --------------------------------------------------------------


_STARTED_TZ = os.environ.get("TZ")  # the TZ variable Din started with, if any


def local_tzid() -> str:
    return GLib.TimeZone.new_local().get_identifier() or "UTC"


COMPUTER_TZID = local_tzid()  # the computer's own zone, before any display zone


def set_display_zone(tzid: str | None) -> None:
    """Show times in tzid instead of the computer's zone (None: the computer's).

    Din works in local wall-clock time throughout (Python's datetime and GLib's
    local zone), so this sets the process's zone: everything follows at once.
    Events keep their own zones in the files."""
    if tzid:
        os.environ["TZ"] = tzid
    elif _STARTED_TZ is None:
        os.environ.pop("TZ", None)
    else:
        os.environ["TZ"] = _STARTED_TZ
    clock.tzset()


def builtin_zone(tzid: str | None) -> I.Timezone | None:
    if not tzid:
        return None
    if tzid == "UTC":
        return I.Timezone.get_utc_timezone()
    return I.Timezone.get_builtin_timezone(tzid) or I.Timezone.get_builtin_timezone_from_tzid(tzid)


def zone_named(tzid: str | None, own: I.Timezone | None = None) -> I.Timezone | None:
    """The zone called tzid: own (an event's, from its calendar) if that's its name."""
    if own is not None and tzid and plain_tzid(own.get_tzid()) == plain_tzid(tzid):
        return own
    return builtin_zone(tzid)


def zone_of(ev: Event) -> I.Timezone | None:
    """The zone ev's times are written in: here, if nobody knows its own."""
    return zone_named(ev.tzid, ev.zone) or builtin_zone(local_tzid())


def local_zone() -> I.Timezone:
    return builtin_zone(local_tzid()) or I.Timezone.get_utc_timezone()


def all_tzids() -> list[str]:
    zones = I.Timezone.get_builtin_timezones()
    names = {I.Timezone.array_element_at(zones, i).get_location() for i in range(zones.size())}
    return sorted(n for n in names if n)


def zone_label(tzid: str) -> str:
    return tzid.replace("/freeassociation.sourceforge.net/", "").replace("_", " ")


def plain_tzid(tzid: str | None) -> str | None:
    return tzid.replace("/freeassociation.sourceforge.net/", "") if tzid else tzid


# -- times ---------------------------------------------------------------------


def to_local(t: I.Time, zone: I.Timezone | None = None) -> datetime:
    """An iCalendar time as a naive local datetime."""
    if t.is_date():
        return datetime(t.get_year(), t.get_month(), t.get_day())
    zone = zone or t.get_timezone()
    if zone is None and not t.is_utc():  # floating time: already local
        return datetime(
            t.get_year(), t.get_month(), t.get_day(), t.get_hour(), t.get_minute(), t.get_second()
        )
    return datetime.fromtimestamp(t.as_timet_with_zone(zone or I.Timezone.get_utc_timezone()))


def to_zone(dt: datetime, tzid: str | None, own: I.Timezone | None = None) -> datetime:
    """Local wall time -> wall time in tzid (both naive). own: see zone_named."""
    zone = zone_named(tzid, own)
    if not zone or tzid == local_tzid():
        return dt
    t = I.Time.new_from_timet_with_zone(int(dt.timestamp()), False, zone)
    return datetime(t.get_year(), t.get_month(), t.get_day(), t.get_hour(), t.get_minute())


def from_zone(dt: datetime, tzid: str | None, own: I.Timezone | None = None) -> datetime:
    """Wall time in tzid -> local wall time (both naive). own: see zone_named."""
    zone = zone_named(tzid, own)
    if not zone or tzid == local_tzid():
        return dt
    return to_local(make_time(dt, zone))


def make_time(dt: datetime, zone: I.Timezone | None) -> I.Time:
    t = I.Time.new_null_time()
    t.set_date(dt.year, dt.month, dt.day)
    t.set_time(dt.hour, dt.minute, 0)
    t.set_is_date(False)
    if zone:
        t.set_timezone(zone)
    return t


def make_date(d: date) -> I.Time:
    t = I.Time.new_null_time()
    t.set_date(d.year, d.month, d.day)
    t.set_is_date(True)
    return t


def timet_range(start: datetime, end: datetime) -> tuple[I.Time, I.Time]:
    zone = local_zone()
    return (
        I.Time.new_from_timet_with_zone(int(start.timestamp()), False, zone),
        I.Time.new_from_timet_with_zone(int(end.timestamp()), False, zone),
    )


def prop_time(comp: I.Component, kind, resolve: Resolver) -> tuple[I.Time | None, str | None]:
    """A date/time property with its time zone attached, and the TZID."""
    prop = comp.get_first_property(kind)
    if prop is None:
        return None, None
    t = (
        prop.get_datetime_with_component(comp)
        if hasattr(prop, "get_datetime_with_component")
        else prop.get_value().get_datetime()
    )
    param = prop.get_first_parameter(I.ParameterKind.TZID_PARAMETER)
    tzid = param.get_tzid() if param else ("UTC" if t.is_utc() else None)
    if tzid and tzid != "UTC" and t.get_timezone() is None:
        zone = resolve(tzid)
        if zone:
            t = t.clone()
            t.set_timezone(zone)
    return t, tzid


def time_key(t: I.Time) -> int:
    """Comparable instant for recurrence ids. Floating times are local times."""
    if t.is_date():
        return int(datetime(t.get_year(), t.get_month(), t.get_day()).timestamp())
    zone = t.get_timezone() or (I.Timezone.get_utc_timezone() if t.is_utc() else local_zone())
    return t.as_timet_with_zone(zone)


# -- component -> Event ----------------------------------------------------------


def _parse_rrule(value: str) -> dict[str, str]:
    return dict(part.split("=", 1) for part in (value or "").split(";") if "=" in part)


def _parse_byday(value: str) -> list[tuple[int, int]]:
    out = []
    for item in value.split(","):
        item = item.strip()
        code, n = item[-2:], item[:-2]
        if code in WEEKDAY_CODES:
            out.append((WEEKDAY_CODES.index(code), int(n) if n not in ("", "+") else 0))
    return out


def event_from_component(
    comp: I.Component, resolve: Resolver, calendar: str | None = None, readonly: bool = False
) -> Event:
    start_t, tzid = prop_time(comp, I.PropertyKind.DTSTART_PROPERTY, resolve)
    end_t, _end_tzid = prop_time(comp, I.PropertyKind.DTEND_PROPERTY, resolve)
    all_day = bool(start_t and start_t.is_date())
    start = to_local(start_t) if start_t else datetime.now().replace(second=0, microsecond=0)
    if end_t is not None:
        end = to_local(end_t)
    elif comp.get_first_property(I.PropertyKind.DURATION_PROPERTY):
        end = start + timedelta(seconds=comp.get_duration().as_int())
    else:
        end = start + (timedelta(days=1) if all_day else timedelta(0))

    ev = Event(
        title=comp.get_summary() or "",
        start=start,
        end=max(end, start),
        all_day=all_day,
        location=comp.get_location() or "",
        notes=comp.get_description() or "",
        tzid=None if all_day else plain_tzid(tzid),
        zone=resolve(tzid) if tzid and not all_day else None,
        calendar=calendar,
        uid=comp.get_uid(),
        readonly=readonly,
        raw=comp,
    )

    color = comp.get_first_property(I.PropertyKind.COLOR_PROPERTY)
    if color:
        ev.color = color.get_color()
    url = comp.get_first_property(I.PropertyKind.URL_PROPERTY)
    if url:
        ev.url = url.get_url() or ""
    ev.attachments = _attachment_uris(comp)
    geo = comp.get_first_property(I.PropertyKind.GEO_PROPERTY)
    if geo:
        g = geo.get_geo()
        ev.geo = (g.get_lat(), g.get_lon())
    place = x_property(comp, PLACE_PROPERTY)
    if place:
        ev.place = place.get_value_as_string() or ""
    transp = comp.get_first_property(I.PropertyKind.TRANSP_PROPERTY)
    if transp is not None:
        ev.busy = transp.get_transp() not in (
            I.PropertyTransp.TRANSPARENT,
            I.PropertyTransp.TRANSPARENTNOCONFLICT,
        )
    status = comp.get_first_property(I.PropertyKind.STATUS_PROPERTY)
    ev.tentative = status is not None and status.get_status() == I.PropertyStatus.TENTATIVE
    klass = comp.get_first_property(I.PropertyKind.CLASS_PROPERTY)
    if klass is not None:
        ev.private = klass.get_class() in (I.Property_Class.PRIVATE, I.Property_Class.CONFIDENTIAL)
    if (
        comp.get_first_property(I.PropertyKind.ORGANIZER_PROPERTY) is not None
        or comp.get_first_property(I.PropertyKind.ATTENDEE_PROPERTY) is not None
    ):
        ev.people_loader = lambda: read_people(comp)  # read when needed: guest lists can be long
    travel = x_property(comp, TRAVEL_PROPERTY)
    if travel:
        try:
            ev.travel_minutes = max(
                0, I.Duration.new_from_string(travel.get_value_as_string()).as_int() // 60
            )
        except (TypeError, ValueError):
            pass

    rrule = comp.get_first_property(I.PropertyKind.RRULE_PROPERTY)
    if rrule:
        parts = _parse_rrule(rrule.get_value_as_string())
        freq = parts.pop("FREQ", "").lower()
        ev.freq = freq if freq in Freq.ALL else Freq.NONE
        ev.interval = int(parts.pop("INTERVAL", "1") or 1)
        if "BYDAY" in parts:
            ev.byday = _parse_byday(parts.pop("BYDAY"))
        if "BYMONTHDAY" in parts and "," not in parts["BYMONTHDAY"]:
            ev.bymonthday = int(parts.pop("BYMONTHDAY"))
        if "COUNT" in parts:
            ev.count = int(parts.pop("COUNT"))
        if "UNTIL" in parts:
            until = I.Time.new_from_string(parts.pop("UNTIL"))
            ev.until = to_local(until).date()
        parts.pop("WKST", None)
        ev.rrule_extra = ";".join(f"{k}={v}" for k, v in parts.items())
        if ev.freq == Freq.NONE:  # e.g. FREQ=HOURLY: keep, but we can't edit it
            ev.rrule_extra = rrule.get_value_as_string()

    ev.reminders = sorted(m for m in (_alarm_minutes(a) for a in _alarms(comp)) if m is not None)
    return ev


TRAVEL_PROPERTY = "X-APPLE-TRAVEL-DURATION"  # Apple's name, so travel time syncs with iPhones
ORDER_PROPERTY = "X-APPLE-SORT-ORDER"  # of the steps of a task
PLACE_PROPERTY = "X-DIN-PLACE"  # the location's OpenStreetMap id, for its opening hours


def x_property(comp: I.Component, name: str) -> I.Property | None:
    prop = comp.get_first_property(I.PropertyKind.X_PROPERTY)
    while prop:
        if prop.get_x_name() == name:
            return prop
        prop = comp.get_next_property(I.PropertyKind.X_PROPERTY)
    return None


def _set_place(comp: I.Component, geo: tuple[float, float] | None, place: str) -> None:
    remove_all(comp, I.PropertyKind.GEO_PROPERTY)
    while prop := x_property(comp, PLACE_PROPERTY):
        comp.remove_property(prop)
    if geo:
        comp.add_property(I.Property.new_geo(I.Geo.new(*geo)))
    if place:
        prop = I.Property.new_x(place)
        prop.set_x_name(PLACE_PROPERTY)
        comp.add_property(prop)


# -- people: the organizer and attendees ---------------------------------------------

_REPLIES = {  # PARTSTAT values Din shows; anything else reads as "not answered"
    I.ParameterPartstat.ACCEPTED: Reply.YES,
    I.ParameterPartstat.TENTATIVE: Reply.MAYBE,
    I.ParameterPartstat.DECLINED: Reply.NO,
    I.ParameterPartstat.DELEGATED: Reply.DELEGATED,
}
_PARTSTATS = {reply: partstat for partstat, reply in _REPLIES.items()}


def email_of(address: str | None) -> str:
    """ "mailto:sam@example.com" → "sam@example.com"."""
    address = (address or "").strip()
    return address[7:] if address.lower().startswith("mailto:") else address


def _param(prop: I.Property, kind) -> I.Parameter | None:
    return prop.get_first_parameter(kind)


def _person(prop: I.Property, address: str | None) -> Attendee:
    cn = _param(prop, I.ParameterKind.CN_PARAMETER)
    partstat = _param(prop, I.ParameterKind.PARTSTAT_PARAMETER)
    reply = _REPLIES.get(partstat.get_partstat(), Reply.NONE) if partstat else Reply.NONE
    return Attendee(email_of(address), cn.get_cn() if cn else "", reply)


def read_people(comp: I.Component) -> tuple[Attendee | None, list[Attendee]]:
    """The organizer and the attendees of an event."""
    prop = comp.get_first_property(I.PropertyKind.ORGANIZER_PROPERTY)
    organizer = _person(prop, prop.get_organizer()) if prop is not None else None
    return organizer, [
        _person(p, p.get_attendee()) for p in properties(comp, I.PropertyKind.ATTENDEE_PROPERTY)
    ]


def _set_param(prop: I.Property, kind, new_param) -> None:
    while _param(prop, kind) is not None:
        prop.remove_parameter_by_kind(kind)
    prop.add_parameter(new_param)


def _set_people(comp: I.Component, ev: Event, organizer_email: str | None) -> None:
    """Write ev's attendees, changing existing ATTENDEE lines in place so that
    what Din doesn't edit (delegation, RSVP flags, server data) is kept."""
    existing = {
        email_of(p.get_attendee()).casefold(): p for p in properties(comp, I.PropertyKind.ATTENDEE_PROPERTY)
    }
    wanted = {a.email.casefold() for a in ev.attendees}
    for key, prop in existing.items():
        if key not in wanted:
            comp.remove_property(prop)
    for person in ev.attendees:
        prop = existing.get(person.email.casefold())
        if prop is None:  # newly invited
            prop = I.Property.new_attendee(f"mailto:{person.email}")
            if person.name:
                prop.add_parameter(I.Parameter.new_cn(person.name))
            prop.add_parameter(I.Parameter.new_role(I.ParameterRole.REQPARTICIPANT))
            prop.add_parameter(I.Parameter.new_rsvp(I.ParameterRsvp.TRUE))
            comp.add_property(prop)
        _set_param(
            prop,
            I.ParameterKind.PARTSTAT_PARAMETER,
            I.Parameter.new_partstat(_PARTSTATS.get(person.reply, I.ParameterPartstat.NEEDSACTION)),
        )
    organizer = comp.get_first_property(I.PropertyKind.ORGANIZER_PROPERTY)
    if ev.attendees and organizer is None and (ev.organizer or organizer_email):
        who = ev.organizer.email if ev.organizer else organizer_email
        comp.add_property(I.Property.new_organizer(f"mailto:{who}"))
    elif (
        not ev.attendees
        and organizer is not None
        and (ev.organizer is None or ev.organizer.is_(organizer_email))
    ):
        comp.remove_property(organizer)  # your own event without guests: no meeting any more


def _set_transp_class(comp: I.Component, ev: Event, base_ev: Event | None) -> None:
    """Busy, free or tentative, private or not: written when they differ from what's there,
    so events that never said either stay as they were."""
    if base_ev is None or base_ev.busy != ev.busy:
        remove_all(comp, I.PropertyKind.TRANSP_PROPERTY)
        if not ev.busy or base_ev is not None:
            comp.add_property(
                I.Property.new_transp(I.PropertyTransp.OPAQUE if ev.busy else I.PropertyTransp.TRANSPARENT)
            )
    if ev.tentative != (base_ev is not None and base_ev.tentative):
        remove_all(comp, I.PropertyKind.STATUS_PROPERTY)
        comp.add_property(
            I.Property.new_status(I.PropertyStatus.TENTATIVE if ev.tentative else I.PropertyStatus.CONFIRMED)
        )
    if base_ev is None or base_ev.private != ev.private:
        remove_all(comp, I.PropertyKind.CLASS_PROPERTY)
        if ev.private or base_ev is not None:
            comp.add_property(
                I.Property.new_class(I.Property_Class.PRIVATE if ev.private else I.Property_Class.PUBLIC)
            )


def _set_travel(comp: I.Component, minutes: int) -> None:
    while prop := x_property(comp, TRAVEL_PROPERTY):
        comp.remove_property(prop)
    if minutes > 0:
        prop = I.Property.new_x(I.Duration.new_from_int(minutes * 60).as_ical_string())
        prop.set_x_name(TRAVEL_PROPERTY)
        prop.add_parameter(I.Parameter.new_value(I.ParameterValue.DURATION))
        comp.add_property(prop)


def _attach_props(comp: I.Component) -> list[I.Property]:
    """ATTACH properties that are links (not embedded file data)."""
    return [
        p
        for p in properties(comp, I.PropertyKind.ATTACH_PROPERTY)
        if (attach := p.get_attach()) and attach.get_is_url()
    ]


def _attachment_uris(comp: I.Component) -> list[str]:
    return [p.get_attach().get_url() for p in _attach_props(comp)]


def children(comp: I.Component, kind=I.ComponentKind.ANY_COMPONENT) -> list[I.Component]:
    out, child = [], comp.get_first_component(kind)
    while child:
        out.append(child)
        child = comp.get_next_component(kind)
    return out


def _alarms(comp: I.Component) -> list[I.Component]:
    return children(comp, I.ComponentKind.VALARM_COMPONENT)


def _alarm_minutes(alarm: I.Component) -> int | None:
    prop = alarm.get_first_property(I.PropertyKind.TRIGGER_PROPERTY)
    if prop is None:
        return None
    related = prop.get_first_parameter(I.ParameterKind.RELATED_PARAMETER)
    if related and related.get_related() == I.ParameterRelated.END:
        return None
    trigger = prop.get_trigger()
    if trigger.is_bad_trigger() or not trigger.get_time().is_null_time():
        return None  # absolute trigger: kept as-is, but not shown as "minutes before"
    return max(0, -trigger.get_duration().as_int() // 60)


# -- Event -> component ----------------------------------------------------------


def _set_text(comp: I.Component, kind, value: str, new_prop) -> None:
    prop = comp.get_first_property(kind)
    if prop:
        comp.remove_property(prop)
    if value:
        comp.add_property(new_prop(value))


def properties(comp: I.Component, kind) -> list[I.Property]:
    props, prop = [], comp.get_first_property(kind)
    while prop:
        props.append(prop)
        prop = comp.get_next_property(kind)
    return props


_PART = re.compile(r"^[^\S\n]*(BEGIN|END)[^\S\n]*([:;])([^\n]*)", re.IGNORECASE | re.MULTILINE)


def check_text(text: str) -> None:
    """Raises ValueError for text that would take libical forever, or more memory for its calls
    than a program has. (That ends the program at once: no error can be caught.)"""
    long = [n for n in map(len, text.split("\n")) if n > 1000]
    if long and (max(long) > MAX_LINE or sum(n * n for n in long) > MAX_LINES):
        raise ValueError("A line is too long")
    if "\n " in text or "\n\t" in text:  # a long line goes on in the next, even in the middle of a word
        text = re.sub(r"\r?\n[ \t]", "", text)
    inside: list[str] = []
    for part in _PART.finditer(text):
        name = part[3].strip().upper()
        if part[1].upper() == "BEGIN":
            inside.append(name)
            if len(inside) > MAX_DEPTH:
                raise ValueError("Too many parts inside each other")
        # Only what surely ends one counts: rather one too many than one too few.
        elif inside and part[2] == ":" and name == inside[-1]:
            inside.pop()


def component_from(text: str) -> I.Component | None:
    """What's in iCalendar text, None if it isn't any. Raises ValueError as check_text does. All
    text that isn't Din's own is read with this."""
    check_text(text)
    try:
        return I.Component.new_from_string(text)
    except TypeError:  # libical couldn't parse it (PyGObject: "constructor returned NULL")
        return None


def drop_empty_errors(comp: I.Component) -> None:
    """The libical of Debian and Ubuntu puts an error line in place of every empty field
    ("LOCATION:"). Nothing was in those, so nothing is lost. Its errors about a field it
    couldn't read have what that said, and stay."""
    if not comp.count_errors():
        return
    for error in properties(comp, I.PropertyKind.XLICERROR_PROPERTY):
        if (error.get_value_as_string() or "").startswith(EMPTY_ERROR):
            comp.remove_property(error)
    for child in children(comp):
        drop_empty_errors(child)


_SEEN = [
    getattr(I.PropertyKind, f"{name}_PROPERTY")
    for name in (
        "RECURRENCEID SUMMARY DTSTART DTEND DUE DURATION LOCATION DESCRIPTION RRULE RDATE EXDATE STATUS "
        "PERCENTCOMPLETE COLOR PRIORITY URL ATTACH CLASS TRANSP CATEGORIES"
    ).split()
]
_USUAL = {
    "",
    "CONFIRMED",
    "NEEDS-ACTION",
    "0",
    "PUBLIC",
    "OPAQUE",
}  # a server may add these, and nothing has changed


_TIMES = (I.PropertyKind.DTSTART_PROPERTY, I.PropertyKind.DTEND_PROPERTY, I.PropertyKind.DUE_PROPERTY)


def gist(comps: list[I.Component], resolve: Resolver) -> str:
    """Short, and the same as long as an event or task looks the same to a person: servers
    rewrite the rest of it (time stamps, their own properties, the names of time zones)."""
    seen = []
    for comp in comps:
        comp = comp.clone()  # reading properties moves a place in the component
        for kind in _SEEN:
            values = (" ".join((prop.get_value_as_string() or "").split()) for prop in properties(comp, kind))
            seen.append(sorted(value for value in values if value not in _USUAL))
        for kind in _TIMES:  # the same hour in another time zone is another time
            t, tzid = prop_time(comp, kind, resolve)
            seen.append(time_key(t) if tzid and t.get_timezone() else None)
        travel = x_property(comp, TRAVEL_PROPERTY)
        seen.append(travel and travel.get_value_as_string())
        seen.append(sorted(str(_alarm_minutes(alarm)) for alarm in _alarms(comp)))
        seen.append(
            sorted(
                f"{(prop.get_attendee() or '').casefold()} {prop.get_parameter_as_string('PARTSTAT')}"
                for prop in properties(comp, I.PropertyKind.ATTENDEE_PROPERTY)
            )
        )
    return hashlib.sha256(repr(seen).encode()).hexdigest()[:16]


def remove_all(comp: I.Component, kind) -> None:
    prop = comp.get_first_property(kind)
    while prop:
        comp.remove_property(prop)
        prop = comp.get_first_property(kind)


def rrule_string(ev: Event) -> str | None:
    if ev.freq == Freq.NONE:
        return ev.rrule_extra or None
    parts = [f"FREQ={ev.freq.upper()}"]
    if ev.interval > 1:
        parts.append(f"INTERVAL={ev.interval}")
    if ev.byday:
        parts.append(
            "BYDAY="
            + ",".join(
                f"{n if n else ''}{WEEKDAY_CODES[d]}" for d, n in sorted(ev.byday, key=lambda x: (x[0], x[1]))
            )
        )
    if ev.bymonthday is not None:
        parts.append(f"BYMONTHDAY={ev.bymonthday}")
    if ev.count:
        parts.append(f"COUNT={ev.count}")
    elif ev.until:
        if ev.all_day:
            parts.append(f"UNTIL={ev.until:%Y%m%d}")
        else:
            # End of that day in local time, as UTC (required when DTSTART has a zone).
            end_of_day = datetime.combine(ev.until, time(23, 59, 59))
            parts.append(f"UNTIL={end_of_day.astimezone(UTC):%Y%m%dT%H%M%SZ}")
    if ev.rrule_extra:
        parts.append(ev.rrule_extra)
    return ";".join(parts)


def _add_alarm(comp: I.Component, minutes: int, title: str) -> None:
    alarm = I.Component.new_valarm()
    alarm.add_property(I.Property.new_action(I.PropertyAction.DISPLAY))
    trigger = I.Trigger.new_from_int(-minutes * 60)  # relative to the start
    alarm.add_property(I.Property.new_trigger(trigger))
    alarm.add_property(I.Property.new_description(title or "Reminder"))
    comp.add_component(alarm)


def _when(ev: Event) -> tuple:
    return ev.start, ev.end, ev.all_day, None if ev.all_day else ev.tzid or local_tzid()


def _set_times(comp: I.Component, ev: Event) -> None:
    remove_all(comp, I.PropertyKind.DTSTART_PROPERTY)
    remove_all(comp, I.PropertyKind.DTEND_PROPERTY)
    remove_all(comp, I.PropertyKind.DURATION_PROPERTY)
    if ev.all_day:
        comp.set_dtstart(make_date(ev.start.date()))
        comp.set_dtend(make_date(max(ev.end.date(), ev.start.date() + timedelta(days=1))))
    else:
        zone = zone_of(ev)
        comp.set_dtstart(make_time(to_zone(ev.start, ev.tzid, ev.zone), zone))
        comp.set_dtend(make_time(to_zone(ev.end, ev.tzid, ev.zone), zone))


def component_from_event(ev: Event, base: I.Component | None = None, me: str | None = None) -> I.Component:
    """Build a VEVENT for ev, starting from base (the original) if given.
    me: your email in this calendar's account, the organizer when you invite people."""
    comp = base.clone() if base is not None else I.Component.new_vevent()
    drop_empty_errors(comp)
    if not comp.get_uid():
        comp.set_uid(ev.uid or str(uuid.uuid4()))
    comp.set_summary(ev.title)
    _set_text(comp, I.PropertyKind.LOCATION_PROPERTY, ev.location, I.Property.new_location)
    _set_text(comp, I.PropertyKind.DESCRIPTION_PROPERTY, ev.notes, I.Property.new_description)
    _set_text(comp, I.PropertyKind.COLOR_PROPERTY, ev.color or "", I.Property.new_color)
    _set_text(comp, I.PropertyKind.URL_PROPERTY, ev.url, I.Property.new_url)
    _set_travel(comp, ev.travel_minutes)
    _set_place(comp, ev.geo, ev.place)
    if _attachment_uris(comp) != ev.attachments:
        for prop in _attach_props(comp):  # embedded attachments are left alone
            comp.remove_property(prop)
        for uri in ev.attachments:
            comp.add_property(I.Property.new_attach(I.Attach.new_from_url(uri)))

    base_ev = None
    if base is not None:
        base_ev = event_from_component(base, lambda tzid: zone_named(tzid, ev.zone))
    if base_ev is None or _when(base_ev) != _when(ev):  # or they stay as they were written
        _set_times(comp, ev)
    # (With another start, the last day is written anew: UNTIL can be the exact old time.)
    moved = base_ev is not None and ev.until and (base_ev.start, base_ev.all_day) != (ev.start, ev.all_day)
    if base_ev is None or moved or not base_ev.same_rule(ev) or ev.freq == Freq.NONE:
        remove_all(comp, I.PropertyKind.RRULE_PROPERTY)
        rule = rrule_string(ev)
        if rule:
            comp.add_property(I.Property.new_rrule(I.Recurrence.new_from_string(rule)))

    _set_transp_class(comp, ev, base_ev)
    ev.load_people()  # compare what's really there, so guests are never dropped by accident
    if base_ev is not None:
        base_ev.load_people()
    if base_ev is None or base_ev.attendees != ev.attendees:
        _set_people(comp, ev, me)

    if base_ev is None or sorted(base_ev.reminders) != sorted(ev.reminders):
        for alarm in _alarms(comp):
            comp.remove_component(alarm)
        for minutes in sorted(set(ev.reminders)):
            _add_alarm(comp, minutes, ev.title)
    return comp


def strip_recurrence(comp: I.Component) -> None:
    for kind in (
        I.PropertyKind.RRULE_PROPERTY,
        I.PropertyKind.RDATE_PROPERTY,
        I.PropertyKind.EXDATE_PROPERTY,
        I.PropertyKind.EXRULE_PROPERTY,
    ):
        remove_all(comp, kind)


def set_recurrence_id(comp: I.Component, rid: I.Time) -> None:
    """Set RECURRENCE-ID with a proper TZID parameter, or a Z for UTC (libical's setter
    drops them)."""
    remove_all(comp, I.PropertyKind.RECURRENCEID_PROPERTY)
    ecomp = ECal.Component.new_from_icalcomponent(comp)
    zone = rid.get_timezone()
    if rid.is_utc():
        tzid = "UTC"
    else:
        tzid = None if rid.is_date() or zone is None else plain_tzid(zone.get_tzid())
    ecomp.set_recurid(
        ECal.ComponentRange.new(ECal.ComponentRangeKind.SINGLE, ECal.ComponentDateTime.new(rid, tzid))
    )


def moved_time(t: I.Time, old_start: I.Time, new_start: I.Time, rule: Event) -> I.Time:
    """An occurrence's time after its series, which began at old_start, was changed to begin
    at new_start: as many days later or earlier (or on the day of the month or year that the
    rule now names), at the new time of day (or all day). One that can't be read, or would
    be past the end of time, stays as it is."""
    zone = old_start.get_timezone()
    if zone is not None and not t.is_date():
        t = t.convert_to_zone(zone)
    try:
        was, old, new = _wall(t), _wall(old_start), _wall(new_start)
        moved = was - old + new  # by the clock, whatever daylight saving does
        if old.date() != new.date():
            months = 12 * (new.year - old.year) + new.month - old.month
            if rule.goes_by_start():
                moved = moved.replace(was.year + new.year - old.year, new.month, new.day)
            elif day := rule.day_in(was.year, was.month + months):
                moved = datetime.combine(day, moved.time())
    except (ValueError, OverflowError):
        return t
    if new_start.is_date():
        return make_date(moved.date())
    result = new_start.clone()
    result.set_date(moved.year, moved.month, moved.day)
    result.set_time(moved.hour, moved.minute, moved.second)
    return result


def move_exdates(comp: I.Component, old_start: I.Time, resolve: Resolver) -> None:
    """The occurrences deleted from a series, after its start changed from old_start to
    the one comp has: otherwise they would come back."""
    new_start, _tzid = prop_time(comp, I.PropertyKind.DTSTART_PROPERTY, resolve)
    if new_start is None or (
        new_start.is_date() == old_start.is_date() and time_key(new_start) == time_key(old_start)
    ):
        return
    rule = event_from_component(comp, resolve)
    zone = new_start.get_timezone()
    tzid = None if new_start.is_date() or new_start.is_utc() or zone is None else plain_tzid(zone.get_tzid())
    dates = []
    for prop in properties(comp, I.PropertyKind.EXDATE_PROPERTY):
        t = prop.get_exdate()
        if not t.is_date():
            t = t.clone()
            t.set_timezone(_zone_of(prop, t, resolve))
        dates.append(moved_time(t, old_start, new_start, rule))
    # All out, then all in: one by one is slow when there are thousands.
    remove_all(comp, I.PropertyKind.EXDATE_PROPERTY)
    for t in dates:
        new = I.Property.new_exdate
        comp.add_property(_zoned(new, t, tzid) if tzid and not t.is_date() else new(t))


def move_recurrence_ids(
    edited: list[I.Component], old: I.Component, new: I.Component, resolve: Resolver
) -> bool:
    """The series old became new: occurrences edited on their own keep taking the place of
    theirs, or both would show. False if it starts when it did, so nothing changed."""
    old_start, _tzid = prop_time(old, I.PropertyKind.DTSTART_PROPERTY, resolve)
    new_start, _tzid = prop_time(new, I.PropertyKind.DTSTART_PROPERTY, resolve)
    if old_start is None or new_start is None or not is_recurring(new):
        return False
    if old_start.is_date() == new_start.is_date() and time_key(old_start) == time_key(new_start):
        return False
    rule = event_from_component(new, resolve)
    for comp in edited:
        rid, _tzid = prop_time(comp, I.PropertyKind.RECURRENCEID_PROPERTY, resolve)
        if rid is not None and not rid.is_null_time():
            set_recurrence_id(comp, moved_time(rid, old_start, new_start, rule))
    return True


def with_occurrence(series: I.Component, rid: I.Time, resolve: Resolver) -> I.Component | None:
    """The series with its deleted occurrence rid back, or None if it has no place for it
    any more: it isn't deleted, or the rule has changed since."""
    key, series = time_key(rid), series.clone()
    found = False
    for prop in properties(series, I.PropertyKind.EXDATE_PROPERTY):
        t = prop.get_exdate()
        if not t.is_date():
            t = t.clone()
            t.set_timezone(_zone_of(prop, t, resolve))
        if t.is_date() == rid.is_date() and time_key(t) == key:
            series.remove_property(prop)
            found = True
    if not found:
        return None
    day = to_local(rid)
    around = instances(series, day - timedelta(days=1), day + timedelta(days=2), resolve)
    return series if any(inst[3] == key for inst in around) else None


def read_kept(text: str) -> tuple[list[I.Component], list[I.Timezone], Resolver]:
    """Events or tasks from text made by calendar_text(), the series first; the time zones
    that come with them; and what finds a zone by its name. Raises ValueError."""
    root = component_from(text)
    kinds = (I.ComponentKind.VEVENT_COMPONENT, I.ComponentKind.VTODO_COMPONENT)
    comps = [c.clone() for c in children(root) if c.isa() in kinds] if root else []
    if not comps:
        raise ValueError("Nothing to restore")
    zones = {}
    for vtz in children(root, I.ComponentKind.VTIMEZONE_COMPONENT):
        zone = I.Timezone.new()
        if zone.set_component(vtz.clone()):
            zones[plain_tzid(zone.get_tzid())] = zone
    comps.sort(key=lambda comp: not comp.get_recurrenceid().is_null_time())

    def resolve(tzid: str | None) -> I.Timezone | None:
        return zones.get(plain_tzid(tzid)) or builtin_zone(plain_tzid(tzid))

    return comps, list(zones.values()), resolve


def rid_in_series(rid: I.Time, series: I.Component, resolve: Resolver) -> I.Time:
    """A recurrence id by the clock its series goes by: other apps may write it in UTC."""
    start, _tzid = prop_time(series, I.PropertyKind.DTSTART_PROPERTY, resolve)
    if start is None or start.is_date() or rid.is_date():
        return rid
    zone = start.get_timezone()
    return rid if zone is None or rid.get_timezone() is None else rid.convert_to_zone(zone)


def split_series(comp: I.Component, rid: I.Time, master: I.Component, resolve: Resolver) -> I.Component:
    """The series that begins at the occurrence rid of master, described by comp ("this and
    following"), as an event of its own. master still has to end before rid."""
    start, _tzid = prop_time(master, I.PropertyKind.DTSTART_PROPERTY, resolve)
    future = ECal.util_split_at_instance_ex(comp, rid, start, lambda tzid, *_rest: resolve(tzid), None)
    future = future if future is not None else comp
    future.set_uid(str(uuid.uuid4()))
    remove_all(future, I.PropertyKind.RECURRENCEID_PROPERTY)
    move_exdates(future, rid, resolve)
    return future


def small_rids(comp: I.Component, found: list[tuple]) -> list[tuple]:
    """What instances() gave for comp, with each recurrence id as (its text, its zone),
    see rid_time. A libical time takes 400 bytes, and there can be hundreds of thousands."""
    # Extra dates (RDATE) can be in another time zone than the series: keep those whole.
    if not found or comp.get_first_property(I.PropertyKind.RDATE_PROPERTY) is not None:
        return found
    first = found[0][2]
    zone = None if first.is_date() or first.is_utc() else first.get_timezone()
    return [(start, end, (rid.as_ical_string(), zone), key) for start, end, rid, key in found]


def rid_time(rid: I.Time | tuple[str, I.Timezone | None]) -> I.Time:
    """An Occurrence's recurrence id as a libical time."""
    if not isinstance(rid, tuple):
        return rid
    text, zone = rid
    t = I.Time.new_from_string(text)
    if zone is not None:
        t.set_timezone(zone)
    return t


def rid_string(rid: I.Time) -> str:
    return rid.as_ical_string()


def is_recurring(comp: I.Component) -> bool:
    """Has a rule or extra dates, so it stands for more than one occurrence."""
    return any(
        comp.get_first_property(kind) is not None
        for kind in (I.PropertyKind.RRULE_PROPERTY, I.PropertyKind.RDATE_PROPERTY)
    )


FAST_FORWARD_AFTER = timedelta(days=90)  # skip ahead in series that began longer ago
DAILY_OR_LONGER = (
    I.RecurrenceFrequency.DAILY_RECURRENCE,
    I.RecurrenceFrequency.WEEKLY_RECURRENCE,
    I.RecurrenceFrequency.MONTHLY_RECURRENCE,
    I.RecurrenceFrequency.YEARLY_RECURRENCE,
)


def _wall(t: I.Time) -> datetime:
    return datetime(t.get_year(), t.get_month(), t.get_day(), t.get_hour(), t.get_minute(), t.get_second())


def _zone_of(prop: I.Property, t: I.Time, resolve: Resolver) -> I.Timezone | None:
    param = prop.get_first_parameter(I.ParameterKind.TZID_PARAMETER)
    if param:
        return resolve(param.get_tzid())
    return I.Timezone.get_utc_timezone() if t.is_utc() else local_zone()


def fast_forward(comp: I.Component, before: datetime, resolve: Resolver) -> I.Component:
    """comp, or a copy that starts at one of its instances shortly before `before`.

    Expanding steps through every instance since the first, which is slow for a
    series that began years ago. Moving the start to a later instance gives the
    same instances from there on, as long as the rule doesn't count instances
    (COUNT) and the event is an ordinary one (one RRULE, no EXRULE).
    """
    rrules = properties(comp, I.PropertyKind.RRULE_PROPERTY)
    start_prop = comp.get_first_property(I.PropertyKind.DTSTART_PROPERTY)
    if len(rrules) != 1 or start_prop is None or comp.get_first_property(I.PropertyKind.EXRULE_PROPERTY):
        return comp
    rule = rrules[0].get_rrule()
    if rule.get_count() or rule.get_freq() not in DAILY_OR_LONGER:
        return comp
    dtstart = start_prop.get_dtstart()
    end_prop = comp.get_first_property(I.PropertyKind.DTEND_PROPERTY)
    dtend = end_prop.get_dtend() if end_prop else None
    timed_end = dtend is not None and not dtend.is_date()
    if timed_end:
        # Instances last as long as the event in absolute time; keep that exactly.
        if (end_prop.get_first_parameter(I.ParameterKind.TZID_PARAMETER) is None) != (
            start_prop.get_first_parameter(I.ParameterKind.TZID_PARAMETER) is None
        ):
            return comp
        start_zone, end_zone = _zone_of(start_prop, dtstart, resolve), _zone_of(end_prop, dtend, resolve)
        if start_zone is None or end_zone is None or start_zone.get_tzid() != end_zone.get_tzid():
            return comp
        seconds = dtend.as_timet_with_zone(end_zone) - dtstart.as_timet_with_zone(start_zone)
        length = timedelta(seconds=max(seconds, 0))
    else:
        length = _wall(dtend) - _wall(dtstart) if dtend else timedelta(0)
    # Two days' margin covers any difference between the event's and the local time zone.
    anchor = before - max(length, timedelta(0)) - timedelta(days=2)
    if _wall(dtstart) > anchor - FAST_FORWARD_AFTER:
        return comp
    # Near a daylight saving change the copy's start and end could be an hour more
    # or less apart than the event's, so then start from an earlier instance.
    for back in (0, 8, 40, 200, 400):
        at = anchor - timedelta(days=back)
        try:
            recur = I.RecurIterator.new(rule, dtstart)
        except TypeError:  # libical has no instances for it (February 30)
            return comp
        if not recur.set_start(make_date(at.date()) if dtstart.is_date() else make_time(at, None)):
            return comp
        first = recur.next()
        if first is None or first.is_null_time():
            return comp  # the rule ends before then (only RDATEs, if any, remain)
        shift = _wall(first) - _wall(dtstart)
        start = dtstart.clone()
        start.adjust(shift.days, 0, 0, shift.seconds)
        end = None
        if dtend is not None:
            end = dtend.clone()
            end.adjust(shift.days, 0, 0, shift.seconds)
            if timed_end and (
                end.as_timet_with_zone(end_zone) - start.as_timet_with_zone(start_zone)
                != length.total_seconds()
            ):
                continue
        copy = comp.clone()
        copy.get_first_property(I.PropertyKind.DTSTART_PROPERTY).set_dtstart(start)
        if end is not None:
            copy.get_first_property(I.PropertyKind.DTEND_PROPERTY).set_dtend(end)
        return copy
    return comp


SECONDS = {
    "SECONDLY": 1,
    "MINUTELY": 60,
    "HOURLY": 3600,
    "DAILY": 86400,
    "WEEKLY": 7 * 86400,
    "MONTHLY": 28 * 86400,
    "YEARLY": 365 * 86400,
}


def too_many(comp: I.Component, start: datetime, end: datetime) -> bool:
    """Would working out the instances in [start, end) take (practically) forever?"""
    steps, found = effort(comp, start, end)
    return steps > MAX_STEPS or found > MAX_INSTANCES


def effort(comp: I.Component, start: datetime, end: datetime) -> tuple[float, float]:
    """How many instances are stepped through for those in [start, end), and how many of them
    are in it: an estimate, from how often the rule repeats and when it ends."""
    all_steps = all_found = 0.0
    start_prop = comp.get_first_property(I.PropertyKind.DTSTART_PROPERTY)
    if start_prop is None:
        return 0.0, 0.0
    first = _wall(start_prop.get_dtstart())
    for kind in (I.PropertyKind.RRULE_PROPERTY, I.PropertyKind.EXRULE_PROPERTY):
        for prop in properties(comp, kind):
            rule = dict(
                part.split("=", 1)
                for part in (prop.get_value_as_string() or "").upper().split(";")
                if "=" in part
            )
            seconds = SECONDS.get(rule.get("FREQ", ""), 86400)
            if "BYMONTH" in rule:  # a yearly rule with these can be every month…
                seconds = min(seconds, SECONDS["MONTHLY"])
            if any(part in rule for part in ("BYDAY", "BYMONTHDAY", "BYYEARDAY", "BYWEEKNO")):
                seconds = min(seconds, 86400)  # … or every day
            per = 1.0  # several times in each: BYHOUR=9,12 in a daily rule
            kept = 1.0  # or only some of them: BYHOUR=9,12 in an hourly rule
            for part, unit, of in (("BYHOUR", 3600, 24), ("BYMINUTE", 60, 60), ("BYSECOND", 1, 60)):
                if part in rule:
                    listed = rule[part].count(",") + 1
                    if seconds > unit:
                        per *= listed
                    else:
                        kept *= min(1.0, listed / of)
            if "BYDAY" in rule:
                kept *= min(1.0, (rule["BYDAY"].count(",") + 1) / 7)
            interval = rule.get("INTERVAL", "1")
            step = seconds * (max(1, int(interval)) if interval.isdecimal() else 1) / per
            last = end
            until = re.match(r"(\d{4})(\d\d)(\d\d)", rule.get("UNTIL", ""))
            if until:
                try:
                    last = min(end, datetime(*map(int, until.groups())) + timedelta(days=2))
                except (ValueError, OverflowError):
                    pass
            count = rule.get("COUNT", "")
            # Only without BY… parts: those can skip any number of steps for each it counts.
            counted = count.isdecimal() and not any(part.startswith("BY") for part in rule)
            most = int(count) if counted else MAX_STEPS * 2
            steps = min((last - first).total_seconds() / step, most)
            found = min((last - max(first, start)).total_seconds() / step * kept, most)
            all_steps, all_found = max(all_steps, steps), max(all_found, found)
    return all_steps, all_found


def first_only(comp: I.Component) -> I.Component:
    """A copy that doesn't repeat."""
    comp = comp.clone()
    for kind in (
        I.PropertyKind.RRULE_PROPERTY,
        I.PropertyKind.EXRULE_PROPERTY,
        I.PropertyKind.RDATE_PROPERTY,
        I.PropertyKind.EXDATE_PROPERTY,
    ):
        remove_all(comp, kind)
    return comp


def expand(
    comp: I.Component, start: datetime, end: datetime, resolve: Resolver
) -> list[tuple[datetime, datetime, I.Time, int]]:
    """Instances of a recurring component overlapping [start, end):
    (start, end, rid, time_key(rid)), with times as in to_local.

    A series can have tens of thousands of instances a year, so what's the same
    for all of them (all-day, floating or in a time zone) is decided once, at the
    first, and each instance is converted with as few calls into libical as can be.

    A rule that would take forever (see too_many) only gives the first instance.
    """
    if too_many(comp, start, end):
        comp = first_only(comp)
    out = []
    kinds: list = []  # for the start and the end: "date", "floating" or their zone

    def kind_of(t: I.Time):
        if t.is_date():
            return "date"
        zone = t.get_timezone()
        if zone is None and not t.is_utc():
            return "floating"
        return zone or I.Timezone.get_utc_timezone()

    def convert(t: I.Time, kind) -> tuple[datetime, int | None]:
        if kind == "date":
            local = datetime(t.get_year(), t.get_month(), t.get_day())
            return local, int(local.timestamp())
        if kind == "floating":  # already local; its key is in the local zone (time_key)
            local = datetime(
                t.get_year(), t.get_month(), t.get_day(), t.get_hour(), t.get_minute(), t.get_second()
            )
            return local, None
        stamp = t.as_timet_with_zone(kind)
        return datetime.fromtimestamp(stamp), stamp

    def on_instance(_icomp, s, e, *_rest):
        if not kinds:
            kinds.extend((kind_of(s), kind_of(e)))
        s_local, key = convert(s, kinds[0])
        e_local, _ = convert(e, kinds[1])
        if key is None:
            key = s.as_timet_with_zone(local_zone())
        out.append((s_local, e_local, s.clone(), key))
        return len(out) < MAX_INSTANCES

    s_t, e_t = timet_range(start, end)
    ECal.recur_generate_instances_sync(
        comp, s_t, e_t, on_instance, None, lambda tzid, *_r: resolve(tzid), None, local_zone(), None
    )
    return out


def instances(
    comp: I.Component,
    start: datetime,
    end: datetime,
    resolve: Resolver,
    allow: Callable[[float, float], bool] | None = None,
) -> list[tuple[datetime, datetime, I.Time, int]]:
    """Like expand, but quick for a series that began long ago. allow: is asked with what
    effort() says; if it says no, there's only the first instance."""
    series = fast_forward(comp, start, resolve)
    if allow is not None and not allow(*effort(series, start, end)):
        return expand(first_only(comp), start, end, resolve)
    if series is not comp and too_many(series, start, end):
        series = first_only(comp)  # comp's own first instance, not one it was moved to
    return expand(series, start, end, resolve)


def calendar_text(components: list[I.Component], zones: list[I.Timezone]) -> str:
    """A complete VCALENDAR (for export)."""
    cal = I.Component.new_vcalendar()
    cal.add_property(I.Property.new_version("2.0"))
    cal.add_property(I.Property.new_prodid("-//Din//Din//EN"))
    seen = set()
    for zone in zones:
        if zone and zone.get_tzid() not in seen and zone.get_tzid() != "UTC":
            seen.add(zone.get_tzid())
            vtz = zone.get_component()
            if vtz:
                cal.add_component(vtz.clone())
    for comp in components:
        cal.add_component(comp.clone())
    drop_empty_errors(cal)
    return cal.as_ical_string()


def unique_uids(root: I.Component) -> None:
    """Give events without a UID one, and events that share another's UID their own, or
    changing one of them would change (or lose) the other. The same file always gets the
    same UIDs. (Edited occurrences share their series' UID, as they should.)"""
    seen = set()
    for kind in (I.ComponentKind.VEVENT_COMPONENT, I.ComponentKind.VTODO_COMPONENT):
        for n, comp in enumerate(children(root, kind)):
            uid = comp.get_uid()
            if uid and not comp.get_recurrenceid().is_null_time():
                continue  # part of a series, which may come before or after it
            if uid and uid not in seen:
                seen.add(uid)
                continue
            uid = str(uuid.uuid5(uuid.NAMESPACE_OID, f"{n}\n{comp.as_ical_string()}"))
            comp.set_uid(uid)
            seen.add(uid)


def parse_calendar(text: str) -> tuple[list[I.Component], list[I.Component]]:
    """Events and VTIMEZONEs from .ics text. Raises ValueError if it isn't any."""
    root = component_from(text)
    if root is None:
        raise ValueError("Not an iCalendar file")
    if root.isa() == I.ComponentKind.VEVENT_COMPONENT:
        if not root.get_uid():
            root.set_uid(str(uuid.uuid5(uuid.NAMESPACE_OID, text)))
        drop_empty_errors(root)
        return [root], []
    unique_uids(root)
    drop_empty_errors(root)
    events = [c.clone() for c in children(root, I.ComponentKind.VEVENT_COMPONENT)]
    zones = [c.clone() for c in children(root, I.ComponentKind.VTIMEZONE_COMPONENT)]
    return events, zones


# -- free and busy times (VFREEBUSY) -----------------------------------------------


def busy_request(me: str, who: Iterable[str], start: datetime, end: datetime, uid: str | None) -> str:
    """What a calendar server is asked with (RFC 6638): when these people are busy.
    uid: an event that doesn't count, as it's the one to find a time for."""
    if not me.isprintable():
        raise ValueError("Not an address")
    utc = I.Timezone.get_utc_timezone()

    def at(moment: datetime) -> I.Time:
        return I.Time.new_from_timet_with_zone(int(moment.timestamp()), False, utc)

    asked = I.Component.new(I.ComponentKind.VFREEBUSY_COMPONENT)
    asked.set_uid(str(uuid.uuid4()))
    asked.set_dtstamp(at(datetime.now()))
    asked.set_dtstart(at(start))
    asked.set_dtend(at(end))
    asked.add_property(I.Property.new_organizer(f"mailto:{me}"))
    for email in who:
        if email.isprintable():  # libical would write a line break as one: a line of its own
            asked.add_property(I.Property.new_attendee(f"mailto:{email}"))
    if uid:  # as Apple's servers know it; others leave it aside
        mask = I.Property.new_x(uid)
        mask.set_x_name("X-CALENDARSERVER-MASK-UID")
        asked.add_property(mask)
    whole = I.Component.new_vcalendar()
    whole.add_property(I.Property.new_version("2.0"))
    whole.add_property(I.Property.new_prodid(PRODID))
    whole.add_property(I.Property.new_method(I.PropertyMethod.REQUEST))
    whole.add_component(asked)
    return whole.as_ical_string()


def busy_times(comp: I.Component) -> tuple[str, list[tuple[datetime, datetime]]]:
    """From an answer: whose it is (in small letters), and when they're busy. Tentative
    counts too: that time is spoken for. Raises ValueError if any of it can't be read, as
    that person would look free then."""
    if comp.isa() == I.ComponentKind.VCALENDAR_COMPONENT:
        comp = comp.get_first_component(I.ComponentKind.VFREEBUSY_COMPONENT)
        if comp is None:
            return "", []
    whose = comp.get_first_property(I.PropertyKind.ATTENDEE_PROPERTY)
    spans = []
    for wrong in properties(comp, I.PropertyKind.XLICERROR_PROPERTY):  # libical left it out
        said = wrong.get_value_as_string() or ""
        if "FREEBUSY" in said and not said.startswith(EMPTY_ERROR):  # "FREEBUSY:": never busy
            raise ValueError("Busy times that can't be read")
    for prop in properties(comp, I.PropertyKind.FREEBUSY_PROPERTY):
        kind = prop.get_first_parameter(I.ParameterKind.FBTYPE_PARAMETER)
        if kind is not None and kind.get_fbtype() == I.ParameterFbtype.FREE:
            continue
        period = prop.get_freebusy()
        first, last = period.get_start(), period.get_end()
        if first.is_null_time():  # "FREEBUSY:", never
            continue
        try:
            if not (first.is_valid_time() and last.is_valid_time()):
                raise ValueError("A time that doesn't exist")
            start = to_local(first)
            length = timedelta(seconds=period.get_duration().as_int())
            end = start + length if last.is_null_time() else to_local(last)
        except (OverflowError, OSError) as e:
            raise ValueError("A time too far away") from e
        if end < start:  # also a length too big for libical
            raise ValueError("It ends before it begins")
        if end > start:
            spans.append((start, end))
    return (email_of(whose.get_attendee()).casefold() if whose else ""), sorted(spans)


# -- tasks (VTODO) ---------------------------------------------------------------


def task_from_component(
    comp: I.Component, resolve: Resolver, task_list: str | None = None, readonly: bool = False
) -> Task:
    due_t, _tzid = prop_time(comp, I.PropertyKind.DUE_PROPERTY, resolve)
    due = None
    if due_t is not None and not due_t.is_null_time():
        due = to_local(due_t).date() if due_t.is_date() else to_local(due_t)
    status = comp.get_first_property(I.PropertyKind.STATUS_PROPERTY)
    done = bool(status and status.get_status() == I.PropertyStatus.COMPLETED) or bool(
        comp.get_first_property(I.PropertyKind.COMPLETED_PROPERTY)
    )
    return Task(
        title=comp.get_summary() or "",
        due=due,
        done=done,
        notes=comp.get_description() or "",
        list=task_list,
        uid=comp.get_uid(),
        readonly=readonly,
        raw=comp,
        priority=_priority(comp),
        rrule=_rrule_text(comp) if due is not None else "",
        reminder=next((m for m in map(_due_alarm_minutes, _alarms(comp)) if m is not None), None),
        parent=_parent(comp),
        order=_order(comp),
    )


def _priority(comp: I.Component) -> int:
    prop = comp.get_first_property(I.PropertyKind.PRIORITY_PROPERTY)
    return min(max(prop.get_priority(), 0), 9) if prop else 0


def _rrule_text(comp: I.Component) -> str:
    prop = comp.get_first_property(I.PropertyKind.RRULE_PROPERTY)
    return prop.get_value_as_string() if prop else ""


def _parent_prop(comp: I.Component) -> I.Property | None:
    for prop in properties(comp, I.PropertyKind.RELATEDTO_PROPERTY):
        param = prop.get_first_parameter(I.ParameterKind.RELTYPE_PARAMETER)
        if param is None or param.get_reltype() == I.ParameterReltype.PARENT:
            return prop
    return None


def _parent(comp: I.Component) -> str | None:
    prop = _parent_prop(comp)
    return (prop.get_relatedto() or None) if prop else None


def _order(comp: I.Component) -> int:
    prop = x_property(comp, ORDER_PROPERTY)
    try:
        return int(prop.get_value_as_string()) if prop else 0
    except ValueError:
        return 0


def _due_alarm_minutes(alarm: I.Component) -> int | None:
    """How long before the task is due; None for an alarm at another kind of time.
    Some apps count from the start, which for them is when it's due."""
    prop = alarm.get_first_property(I.PropertyKind.TRIGGER_PROPERTY)
    trigger = prop.get_trigger() if prop else None
    if trigger is None or trigger.is_bad_trigger() or not trigger.get_time().is_null_time():
        return None
    return -trigger.get_duration().as_int() // 60


def _set_due_alarm(comp: I.Component, minutes: int | None, title: str) -> None:
    for alarm in _alarms(comp):
        if _due_alarm_minutes(alarm) is not None:
            comp.remove_component(alarm)
    if minutes is None:
        return
    _add_alarm(comp, minutes, title)
    trigger = _alarms(comp)[-1].get_first_property(I.PropertyKind.TRIGGER_PROPERTY)
    trigger.add_parameter(I.Parameter.new_related(I.ParameterRelated.END))


def _set_repeat(comp: I.Component, task: Task, before: Task | None) -> None:
    """Repeating tasks have a start as well, the same as when they're due, or some apps
    don't repeat them. A start of its own moves along."""
    if before is not None and (task.rrule, task.due) == (before.rrule, before.due):
        return
    if before is None or task.rrule != before.rrule:
        remove_all(comp, I.PropertyKind.RRULE_PROPERTY)
        if task.rrule and task.due is not None:
            comp.add_property(I.Property.new_rrule(I.Recurrence.new_from_string(task.rrule)))
    start, _tzid = prop_time(comp, I.PropertyKind.DTSTART_PROPERTY, builtin_zone)
    if task.due is None or (start is None and not task.rrule):
        return
    was = None if start is None else (to_local(start).date() if start.is_date() else to_local(start))
    remove_all(comp, I.PropertyKind.DTSTART_PROPERTY)
    if not task.rrule and before is not None and was == before.due:
        return  # it was only there for the rule
    new = task.due
    if was is not None and before is not None and type(was) is type(before.due) is type(new):
        new = task.due - (before.due - was)
    if isinstance(new, datetime):
        tzid = local_tzid()
        comp.add_property(_zoned(I.Property.new_dtstart, make_time(new, builtin_zone(tzid)), tzid))
    else:
        comp.add_property(I.Property.new_dtstart(make_date(new)))


def component_from_task(task: Task, base: I.Component | None = None) -> I.Component:
    comp = base.clone() if base is not None else I.Component.new_vtodo()
    drop_empty_errors(comp)
    if not comp.get_uid():
        comp.set_uid(task.uid or str(uuid.uuid4()))
    comp.set_summary(task.title)
    _set_text(comp, I.PropertyKind.DESCRIPTION_PROPERTY, task.notes, I.Property.new_description)
    remove_all(comp, I.PropertyKind.DUE_PROPERTY)
    if isinstance(task.due, datetime):
        tzid = local_tzid()
        comp.add_property(_zoned(I.Property.new_due, make_time(task.due, builtin_zone(tzid)), tzid))
    elif task.due is not None:
        comp.add_property(I.Property.new_due(make_date(task.due)))
    before = task_from_component(base, builtin_zone) if base is not None else None
    _set_repeat(comp, task, before)
    if task.priority != (before.priority if before else 0):
        remove_all(comp, I.PropertyKind.PRIORITY_PROPERTY)
        if task.priority:
            comp.add_property(I.Property.new_priority(task.priority))
    if task.reminder != (before.reminder if before else None):
        _set_due_alarm(comp, task.reminder, task.title)
    if task.parent != (before.parent if before else None):
        if old := _parent_prop(comp):
            comp.remove_property(old)
        if task.parent:
            comp.add_property(I.Property.new_relatedto(task.parent))
    if task.order != (before.order if before else 0):
        if old := x_property(comp, ORDER_PROPERTY):
            comp.remove_property(old)
        prop = I.Property.new_x(str(task.order))
        prop.set_x_name(ORDER_PROPERTY)
        comp.add_property(prop)
    was_done = before.done if before else False
    if task.done != was_done or base is None:
        for kind in (
            I.PropertyKind.STATUS_PROPERTY,
            I.PropertyKind.COMPLETED_PROPERTY,
            I.PropertyKind.PERCENTCOMPLETE_PROPERTY,
        ):
            remove_all(comp, kind)
        comp.add_property(
            I.Property.new_status(I.PropertyStatus.COMPLETED if task.done else I.PropertyStatus.NEEDSACTION)
        )
        comp.add_property(I.Property.new_percentcomplete(100 if task.done else 0))
        if task.done:
            now = I.Time.new_current_with_zone(I.Timezone.get_utc_timezone())
            comp.add_property(I.Property.new_completed(now))
    return comp


def _zoned(new_prop, t: I.Time, tzid: str) -> I.Property:
    prop = new_prop(t)
    if not prop.get_first_parameter(I.ParameterKind.TZID_PARAMETER):
        prop.add_parameter(I.Parameter.new_tzid(tzid))
    return prop
