# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""The notifications Din shows, and the list of the ones still to come.

Used by the app (reminders.py) and by the small helper that waits while the app is
closed (waiting.py). No GTK here: that's most of what makes the app big.

An item is a plain dictionary: title, body, day (ISO date to show when it's clicked),
id, join (a video meeting's link, or ""), task (its list and uid, or ""), and in the
list also at (Unix time).
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

from gi.repository import Gio, GLib

from .i18n import _, ngettext
from .model.files import atomic_write

LIMIT = 500  # items kept in the list: far more than a day's worth
MAX_FILE = 4 * 1024 * 1024
TEXTS = ("title", "body", "day", "id", "join", "task")


def list_path() -> Path:
    base = os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state"
    return Path(base) / "din" / "reminders.json"


def save_list(items: list[dict]) -> None:
    items = sorted(items, key=lambda item: item["at"])[:LIMIT]
    atomic_write(list_path(), json.dumps({"made": time.time(), "items": items}))


def read_list() -> tuple[float, list[dict]]:
    """When the list was made, and its items. Empty if there's none, or it's damaged."""
    try:
        path = list_path()
        if path.stat().st_size > MAX_FILE:
            return 0.0, []
        data = json.loads(path.read_text(encoding="utf-8"))
        made = float(data["made"])
        items = [
            {**{key: str(item.get(key, "")) for key in TEXTS}, "at": float(item["at"])}
            for item in data["items"]
        ]
        return made, items
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError):
        return 0.0, []


def send(app: Gio.Application, item: dict, snooze_minutes: int) -> None:
    """Two buttons, as the Reminder card has it: Snooze 10 Minutes, then Open, or Join
    for an event with a video meeting link."""
    note = Gio.Notification.new(item["title"])
    note.set_body(item["body"])
    day = GLib.Variant.new_string(item["day"])
    note.set_default_action_and_target("app.show-date", day)
    if item["id"].startswith("summary-"):  # nothing to do about it
        app.send_notification(item["id"], note)
        return
    if item.get("task"):
        task = GLib.Variant.new_string(item["task"])
        note.add_button_with_target(_("Mark as Done"), "app.finish-task", task)
    note.add_button_with_target(
        ngettext("Snooze {n} Minute", "Snooze {n} Minutes", snooze_minutes).format(n=snooze_minutes),
        "app.snooze",
        GLib.Variant.new_string(json.dumps({key: item.get(key, "") for key in TEXTS})),
    )
    if item.get("join"):
        note.add_button_with_target(_("Join"), "app.join", GLib.Variant.new_string(item["join"]))
    elif not item.get("task"):
        note.add_button_with_target(_("Open"), "app.show-date", day)
    app.send_notification(item["id"], note)
