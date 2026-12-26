# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Undo, when something else has changed the event since."""

from datetime import datetime

import pytest

import din.application  # noqa: F401  (loads the UI files)

from gi.repository import Gtk  # isort: skip


def message(din) -> str:
    label = din.find(din.window.toasts, Gtk.Label, lambda w: "it has changed" in w.get_label())
    return label.get_label() if label else ""


def press(din, text: str) -> None:
    button = lambda: din.find(din.window.toasts, Gtk.Button, lambda b: b.get_label() == text)  # noqa: E731
    din.wait(button)
    button().emit("clicked")
    din.settle()


def change_elsewhere(din, old: str, new: str) -> None:
    """Another program writes to the calendar's file."""
    [file] = [f for f in din.folder.glob("*.ics") if old in f.read_text()]
    file.write_text(file.read_text().replace(old, new))
    din.wait(lambda: any(new in title for title in din.titles()))
    din.settle()


@pytest.fixture
def lunch(din):
    din.window.quick_add.entry.set_text("Lunch tomorrow 1pm")
    din.window.quick_add._add()
    din.settle()
    [occ] = din.backend.search("Lunch", datetime.now(), 5)
    din.window._save_occurrence(occ, occ.event.clone(title="Lunch with Sam"), "change")
    din.settle()
    assert din.titles() == ["Lunch with Sam"]


def test_undo_and_redo_as_usual(din, lunch):
    for action, titles in (
        ("undo", ["Lunch"]),
        ("undo", []),
        ("redo", ["Lunch"]),
        ("redo", ["Lunch with Sam"]),
    ):
        din.do(action)
        din.settle()
        assert din.titles() == titles and not message(din)


def test_a_newer_change_stays_unless_asked(din, lunch):
    change_elsewhere(din, "Lunch with Sam", "Lunch with Sam and Kim")
    din.do("undo")
    din.settle()
    assert din.titles() == ["Lunch with Sam and Kim"] and message(din).startswith("Not undone")
    press(din, "_Undo Anyway")
    assert din.titles() == ["Lunch"]
    din.do("redo")  # and it isn't lost
    din.settle()
    assert din.titles() == ["Lunch with Sam and Kim"]
