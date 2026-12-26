# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Reminders while Din is closed: the list it leaves, and the helper that waits."""

import json
import os
import subprocess
import sys
import time
from datetime import datetime
from unittest.mock import Mock

import pytest
from gi.repository import GLib

from din import notify, waiting


@pytest.fixture(autouse=True)
def state(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))


def item(**values):
    return {"title": "Dentist", "body": "In 10 minutes", "day": "2026-12-24", "id": "r", "join": ""} | values


def test_the_list_is_kept_in_order_and_private():
    notify.save_list([item(at=20.0), item(at=10.0)])
    made, items = notify.read_list()
    assert [i["at"] for i in items] == [10, 20] and time.time() - made < 5
    assert notify.list_path().stat().st_mode & 0o777 == 0o600


@pytest.mark.parametrize(
    ("values", "buttons"),
    [
        ({}, ["app.snooze", "app.show-date"]),
        ({"join": "https://meet.example.org/a"}, ["app.snooze", "app.join"]),
        ({"task": "l\x1f2", "id": "task-l\x1f2"}, ["app.finish-task", "app.snooze"]),
        ({"id": "summary-2026-12-24"}, []),
    ],
)
def test_the_buttons_on_a_notification(monkeypatch, values, buttons):
    """Snooze, then Open, or Join for a meeting; a task's Mark as Done comes first."""
    note, app = Mock(), Mock()
    monkeypatch.setattr(notify.Gio.Notification, "new", lambda title: note)
    notify.send(app, item(**values), 10)
    calls = [call.args for call in note.add_button_with_target.call_args_list]
    assert [action for _label, action, _target in calls] == buttons
    targets = {action: target.get_string() for _label, action, target in calls}
    assert targets.get("app.join", "") == values.get("join", "")
    assert targets.get("app.finish-task", "") == values.get("task", "")
    assert note.set_default_action_and_target.call_args.args[0] == "app.show-date"
    app.send_notification.assert_called_once_with(values.get("id", "r"), note)


@pytest.mark.parametrize("text", ["", "[]", "{}", '{"made": 1, "items": [3]}', "[" * 9999, '{"made":"x"}'])
def test_a_damaged_list_is_ignored(text):
    notify.list_path().parent.mkdir(parents=True)
    notify.list_path().write_text(text)
    assert notify.read_list() == (0.0, [])


class App:
    def withdraw_notification(self, _id):
        pass


@pytest.mark.parametrize("payload", ["", "3", "[]", "null", "[" * 9999])
def test_a_bad_snooze_is_ignored(payload):
    config = {"snooze-minutes": 10, "snoozed": []}
    waiting.snooze(App(), config, payload)
    assert config["snoozed"] == []


def test_snooze_comes_back_later():
    config = {"snooze-minutes": 10, "snoozed": []}
    waiting.snooze(App(), config, json.dumps(item()))
    [again] = config["snoozed"]
    assert again["title"] == "Dentist"
    assert 590 < (datetime.fromisoformat(again["at"]) - datetime.now()).total_seconds() <= 600


def test_the_alarm_rings_on_time_and_not_before():
    rang = []
    alarm = waiting.Alarm(lambda: rang.append(time.time()))
    at = time.time() + 0.3
    alarm.set(at)
    GLib.timeout_add(20, lambda: True)
    while not rang and time.time() < at + 2:
        GLib.MainContext.default().iteration(True)
    assert rang and 0 <= rang[0] - at < 0.2


def test_the_helper_stays_small():
    """It mustn't load GTK or the calendar code: that's what makes the app big."""
    code = (
        "import sys, din.waiting; print([m for m in sys.modules if 'Gtk' in m or 'eds' in m or 'ical' in m])"
    )
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True).stdout
    assert out.strip() == "[]"


def test_an_appimage_starts_its_helper_from_the_file(monkeypatch):
    """Not from the folder its files are in while it runs, which goes when it ends."""
    started = Mock()
    monkeypatch.setattr(waiting, "APPIMAGE", "/home/me/din.AppImage")
    monkeypatch.setattr(waiting.subprocess, "Popen", started)
    monkeypatch.setattr(waiting.os, "execv", Mock(side_effect=AssertionError))
    waiting.become("reminders")
    assert started.call_args.args[0] == ["/home/me/din.AppImage", "--reminders"]


def test_a_reminder_comes_from_din_not_from_python(tmp_path):
    """KDE writes the sender's name above a notification."""
    code = (
        "from gi.repository import GLib; from din import waiting; w = waiting.Waiting(); "
        "w.register(None); print(GLib.get_application_name())"
    )
    env = os.environ | {"XDG_CONFIG_HOME": str(tmp_path), "XDG_DATA_HOME": str(tmp_path)}
    env["GSETTINGS_BACKEND"] = "memory"
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env)
    assert out.stdout.strip() == "Din", out.stderr
