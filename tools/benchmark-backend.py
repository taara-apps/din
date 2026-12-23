#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later
"""How fast Din's calendar files and Quick Add are, without a window or a calendar
service (tools/benchmark.py times the app). Uses a temporary folder only.

    python3 tools/benchmark-backend.py [path to another src folder, to compare]
"""

import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

src = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[1] / "src"
sys.path.insert(0, str(src))

import gi

gi.require_version("ECal", "2.0")
from gi.repository import ECal

from din.model import ical, quickadd
from din.model.localstore import LocalStore

EVENTS = 2000
NOW = datetime(2026, 9, 24, 10, 17)
PHRASES = (
    "Lunch with Sam tomorrow 1pm at Café Luna",
    "Standup every weekday 9am for 15 min",
    "Trip oct 3-7",
    "a long sentence without any date in it that the rules have to look through from start to end",
)


def timed(name: str, job, times: int = 5) -> None:
    best = min(_once(job) for _ in range(times))
    print(f"{name:42} {best * 1000:9.2f} ms", flush=True)


def _once(job) -> float:
    start = time.perf_counter()
    job()
    return time.perf_counter() - start


def series(rule: str, start: str = "20160104T090000"):
    text = f"BEGIN:VCALENDAR\r\nBEGIN:VEVENT\r\nUID:s\r\nDTSTART:{start}\r\nRRULE:{rule}\r\n"
    return ical.parse_calendar(text + "END:VEVENT\r\nEND:VCALENDAR\r\n")[0][0]


def expand(comp) -> None:
    first, last = datetime(2026, 1, 1), datetime(2027, 1, 1)
    ical.expand(ical.fast_forward(comp, first, ical.builtin_zone), first, last, ical.builtin_zone)


text = "BEGIN:VCALENDAR\r\nVERSION:2.0\r\n"
for n in range(EVENTS):
    day = f"2026{n % 12 + 1:02}{n % 28 + 1:02}"
    text += f"BEGIN:VEVENT\r\nUID:e{n}\r\nSUMMARY:Event {n}\r\nDTSTART:{day}T090000\r\nDTEND:{day}T100000\r\n"
    text += "END:VEVENT\r\n"
text += "END:VCALENDAR\r\n"

with tempfile.TemporaryDirectory() as folder:
    store = LocalStore(Path(folder))
    events = ical.parse_calendar(text)[0]
    path = store.create("bench", "Bench", "#3584e4", events)
    timed(f"read {EVENTS:,} events from .ics text", lambda: ical.parse_calendar(text))
    timed(f"open a calendar file of {EVENTS:,}", lambda: store.open(path))
    timed(
        f"  and turn them into events ({EVENTS:,})",
        lambda: [ical.event_from_component(c, ical.builtin_zone) for c in events],
    )
    client = store.open(path)
    timed(
        "change one event (written to disk)",
        lambda: client.modify_object_sync(events[7], ECal.ObjModType.ALL, 0),
    )

timed("a year of a weekly event", lambda: expand(series("FREQ=WEEKLY")))
timed("a year of an hourly event", lambda: expand(series("FREQ=HOURLY")))
for phrase in PHRASES:
    timed(f"Quick Add: {phrase[:28]}…", lambda p=phrase: quickadd.parse(p, NOW), 50)
