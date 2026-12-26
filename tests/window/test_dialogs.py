# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""The smaller dialogs, each doing what it's for."""

from datetime import date, datetime, time, timedelta

import pytest

import din.application  # noqa: F401  (loads the UI files)
from din.model.freetimes import next_days
from din.model.templates import Template
from din.widgets.calendars import holidays_dialog

from gi.repository import Adw, GLib, Gtk  # isort: skip

TODAY = date.today()
TEN = datetime.combine(TODAY + timedelta(days=1), time(10))


@pytest.fixture
def dialog(din):
    def opened(action: str) -> Adw.Dialog:
        din.do(action)
        din.wait(din.window.get_visible_dialog)
        din.settle()
        return din.window.get_visible_dialog()

    return opened


def press(din, dialog, label: str) -> None:
    din.find(dialog, Gtk.Button, lambda b: b.get_label() == label).emit("clicked")
    din.settle()


def test_go_to_a_date(din, dialog):
    form = dialog("jump")
    entry = din.find(form, Adw.EntryRow)
    entry.set_text("no such day")
    assert din.find(form, Gtk.Label, lambda w: w.get_label() == "Not a date Din knows")
    entry.set_text("March 3 2031")
    press(din, form, "_Go")
    assert din.window.current == date(2031, 3, 3)
    din.window.go_today()


def test_free_times_leave_out_whats_taken(din, dialog):
    [day] = next_days(TODAY, 1, range(5))  # the next workday
    din.add("Lunch", datetime.combine(day, time(12)))
    form = dialog("free-times")
    text = din.find(form, Gtk.TextView).get_buffer()
    line = next(row for row in text.props.text.splitlines() if day.strftime("%b %-d:") in row)
    assert "12:00" in line and "13:00" in line  # free until the one, and from the other
    press(din, form, "_Copy")
    assert din.window.get_clipboard().is_local()


def test_counting_down_to_an_event(din, dialog):
    din.add("Trip", TEN)
    [occ] = din.pick("Trip")
    din.window._count_down((occ.event.calendar, occ.event.uid), True)
    din.settle()
    shown = dialog("countdowns")
    row = din.find(shown, Adw.ActionRow, lambda r: r.get_title() == "Trip")
    assert row.occurrence.start == TEN
    din.find(row, Gtk.Button).emit("clicked")
    din.settle()
    assert not din.find(shown, Adw.ActionRow, lambda r: r.get_title() == "Trip")


def test_templates_are_used_and_deleted(din, dialog):
    template = Template("Gym", minutes=90, location="Fit Club")
    din.window.templates.put(template)
    shown = dialog("templates")
    row = lambda: din.find(shown, Adw.ActionRow, lambda r: r.get_title() == "Gym")  # noqa: E731
    shown._delete(template)
    assert row() is None and not din.window.templates.named("Gym")
    din.find(shown._toasts, Gtk.Button, lambda b: b.get_label() == "_Undo").emit("clicked")
    assert row() is not None
    shown._use(template)
    din.settle()
    form = din.window.get_visible_dialog()
    assert (form.title_row.get_text(), form.location_row.get_text()) == ("Gym", "Fit Club")
    din.window.templates.remove(template)


def test_holidays_are_added_read_only(din):
    before = set(din.backend.calendars)
    holidays_dialog(din.backend, din.window)
    form = din.window.get_visible_dialog()
    press(din, form, "_Add")
    din.wait(lambda: set(din.backend.calendars) - before)
    din.settle()
    [uid] = set(din.backend.calendars) - before
    cal = din.backend.calendar(uid)
    assert cal.readonly and cal.components()
    din.window.lookup_action("remove-calendar").activate(din.text(uid))
    din.answer("remove")
    din.wait(lambda: din.backend.calendar(uid) is None)


def test_only_one_calendar_shown_and_all_again(din, other):
    din.do("show-only", din.text(other))
    din.settle()
    assert [cal.uid for cal in din.backend.calendars.values() if cal.visible] == [other]
    din.do("show-all-calendars")
    din.settle()
    assert all(cal.visible for cal in din.backend.calendars.values())


def test_a_days_events_from_the_month(din):
    din.add("Lunch", TEN)
    din.window.stack.set_visible_child_name("month")
    din.pause(0.3)
    view = din.window.view()
    din.window.show_day_events(view, TEN.date(), (100, 100, 40, 20))
    popover = lambda: din.find(view, Gtk.Popover)  # noqa: E731
    din.wait(popover)
    row = din.find(popover(), Gtk.ListBoxRow, lambda r: hasattr(r, "occurrence"))
    row.get_parent().emit("row-activated", row)
    din.settle()
    assert din.window.get_visible_dialog().title_row.get_text() == "Lunch"


@pytest.mark.parametrize(("gnome", "row"), [(True, "_Online Accounts"), (False, "_Subscribe to Calendar…")])
def test_accounts_offer_only_what_the_desktop_has(din, monkeypatch, gnome, row):
    """GNOME Settings isn't there on KDE or Xfce, and a row to open it would do nothing."""
    from din.widgets import accounts

    monkeypatch.setattr(accounts, "when_gnome_settings_known", lambda then: then(gnome))
    page = accounts.AccountsPage(din.window)
    assert din.find(page._others, Adw.ActionRow).get_title() == row
    assert page._others.get_visible()


def test_without_gnomes_calendar_service_nothing_pretends_to_subscribe(din, monkeypatch):
    """On KDE the dialog closed as if it had worked, and there was no new calendar."""
    from din.widgets import accounts, calendars

    monkeypatch.setattr(din.backend, "registry", None)
    monkeypatch.setattr(din.backend, "_registry_settled", True)
    monkeypatch.setattr(accounts, "when_gnome_settings_known", lambda then: then(False))
    assert not accounts.AccountsPage(din.window)._others.get_visible()
    assert "GNOME’s calendar service" in calendars._subscribe(din.backend, "https://example.org/a.ics", "A")


def test_preferences_open_without_a_session_bus(monkeypatch):
    from din.widgets import calendars

    def none(_kind):
        raise GLib.Error("Could not connect")

    monkeypatch.setattr(calendars.Gio, "bus_get_sync", none)
    told = []
    calendars.when_gnome_settings_known(told.append)
    assert told == [False]
