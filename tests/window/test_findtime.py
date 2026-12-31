# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Find a Time, in the event dialog: what guests' calendars say, and choosing a time."""

import os
from datetime import date, datetime, time, timedelta

import pytest

import din.application  # noqa: F401  (loads the UI files)
from din.model.accounts import Problem
from din.model.freetimes import next_days
from din.model.models import Attendee, Event, Freq, Reply

from gi.repository import Adw, Gio, Gtk  # isort: skip

HOUR = timedelta(hours=1)
[DAY] = next_days(date.today(), 1, range(5))  # the next workday
NINE = datetime.combine(DAY, time(9))
KIM, SAM = "Kim@example.org", "sam@example.org"


@pytest.fixture
def asked(din, monkeypatch):
    """An account that sends invitations; its answer is the last thing in the list."""
    calls, answer = [], [{}, None]
    cal = din.backend.calendar(din.window.default_calendar())
    monkeypatch.setattr(cal, "email", "ana@example.org", raising=False)

    def busy_times(_cal, who, start, end, uid, done):
        calls.append((who, start, end, uid))
        done(*answer)
        return Gio.Cancellable()

    monkeypatch.setattr(din.window.accounts, "busy_times", busy_times)
    din.reply = lambda busy, problem=None: answer.__setitem__(slice(None), [busy, problem])
    return calls


def form(din, uid=None, start=NINE, saved=None, guests=(KIM, SAM)):
    """The event dialog, on its Find a Time page."""
    event = Event("Plan", start, start + HOUR, calendar=din.window.default_calendar(), uid=uid)
    event.attendees = [Attendee(email) for email in guests]
    event.organizer = Attendee("ana@example.org")
    din.window._editor(event, "Event", lambda *a: (saved if saved is not None else []).append(a))
    din.wait(din.window.get_visible_dialog)
    din.settle()
    editor = din.window.get_visible_dialog()
    if editor._find_row:
        editor._find_row.emit("activated")
        din.pause(0.5)
    return editor


def times(din, page, day=DAY) -> list[str]:
    out = []

    def walk(widget):
        child = widget.get_first_child()
        while child:
            if isinstance(child, Adw.WrapBox):
                button = child.get_first_child()
                while button:
                    out.append(button.get_label())
                    button = button.get_next_sibling()
                out.append("|")
            walk(child)
            child = child.get_next_sibling()

    walk(page)
    return out[: out.index("|")] if "|" in out else out


def picture(din, name: str) -> None:
    """With DIN_SHOTS=FOLDER, to look at."""
    if folder := os.environ.get("DIN_SHOTS"):
        window = din.window
        snapshot = Gtk.Snapshot()
        Gtk.WidgetPaintable.new(window).snapshot(snapshot, window.get_width(), window.get_height())
        window.get_renderer().render_texture(snapshot.to_node(), None).save_to_png(f"{folder}/{name}.png")


def test_a_time_that_suits_everyone(din, asked):
    din.add("Mine", NINE)
    din.reply({KIM.casefold(): [(NINE + HOUR, NINE + 2 * HOUR)], SAM: []})
    editor = form(din)
    page = editor.nav.get_visible_page()
    picture(din, "find-time")
    assert page.get_tag() == "find-time"
    [(who, start, _end, uid)] = asked
    assert who == [KIM.casefold(), SAM] and start == datetime.combine(DAY, time()) and uid is None
    shown = times(din, page)
    assert shown[0] in ("11:00", "11 AM", "11:00 AM")  # not while you, or Kim, are busy
    din.find(page, Gtk.Button, lambda b: b.get_label() == shown[0]).emit("clicked")
    din.pause(0.5)
    assert editor.nav.get_visible_page() is editor.event_page
    assert (editor._start(), editor._end()) == (NINE + 2 * HOUR, NINE + 3 * HOUR)


def test_guests_that_arent_known_are_named(din, asked):
    din.reply({KIM.casefold(): []})
    page = form(din).nav.get_visible_page()
    picture(din, "find-time-unknown")
    assert din.find(page, Gtk.Label, lambda w: SAM in w.get_label() and "couldn’t find out" in w.get_label())


