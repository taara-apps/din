# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Din's real window, with calendars in files: for what only shows when it all works
together. tests/run-window-tests.sh runs these on a hidden desktop."""

import os
import time
from collections.abc import Callable
from pathlib import Path

import pytest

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

        end = time.monotonic() + seconds
        while not ready():
            assert time.monotonic() < end, "waited too long"
            if not GLib.MainContext.default().iteration(False):
                time.sleep(0.002)

    def pause(self, seconds: float) -> None:
        end = time.monotonic() + seconds
        self.wait(lambda: time.monotonic() > end, seconds + 5)

    def settle(self) -> None:
        """Everything is written, and shown."""
        self.wait(lambda: not self.backend.writing)
        self.pause(0.15)

    def do(self, name: str, value=None) -> None:
        action = self.window.lookup_action(name) or self.app.lookup_action(name)
        action.activate(value)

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
    the_app.settle()
    for cal in [*the_app.backend.calendars.values(), *the_app.backend.task_lists.values()]:
        for uid in {comp.get_uid() for comp in cal.components()}:
            the_app.backend.restore((cal.uid, uid, []))
    the_app.settle()
