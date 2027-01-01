# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Find a Time: which times suit everyone, and what calendar servers say about them."""

from datetime import date, datetime, timedelta
from time import monotonic

import pytest

from din.model import caldav, ical
from din.model.caldav import DavError, read_busy
from din.model.findtime import best, choices
from din.model.ical import I

DAY, HOUR = date(2026, 11, 26), timedelta(hours=1)
WORK = (9 * 60, 12 * 60)


def at(hour, minute=0, day=26):
    return datetime(2026, 11, day, hour, minute)


def starts(busy, length=HOUR, now=None, hours=WORK):
    return [c.start for c in choices(busy, [(DAY, hours)], length, now or at(0)) if not c.busy]


def test_only_when_everyone_is_free():
    busy = {"me": [(at(9), at(10))], "kim": [(at(11), at(11, 30))]}
    assert starts(busy) == [at(10)]
    assert starts({}) == [at(9), at(9, 30), at(10), at(10, 30), at(11)]


def test_not_in_the_past_nor_past_the_hours():
    assert starts({}, now=at(10, 10)) == [at(10, 30), at(11)]
    assert starts({}, length=4 * HOUR) == []
    assert starts({}, hours=(9 * 60 + 20, 11 * 60)) == [at(9, 30), at(10)]
    assert starts({}, hours=(23 * 60, 24 * 60)) == [at(23)]  # until midnight


def test_an_event_over_several_days_and_one_without_a_length():
    assert starts({"kim": [(at(8, day=25), at(10, day=27))]}) == []
    assert at(10) not in starts({"kim": [(at(10), at(10, 30))]}, length=timedelta())
    assert at(10, 30) in starts({"kim": [(at(10), at(10, 30))]}, length=timedelta())


def test_the_best_when_no_time_suits_everyone():
    busy = {"": [(at(9), at(10))], "kim": [(at(9), at(11))], "sam": [(at(11), at(12))]}
    found = choices(busy, [(DAY, WORK)], HOUR, at(0))
    assert all(c.busy for c in found)
    assert [(c.start, c.busy) for c in best(found, "", 2)] == [(at(10), ("kim",)), (at(11), ("sam",))]


ANSWER = """<?xml version="1.0"?>
<C:schedule-response xmlns:D="DAV:" xmlns:C="urn:ietf:params:xml:ns:caldav">{}</C:schedule-response>"""
ONE = """<C:response><C:recipient><D:href>mailto:{who}</D:href></C:recipient>
<C:request-status>{status}</C:request-status><C:calendar-data>{text}</C:calendar-data></C:response>"""


def freebusy(who, *lines):
    return "\r\n".join(
        ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//x//EN", "METHOD:REPLY", "BEGIN:VFREEBUSY", "UID:1"]
        + ["DTSTAMP:20261101T000000Z", f"ATTENDEE:mailto:{who}", *lines, "END:VFREEBUSY", "END:VCALENDAR", ""]
    )


def local(hour, minute=0):
    """A time in UTC, as Din has it."""
    return datetime.fromisoformat(f"2026-11-26T{hour:02}:{minute:02}+00:00").astimezone().replace(tzinfo=None)


def test_reads_busy_times():
    text = freebusy(
        "Kim@Example.org",
        "FREEBUSY;FBTYPE=BUSY-TENTATIVE:20261126T120000Z/PT30M",
        "FREEBUSY:20261126T090000Z/20261126T100000Z,20261126T150000Z/PT1H",
        "FREEBUSY;FBTYPE=FREE:20261126T130000Z/PT1H",
    )
    body = ANSWER.format(ONE.format(who="Kim@Example.org", status="2.0;Success", text=text)).encode()
    assert read_busy(body) == {
        "kim@example.org": [
            (local(9), local(10)),
            (local(12), local(12, 30)),
            (local(15), local(16)),
        ]
    }


def test_who_isnt_known_never_looks_free():
    body = ANSWER.format(
        ONE.format(who="sam@example.org", status="3.7;Invalid calendar user", text="")
        + ONE.format(who="lee@example.org", status="2.0;Success", text="")
        + ONE.format(who="max@example.org", status="2.0;Success", text="not a calendar")
        + ONE.format(who="pat@example.org", status="5.3;No", text=freebusy("pat@example.org"))
        + ONE.format(who="ida@example.org", status="2.0;Success", text=freebusy("ida@example.org"))
    ).encode()
    assert read_busy(body) == {"ida@example.org": []}  # she's free all the time


@pytest.mark.parametrize(
    "line",
    [
        "20261126T090000Z/P99999999D",  # more than libical can count
        "99991231T230000Z/P9D",
        "20269999T999999Z/PT1H",
        "20261126T090000Z/-PT5H",
        "lol/wut",
        "20261126T090000Z/PT1H,lol",
    ],
)
def test_busy_times_that_cant_be_read_arent_free_ones(line):
    """And they don't keep the others from being shown."""
    body = ANSWER.format(
        ONE.format(who="kim@x.org", status="2.0", text=freebusy("kim@x.org", f"FREEBUSY:{line}"))
        + ONE.format(who="sam@x.org", status="2.0", text=freebusy("sam@x.org", "FREEBUSY:"))
    ).encode()
    assert read_busy(body) == {"sam@x.org": []}


def test_a_flood_of_busy_times_is_quick():
    many = [(at(0) + timedelta(seconds=n), at(0) + timedelta(seconds=n + 1)) for n in range(0, 200_000, 2)]
    began = monotonic()
    assert starts({"kim": many}, hours=(0, 1440)) == []
    assert monotonic() - began < 2


@pytest.mark.parametrize("end", ["\n", "\r\n", "\r"])
def test_an_address_cant_add_lines_to_the_request(end):
    trick = f"kim@example.org{end}ATTENDEE:mailto:evil@example.org"
    text = ical.busy_request("ana@example.org", [trick, "sam@example.org"], at(9), at(17), f"u{end}EVIL:1")
    lines = text.replace("\r\n ", "").splitlines()
    assert [row for row in lines if row.startswith(("ATTENDEE", "EVIL"))] == [
        "ATTENDEE:mailto:sam@example.org"
    ]
    with pytest.raises(ValueError):
        ical.busy_request(trick, ["sam@example.org"], at(9), at(17), None)


@pytest.mark.parametrize("body", [b"<html/>", b"", b"<!DOCTYPE x><x/>", ANSWER.encode()[:80]])
def test_an_answer_that_makes_no_sense(body):
    with pytest.raises(DavError) as e:
        read_busy(body)
    assert e.value.kind == caldav.SERVER


def test_what_the_server_is_asked():
    text = ical.busy_request("ana@example.org", ["kim@example.org"], at(9), at(17), "the-event")
    whole = I.Component.new_from_string(text)
    assert whole.get_method() == I.PropertyMethod.REQUEST
    asked = whole.get_first_component(I.ComponentKind.VFREEBUSY_COMPONENT)
    assert ical.to_local(asked.get_dtstart()) == at(9) and asked.get_dtstart().is_utc()
    assert ical.to_local(asked.get_dtend()) == at(17)
    lines = text.replace("\r\n ", "").splitlines()
    assert "ORGANIZER:mailto:ana@example.org" in lines and "ATTENDEE:mailto:kim@example.org" in lines
    assert "X-CALENDARSERVER-MASK-UID:the-event" in lines
