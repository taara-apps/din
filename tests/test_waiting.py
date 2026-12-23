# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Reminders while Din is closed: the list it leaves, and the helper that waits."""

import json
import subprocess
import sys
import time
from datetime import datetime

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
