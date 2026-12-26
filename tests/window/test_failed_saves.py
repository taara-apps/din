# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""When a change can't be saved (a full disk, say), what was typed isn't lost."""

from datetime import datetime, timedelta

import pytest

import din.application  # noqa: F401  (loads the UI files)
from din.model.models import Freq, Scope

from gi.repository import Adw, Gtk  # isort: skip


@pytest.mark.parametrize("alone", [False, True])
def test_quick_add_opens_the_form_with_what_was_typed(din, full_disk, alone):
    quick = din.window.quick_add
    if alone:  # din --quick-add
        quick.open_alone(lambda: None)
    else:
        din.do("new-event")
    quick.entry.set_text("Dentist tomorrow 3pm at Main St")
    quick._add()
    din.settle()
    assert din.titles() == []
    din.press("_Try Again")
    form = din.window.get_visible_dialog()
    assert form.title_row.get_text() == "Dentist" and form.location_row.get_text() == "Main St"
    full_disk()  # there's room again
    form._save()
    din.settle()
    assert din.titles() == ["Dentist"]


def test_a_task_opens_its_form(din, full_disk):
    din.window.add_task("Buy milk tomorrow")
    din.settle()
    din.press("_Try Again")
    form = din.window.get_visible_dialog()
    assert isinstance(form, Adw.Dialog)
    full_disk()
    form._save()
    din.settle()
    assert din.titles() == ["Buy milk"]


def test_a_changed_event_is_saved_as_it_was_changed(din):
    start = datetime.now().replace(minute=0, second=0, microsecond=0) + timedelta(days=1)
    din.window.quick_add.entry.set_text("Lunch tomorrow 1pm")
    din.window.quick_add._add()
    din.settle()
    [occ] = din.backend.occurrences(start - timedelta(days=1), start + timedelta(days=2))
    din.folder.chmod(0o500)
    din.window._save_occurrence(occ, occ.event.clone(title="Long lunch"), "change")
    din.settle()
    assert din.titles() == ["Lunch"]
    din.folder.chmod(0o700)
    din.press("_Try Again")
    din.settle()
    assert din.titles() == ["Long lunch"]
    din.do("undo")
    din.settle()
    assert din.titles() == ["Lunch"]


def test_the_message_stays_until_it_is_closed(din, full_disk):
    shown = []
    din.window.toasts.add_toast, usual = shown.append, din.window.toasts.add_toast
    try:
        din.window.add_task("Buy milk")
        din.settle()
    finally:
        din.window.toasts.add_toast = usual
        din.window._staying.clear()  # it was never on screen
    assert [(t.get_timeout(), t.get_button_label()) for t in shown] == [(0, "_Try Again")]


@pytest.fixture(autouse=True)
def still(din):
    """Without animation: libadwaita 1.10 can crash when a message is covered by another
    one while it slides in, and goes away right after. Only a test is that quick."""
    settings = Gtk.Settings.get_default()
    settings.set_property("gtk-enable-animations", False)
    yield
    settings.reset_property("gtk-enable-animations")


@pytest.fixture
def failed(din):
    """Lunch, and a change to it that couldn't be saved. There's room again."""
    start = datetime.now().replace(hour=10, minute=0, second=0, microsecond=0) + timedelta(days=1)
    din.add("Lunch", start)
    [occ] = din.pick("Lunch")
    din.folder.chmod(0o500)
    din.window._save_occurrence(occ, occ.event.clone(title="Lunch A"), "change")
    din.settle()
    din.folder.chmod(0o700)
    din.says("Couldn’t save “Lunch”")
    return occ


def test_an_old_try_again_doesnt_undo_a_newer_change_unasked(din, failed):
    din.window._save_occurrence(failed, failed.event.clone(title="Lunch B"), "change")
    din.settle()
    din.press("_Try Again")
    assert din.titles() == ["Lunch B"]
    din.says("Not saved: it has changed since then")
    din.press("_Save Anyway")
    assert din.titles() == ["Lunch A"]
    din.do("undo")
    din.settle()
    assert din.titles() == ["Lunch B"]  # and that isn't lost


def test_what_happens_next_is_said_at_once(din, failed):
    din.pick("Lunch")
    din.do("copy")
    din.says("“Lunch” copied")
    din.pause(5.5)
    din.says("Couldn’t save “Lunch”")  # still to be tried again
    din.press("_Try Again")
    assert din.titles() == ["Lunch A"]


