# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Din's real window, with calendars in files: for what only shows when it all works
together. tests/run-window-tests.sh runs these on a hidden desktop."""

import os
from collections.abc import Callable
from datetime import date, datetime, time, timedelta
from pathlib import Path
from time import monotonic, sleep

import pytest

from din.model.models import Event

if not os.environ.get("DIN_WINDOW_TEST"):
    collect_ignore_glob = ["test_*.py"]


class Din:
    """The app, and what a test does with it."""

    def __init__(self):
        from din.application import Application

        self.app = Application()
        self.app.register(None)
        self.app.activate()
        self.window = self.app.window
        self.wait(lambda: self.backend.settled)
        self.window.begin([])
        self.wait(lambda: self.backend.writable_calendars() and self.backend.writable_task_lists())
        self.settle()

    @property
    def backend(self):
        return self.app.backend

    def wait(self, ready: Callable[[], object], seconds: float = 10) -> None:
        from gi.repository import GLib

        end = monotonic() + seconds
        while not ready():
            assert monotonic() < end, "waited too long"
            if not GLib.MainContext.default().iteration(False):
                sleep(0.002)

    def pause(self, seconds: float) -> None:
        end = monotonic() + seconds
        self.wait(lambda: monotonic() > end, seconds + 5)

    def settle(self) -> None:
        """Everything is written, and shown."""
        self.wait(lambda: not self.backend.writing)
        self.pause(0.15)

    def do(self, name: str, value=None) -> None:
        action = self.window.lookup_action(name) or self.app.lookup_action(name)
        action.activate(value)

    @staticmethod
    def text(value: str):
        """What an action about a calendar is given."""
        from gi.repository import GLib

        return GLib.Variant("s", value)

    def titles(self) -> list[str]:
        """Of every event and task in the calendars."""
        cals = [*self.backend.calendars.values(), *self.backend.task_lists.values()]
        return sorted(comp.get_summary() or "" for cal in cals for comp in cal.components())

    def find(self, widget, kind, matches: Callable[[object], bool] = lambda _w: True):
        """The first widget of a kind inside another one."""
        child = widget.get_first_child()
        while child is not None:
            if isinstance(child, kind) and matches(child):
                return child
            if (found := self.find(child, kind, matches)) is not None:
                return found
            child = child.get_next_sibling()
        return None

    def says(self, text: str, dialog=None) -> None:
        """Wait for this message at the bottom, or in a dialog that shows its own."""
        from gi.repository import Gtk

        toasts = (dialog or self.window).toasts

        def said() -> bool:
            toast = self.find(toasts, Gtk.Widget, lambda w: w.get_css_name() == "toast")
            return toast is not None and self.find(toast, Gtk.Label).get_label() == text

        self.wait(said, 4)

    def press(self, text: str) -> None:
        """The button on the message at the bottom."""
        from gi.repository import Gtk

        button = lambda: self.find(self.window.toasts, Gtk.Button, lambda b: b.get_label() == text)  # noqa: E731
        self.wait(button)
        button().emit("clicked")
        self.settle()

    def answer(self, response: str) -> None:
        """A question in a dialog."""
        self.wait(self.window.get_visible_dialog)
        dialog = self.window.get_visible_dialog()
        dialog.emit("response", response)
        dialog.force_close()
        self.settle()

    def add(self, title: str, start: datetime, minutes: int = 60, **more) -> None:
        event = Event(title, start, start + timedelta(minutes=minutes), **more)
        event.calendar = event.calendar or self.window.default_calendar()
        self.window.add_events([event], "Add")
        self.settle()

    def shown(self) -> list[tuple[str, datetime]]:
        """The events of the next weeks: their titles and when they begin."""
        start = datetime.combine(date.today(), time())
        occs = self.backend.occurrences(start - timedelta(days=7), start + timedelta(days=40))
        return [(o.event.title, o.start) for o in occs]

    def pick(self, *titles: str, nth: int = 0) -> list:
        """Select events by their titles (of a repeating one, the nth), and return them."""
        start = datetime.combine(date.today(), time())
        occs = self.backend.occurrences(start - timedelta(days=7), start + timedelta(days=40))
        picked = [[o for o in occs if o.event.title == title][nth] for title in titles]
        self.window.select_many(picked)
        return picked

    @property
    def folder(self) -> Path:
        from din.model.files import CALENDARS_DIR, data_dir

        return data_dir() / CALENDARS_DIR


@pytest.fixture(scope="session")
def the_app():
    din = Din()
    yield din
    din.folder.chmod(0o700)
    din.app.quit()


@pytest.fixture
def din(the_app):
    """The window without dialogs, events or anything to undo."""
    yield the_app
    the_app.folder.chmod(0o700)
    while dialog := the_app.window.get_visible_dialog():
        dialog.force_close()
        the_app.pause(0.05)
    the_app.window.toasts.dismiss_all()
    the_app.window.select_none()
    the_app.settle()
    for cal in [*the_app.backend.calendars.values(), *the_app.backend.task_lists.values()]:
        for uid in {comp.get_uid() for comp in cal.components()}:
            the_app.backend.restore((cal.uid, uid, []))
    the_app.settle()
    the_app.window.history.undo.clear()
    the_app.window.history.redo.clear()


@pytest.fixture
def full_disk(din):
    din.folder.chmod(0o500)
    yield lambda: din.folder.chmod(0o700)
    din.folder.chmod(0o700)


@pytest.fixture
def other(din):
    """A second calendar."""
    uid = din.backend.add_local_calendar("Work", "#e62d42")
    din.wait(lambda: din.backend.calendar(uid))
    din.settle()
    yield uid
    din.backend.remove_calendar(din.backend.calendar(uid))
    din.wait(lambda: din.backend.calendar(uid) is None)
