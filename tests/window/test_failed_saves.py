# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""When a change can't be saved (a full disk, say), what was typed isn't lost."""

from datetime import datetime, timedelta

import pytest

import din.application  # noqa: F401  (loads the UI files)

from gi.repository import Adw, Gtk  # isort: skip


def try_again(din) -> None:
    """The button on the message at the bottom."""
    button = lambda: din.find(din.window.toasts, Gtk.Button, lambda b: b.get_label() == "_Try Again")  # noqa: E731
    din.wait(button)
    button().emit("clicked")
    din.pause(0.1)


@pytest.fixture
def full_disk(din):
    din.folder.chmod(0o500)
    yield lambda: din.folder.chmod(0o700)
    din.folder.chmod(0o700)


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
    try_again(din)
    form = din.window.get_visible_dialog()
    assert form.title_row.get_text() == "Dentist" and form.location_row.get_text() == "Main St"
    full_disk()  # there's room again
    form._save()
    din.settle()
    assert din.titles() == ["Dentist"]


def test_a_task_opens_its_form(din, full_disk):
    din.window.add_task("Buy milk tomorrow")
    din.settle()
    try_again(din)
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
    try_again(din)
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
    assert [(t.get_timeout(), t.get_button_label()) for t in shown] == [(0, "_Try Again")]