def test_the_event_itself_doesnt_count(din, asked):
    din.reply({KIM.casefold(): [(NINE, NINE + HOUR)], SAM: []})
    shown = times(din, form(din, uid="saved").nav.get_visible_page())
    assert asked[0][3] == "saved" and shown[0] in ("09:00", "9:00", "9 AM", "9:00 AM")
    page = din.window.get_visible_dialog().nav.get_visible_page()
    assert din.find(page, Gtk.Label, lambda w: "Din can’t tell" in w.get_label())


def test_the_same_time_counts_for_who_wasnt_invited(din, asked):
    """A guest just added, or one who declined, has something else then."""
    din.reply({KIM.casefold(): [], SAM: [(NINE, NINE + HOUR)]})
    event = Event("Plan", NINE, NINE + HOUR, calendar=din.window.default_calendar(), uid="saved")
    event.organizer = Attendee("ana@example.org")
    event.attendees = [Attendee(KIM), Attendee(SAM, reply=Reply.NO)]
    din.window._editor(event, "Event", lambda *_a: None)
    din.wait(din.window.get_visible_dialog)
    din.settle()
    editor = din.window.get_visible_dialog()
    editor._find_row.emit("activated")
    din.pause(0.5)
    assert times(din, editor.nav.get_visible_page())[0] in ("10:00", "10 AM", "10:00 AM")


def test_the_rest_of_a_series_counts(din, asked):
    din.add("Standup", NINE, freq=Freq.DAILY, count=10)
    [first, second, *_] = din.backend.occurrences(NINE, NINE + timedelta(days=5))
    assert din.window.busy_between(NINE, second.end) == [(first.start, first.end), (second.start, second.end)]
    but = first.event.uid, first.start
    assert din.window.busy_between(NINE, second.end, but) == [(second.start, second.end)]


def test_when_nobody_is_ever_free(din, asked):
    always = [(NINE - timedelta(days=1), NINE + timedelta(days=30))]
    din.reply({KIM.casefold(): always, SAM: []})
    editor = form(din)
    page = editor.nav.get_visible_page()
    picture(din, "find-time-none")
    row = din.find(page, Adw.ActionRow, lambda r: r.get_subtitle() == f"Busy: {KIM}")
    row.emit("activated")
    din.pause(0.5)
    assert editor.nav.get_visible_page() is editor.event_page


def test_a_failure_can_be_tried_again(din, asked):
    din.reply(None, Problem("offline", "no answer"))
    page = form(din).nav.get_visible_page()
    picture(din, "find-time-failed")
    again = din.find(page, Gtk.Button, lambda b: b.get_label() == "_Try Again")
    din.reply({KIM.casefold(): [], SAM: []})
    again.emit("clicked")
    din.settle()
    assert times(din, page) and len(asked) == 2


def test_working_offline_asks_nobody(din, asked):
    din.app.config["work-offline"] = True
    try:
        page = form(din).nav.get_visible_page()
    finally:
        din.app.config["work-offline"] = False
    assert asked == [] and din.find(page, Adw.StatusPage)


def test_not_without_guests(din, asked):
    assert form(din, guests=("ana@example.org",))._find_row is None


def test_a_guests_name_is_only_text(din, asked, capfd):
    """Anyone can write an invitation."""
    name = "<b>Bob</b> & <a href='https://evil.invalid'>friends</a>"
    din.reply({KIM.casefold(): [(NINE - timedelta(days=1), NINE + timedelta(days=30))]})
    event = Event("Plan", NINE, NINE + HOUR, calendar=din.window.default_calendar())
    event.organizer = Attendee("ana@example.org")
    event.attendees = [Attendee(KIM, name), Attendee(SAM, name)]
    din.window._editor(event, "Event", lambda *_a: None)
    din.wait(din.window.get_visible_dialog)
    din.settle()
    editor = din.window.get_visible_dialog()
    capfd.readouterr()
    editor._find_row.emit("activated")
    din.pause(0.5)
    page = editor.nav.get_visible_page()
    row = din.find(page, Adw.ActionRow, lambda r: r.get_subtitle() == f"Busy: {name}")
    assert din.find(row, Gtk.Label, lambda w: w.get_text() == f"Busy: {name}")
    assert din.find(page, Gtk.Label, lambda w: "couldn’t find out" in w.get_text() and name in w.get_text())
    assert "markup" not in capfd.readouterr().err