def test_it_can_fail_more_than_once(din, failed):
    for _n in range(2):
        din.folder.chmod(0o500)
        din.press("_Try Again")
        din.folder.chmod(0o700)
        assert din.titles() == ["Lunch"]
        din.pause(0.5)  # the message before it fades out
    din.press("_Try Again")
    assert din.titles() == ["Lunch A"] and not din.window._staying


def test_two_quick_clicks_try_again_once(din, failed):
    button = din.find(din.window.toasts, Gtk.Button, lambda b: b.get_label() == "_Try Again")
    button.emit("clicked")
    button.emit("clicked")
    din.settle()
    assert din.titles() == ["Lunch A"] and not din.window._staying
    assert [label for label, *_rest in din.window.history.undo] == ["Add", "Change “Lunch”"]


def test_a_changed_task_is_saved_as_it_was_changed(din):
    din.window.add_task("Buy milk")
    din.settle()
    [task] = [t for t in din.backend.tasks() if t.title == "Buy milk"]
    din.window.edit_task(task)
    form = din.window.get_visible_dialog()
    form.title_row.set_text("Buy oat milk")
    din.folder.chmod(0o500)
    form._save()
    din.settle()
    assert din.titles() == ["Buy milk"]
    din.folder.chmod(0o700)
    din.press("_Try Again")
    assert din.titles() == ["Buy oat milk"]


def test_a_failed_drag_goes_back(din):
    ten = datetime.now().replace(hour=10, minute=0, second=0, microsecond=0) + timedelta(days=1)
    hour = timedelta(hours=1)
    din.window.stack.set_visible_child_name("agenda")
    din.do("today")
    din.add("Lunch", ten)
    [occ] = din.pick("Lunch")
    din.folder.chmod(0o500)
    din.window.apply_changes([(occ, ten + hour, ten + 2 * hour)])
    assert [o.start for o in din.window.view()._occs] == [ten + hour]
    din.settle()
    assert [o.start for o in din.window.view()._occs] == [ten]


HOUR = timedelta(hours=1)


@pytest.fixture
def daily(din):
    """A daily event, and how to drag its second day an hour later."""
    ten = datetime.now().replace(hour=10, minute=0, second=0, microsecond=0) + timedelta(days=1)
    din.add("Standup", ten, freq=Freq.DAILY, until=(ten + timedelta(days=4)).date())
    occ = din.pick("Standup", nth=1)[0]

    def drag(scope: str) -> None:
        din.window._save_occurrence(
            occ, occ.event.clone(start=occ.start + HOUR, end=occ.end + HOUR), "move", done="“Standup” moved"
        )
        din.answer(scope)

    drag.hours = lambda: [start.hour for _title, start in sorted(din.shown(), key=lambda e: e[1])]
    return drag


AFTER = {Scope.THIS: [10, 11, 10, 10, 10], Scope.FUTURE: [10, 11, 11, 11, 11], Scope.ALL: [11] * 5}


@pytest.mark.parametrize("scope", list(AFTER))
def test_a_repeating_event_is_moved_once_however_often_its_tried(din, daily, scope):
    for _n in range(2):
        din.folder.chmod(0o500)
        din.press("_Try Again") if _n else daily(scope)
        din.folder.chmod(0o700)
        assert daily.hours() == [10] * 5
        din.pause(0.5)
    din.press("_Try Again")
    assert daily.hours() == AFTER[scope]
    din.do("undo")
    din.settle()
    assert daily.hours() == [10] * 5


@pytest.mark.parametrize("scope", list(AFTER))
def test_a_repeating_event_moved_meanwhile_isnt_moved_twice(din, daily, scope):
    din.folder.chmod(0o500)
    daily(scope)
    din.folder.chmod(0o700)
    daily(scope)
    assert daily.hours() == AFTER[scope]
    din.window.dismiss_undo()  # what the second one said
    din.press("_Try Again")
    din.says("Not saved: it has changed since then")
    if scope == Scope.THIS:  # it's still clear which one is meant
        din.press("_Save Anyway")
    din.pause(0.3)
    assert daily.hours() == AFTER[scope]
    assert not din.window._staying


def test_what_was_deleted_meanwhile_isnt_tried_forever(din, failed):
    din.pick("Lunch")
    din.do("delete")
    din.settle()
    din.window.dismiss_undo()
    din.press("_Try Again")
    din.says("Not saved: it has changed since then")
    assert din.titles() == [] and not din.window._staying
