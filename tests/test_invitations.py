# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Invitations, busy or free, private events and video meeting links."""

from dataclasses import replace
from datetime import datetime

import gi

gi.require_version("ICalGLib", "3.0")
from gi.repository import ICalGLib as I

from din.model import ical
from din.model.meetings import find_meeting
from din.model.models import Attendee, Event, Reply

INVITE = """BEGIN:VEVENT
UID:invite-1@example.com
DTSTAMP:20261101T120000Z
DTSTART:20261120T150000Z
DTEND:20261120T160000Z
SUMMARY:Quarterly review
ORGANIZER;CN=Alex Chen:mailto:alex@example.com
ATTENDEE;CN=Alex Chen;PARTSTAT=ACCEPTED;ROLE=CHAIR:mailto:alex@example.com
ATTENDEE;CN=Sam;PARTSTAT=NEEDS-ACTION;RSVP=TRUE;X-GOOGLE-SPECIAL=1:mailto:sam@example.com
ATTENDEE;PARTSTAT=DECLINED:mailto:kim@example.com
TRANSP:TRANSPARENT
CLASS:CONFIDENTIAL
END:VEVENT"""


def read(text: str) -> Event:
    comp = I.Component.new_from_string(text)
    return ical.event_from_component(comp, ical.builtin_zone).load_people()


def write(ev: Event, me: str | None = None) -> str:
    return ical.component_from_event(ev, ev.raw, me=me).as_ical_string()


def test_reads_organizer_attendees_and_replies():
    ev = read(INVITE)
    assert ev.organizer == Attendee("alex@example.com", "Alex Chen", Reply.YES) or (
        ev.organizer.email,
        ev.organizer.name,
    ) == ("alex@example.com", "Alex Chen")
    assert [(a.email, a.name, a.reply) for a in ev.attendees] == [
        ("alex@example.com", "Alex Chen", Reply.YES),
        ("sam@example.com", "Sam", Reply.NONE),
        ("kim@example.com", "", Reply.NO),
    ]
    assert not ev.busy and ev.private
    assert ev.my_reply("SAM@example.com") == Reply.NONE  # case doesn't matter
    assert ev.my_reply("alex@example.com") is None  # the organizer isn't asked
    assert ev.my_reply("nobody@example.com") is None


def test_replying_changes_only_your_answer_and_keeps_the_rest():
    ev = read(INVITE)
    ev.attendee("sam@example.com").reply = Reply.MAYBE
    text = write(ev)
    assert "PARTSTAT=TENTATIVE" in text and "X-GOOGLE-SPECIAL=1" in text and "RSVP=TRUE" in text
    back = read(text)
    assert back.attendee("sam@example.com").reply == Reply.MAYBE
    assert back.attendee("kim@example.com").reply == Reply.NO
    assert back.organizer.email == "alex@example.com" and "ROLE=CHAIR" in text


def test_inviting_people_makes_you_the_organizer():
    ev = Event(
        "Lunch",
        datetime(2026, 11, 20, 12),
        datetime(2026, 11, 20, 13),
        attendees=[Attendee("sam@example.com", "Sam")],
    )
    text = ical.component_from_event(ev, me="me@example.com").as_ical_string()
    back = read(text)
    assert back.organizer.email == "me@example.com"
    assert [(a.email, a.reply) for a in back.attendees] == [("sam@example.com", Reply.NONE)]
    assert "RSVP=TRUE" in text


def test_removing_everyone_ends_your_meeting_but_not_someone_elses():
    mine = read(
        write(
            Event(
                "Lunch",
                datetime(2026, 11, 20, 12),
                datetime(2026, 11, 20, 13),
                attendees=[Attendee("sam@example.com")],
            ),
            me="me@example.com",
        )
    )
    mine.raw = I.Component.new_from_string(write(mine, me="me@example.com"))
    mine.attendees = []
    assert "ORGANIZER" not in write(mine, me="me@example.com")


def test_busy_and_private_are_written_only_when_set_or_changed():
    plain = Event("Gym", datetime(2026, 11, 20, 7), datetime(2026, 11, 20, 8))
    text = ical.component_from_event(plain).as_ical_string()
    assert "TRANSP" not in text and "CLASS" not in text
    free = replace(plain, busy=False, private=True)
    back = read(ical.component_from_event(free).as_ical_string())
    assert not back.busy and back.private
    back.busy, back.private = True, False
    again = read(write(back))
    assert again.busy and not again.private


def test_finds_meeting_links():
    def meeting(**fields):
        found = find_meeting(Event("Call", datetime(2026, 11, 20, 9), datetime(2026, 11, 20, 10), **fields))
        return (found.service, found.url) if found else None

    assert meeting(location="https://meet.google.com/abc-defg-hij") == (
        "Google Meet",
        "https://meet.google.com/abc-defg-hij",
    )
    assert meeting(notes="Join: https://us02web.zoom.us/j/8123456789?pwd=Ab12, passcode 1") == (
        "Zoom",
        "https://us02web.zoom.us/j/8123456789?pwd=Ab12",
    )
    assert (
        meeting(url="https://teams.microsoft.com/l/meetup-join/19%3ameeting_x%40thread.v2/0")[0]
        == "Microsoft Teams"
    )
    assert meeting(notes="See https://meet.jit.si/TaaraStandup.") == (
        "Jitsi Meet",
        "https://meet.jit.si/TaaraStandup",
    )
    assert meeting(location="Room 4", notes="https://zoom.us/") is None  # a home page, not a meeting
    assert meeting(location="Café Luna") is None


def test_guests_are_read_only_when_needed_and_never_dropped_on_save():
    lazy = ical.event_from_component(I.Component.new_from_string(INVITE), ical.builtin_zone)
    assert lazy.people_loader is not None and lazy.attendees == []  # not read yet
    lazy.title = "Quarterly review (moved)"  # an edit that doesn't touch the guests
    text = ical.component_from_event(lazy, lazy.raw).as_ical_string()
    assert text.count("ATTENDEE") == 3 and "ORGANIZER" in text
    assert lazy.my_reply("sam@example.com") == Reply.NONE  # reads them on demand


def test_guest_email_check_rejects_what_does_not_belong_in_an_address():
    from din.widgets.editor import EMAIL

    assert EMAIL.fullmatch("sam.lee+work@example.co.uk")
    for bad in (
        "sam@example",
        "sam example@x.com",
        "a;ROLE=CHAIR@x.com",
        "<sam@x.com>",
        "sam@x.com,kim@y.com",
        'sa"m@x.com',
        "mailto:sam@x.com",
    ):
        assert not EMAIL.fullmatch(bad), bad


def test_tentative_is_written_only_when_it_changes():
    plain = read(write(Event("Gym", datetime(2026, 11, 20, 7), datetime(2026, 11, 20, 8))))
    assert not plain.tentative and "STATUS" not in write(plain)
    maybe = read(write(replace(plain, tentative=True)))
    assert maybe.tentative and "STATUS:TENTATIVE" in write(maybe)
    sure = write(replace(maybe, tentative=False))
    assert "STATUS:CONFIRMED" in sure and "TENTATIVE" not in sure
