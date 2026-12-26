# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""The Recently Deleted dialog: what its buttons do, and what they say."""

from datetime import date, datetime, time, timedelta

import pytest

import din.application  # noqa: F401  (loads the UI files)

from gi.repository import Gtk  # isort: skip

TEN = datetime.combine(date.today() + timedelta(days=1), time(10))


@pytest.fixture
def deleted(din):
    """Lunch was deleted, and the dialog is open."""

    def delete(calendar: str = ""):
        din.add("Lunch", TEN, calendar=calendar)
        din.pick("Lunch")
        din.do("delete")
        din.settle()
        din.do("recently-deleted")
        return din.window.get_visible_dialog()

    din.window.trash.drop({e.id for e in din.window.trash.shown()})
    return delete


def restore(din, dialog) -> None:
    din.find(dialog, Gtk.Button, lambda b: b.get_label() == "Restore").emit("clicked")
    din.settle()


def kept(din) -> int:
    return len(din.window.trash.shown())


def delete_all(din, dialog, response: str) -> None:
    din.find(dialog, Gtk.Button, lambda b: b.get_label() == "Delete All for Good…").emit("clicked")
    din.wait(lambda: din.window.get_visible_dialog() is not dialog)
    din.answer(response)


def test_restore_says_so_in_the_dialog_and_can_be_undone(din, deleted):
    dialog = deleted()
    restore(din, dialog)
    din.says("“Lunch” restored", dialog)
    assert din.shown() == [("Lunch", TEN)] and kept(din) == 0
    assert dialog._stack.get_visible_child_name() == "empty"
    din.do("undo")
    din.settle()
    assert din.shown() == [] and kept(din) == 1
    assert dialog._stack.get_visible_child_name() == "full"
    dialog.force_close()
    din.pause(0.05)
    din.window.toast("Closed")
    din.says("Closed")  # in the window again


def test_an_event_of_a_removed_calendar_goes_to_the_default_one(din, deleted):
    uid = din.backend.add_local_calendar("Old", "#e62d42")
    din.wait(lambda: din.backend.calendar(uid))
    din.settle()
    dialog = deleted(uid)
    din.backend.remove_calendar(din.backend.calendar(uid))
    din.wait(lambda: din.backend.calendar(uid) is None)
    restore(din, dialog)
    default = din.backend.calendar(din.window.default_calendar())
    din.says(f"“Lunch” restored to “{default.name}”", dialog)
    [occ] = din.pick("Lunch")
    assert occ.event.calendar == default.uid


def test_what_is_back_already_is_not_restored_twice(din, deleted):
    dialog = deleted()
    [entry] = din.window.trash.shown()
    operation, _snapshots = din.backend.plan_undelete(entry, entry.calendar)
    din.backend.run(operation, lambda *_args: None)  # an import, say
    din.settle()
    restore(din, dialog)
    name = din.backend.calendar(entry.calendar).name
    din.says(f"“Lunch” is in “{name}” already", dialog)
    assert din.shown() == [("Lunch", TEN)] and kept(din) == 0


def test_a_restore_that_cant_be_saved_keeps_the_event(din, deleted):
    dialog = deleted()
    din.folder.chmod(0o500)
    restore(din, dialog)
    din.says("Couldn’t restore “Lunch”", dialog)
    assert din.shown() == [] and kept(din) == 1


def test_deleted_for_good_is_gone_for_undo_too(din, deleted):
    dialog = deleted()
    delete_all(din, dialog, "cancel")
    assert kept(din) == 1
    delete_all(din, dialog, "delete")
    assert kept(din) == 0 and dialog._stack.get_visible_child_name() == "empty"
    din.do("undo")
    din.settle()
    assert din.shown() == []
