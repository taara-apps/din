# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Calendar files come from anyone (invitations, subscriptions): a bad or malicious
one must not freeze Din, take other events with it, or damage a file."""

import http.server
import json
import os
import random
import stat
import threading
import time
from datetime import datetime

import gi
import pytest

gi.require_version("ECal", "2.0")
from gi.repository import ECal, GLib

from din import online, places
from din.model import ical
from din.model.history import History
from din.model.localstore import LocalStore, atomic_write

YEAR = (datetime(2026, 1, 1), datetime(2027, 1, 1))


def calendar(*lines: str, uid: str = "u") -> str:
    body = "\r\n".join(lines)
    event = f"BEGIN:VEVENT\r\nUID:{uid}\r\n{body}\r\nEND:VEVENT\r\n"
    return f"BEGIN:VCALENDAR\r\nVERSION:2.0\r\n{event}END:VCALENDAR\r\n"


def instances(*lines: str) -> list:
    comp = ical.parse_calendar(calendar(*lines))[0][0]
    series = ical.fast_forward(comp, YEAR[0], ical.builtin_zone)
    return ical.expand(series, *YEAR, ical.builtin_zone)


@pytest.mark.parametrize(
    "rule",
    [
        "RRULE:FREQ=SECONDLY",
        "RRULE:FREQ=SECONDLY;BYMONTH=2;BYMONTHDAY=30",
        "RRULE:FREQ=MINUTELY",
        "RRULE:FREQ=DAILY;COUNT=999999999;BYHOUR={h};BYMINUTE={m};BYSECOND={m}",
        "RRULE:FREQ=DAILY\r\nEXRULE:FREQ=SECONDLY",
        "RRULE:FREQ=YEARLY;BYMONTH=2;BYMONTHDAY=30",
    ],
)
@pytest.mark.parametrize("start", ["19700101T000000", "20260101T000000"])
def test_rules_that_never_end_dont_freeze(rule, start):
    rule = rule.format(h=",".join(map(str, range(24))), m=",".join(map(str, range(60))))
    before = time.monotonic()
    found = instances(f"DTSTART:{start}", rule)
    assert time.monotonic() - before < 5
    assert len(found) <= ical.MAX_INSTANCES


def test_busy_but_real_rules_still_work():
    # (one less where daylight saving skips an hour)
    assert len(instances("DTSTART:19700101T000000", "RRULE:FREQ=HOURLY")) in (8759, 8760)
    assert len(instances("DTSTART:20260924T000000", "RRULE:FREQ=SECONDLY;COUNT=10")) == 10
    assert len(instances("DTSTART:20200101T000000", "RRULE:FREQ=MINUTELY;INTERVAL=30;BYHOUR=9,10")) == 4 * 365
    day = instances("DTSTART:20260924T000000", "RRULE:FREQ=MINUTELY;UNTIL=20260925T000000")
    assert len(day) == 1441


@pytest.mark.parametrize("text", ["", "x", "BEGIN:VCALENDAR", "BEGIN:A\r\n" * 5000, "\0" * 50])
def test_not_a_calendar(text):
    with pytest.raises(ValueError):
        ical.parse_calendar(text)


def test_a_line_that_would_take_minutes_is_refused():
    with pytest.raises(ValueError):
        ical.parse_calendar(calendar("DTSTART:20260101", "SUMMARY:" + "x" * (ical.MAX_LINE + 1)))


def test_events_sharing_a_uid_are_told_apart():
    one = calendar("DTSTART:20260101", "SUMMARY:A").split("BEGIN:VEVENT")[1].split("END:VEVENT")[0]
    text = "BEGIN:VCALENDAR\r\n"
    for event in (one, one.replace(":A", ":B"), one.replace("UID:u\r\n", "")):
        text += f"BEGIN:VEVENT{event}END:VEVENT\r\n"
    text += f"BEGIN:VEVENT{one}RECURRENCE-ID;VALUE=DATE:20260101\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n"
    uids = [c.get_uid() for c in ical.parse_calendar(text)[0]]
    assert uids[0] == uids[3] == "u" and len(set(uids)) == 3 and all(uids)
    assert uids == [c.get_uid() for c in ical.parse_calendar(text)[0]]  # the same each time


@pytest.mark.parametrize("name", ["", "../../evil", "/etc/x", ".hidden", "a/b", "a\0b"])
def test_calendar_files_stay_in_their_folder(tmp_path, name):
    with pytest.raises(ValueError):
        LocalStore(tmp_path).path_for(name)


def test_splitting_an_endless_series_is_refused(tmp_path):
    store = LocalStore(tmp_path)
    [comp] = ical.parse_calendar(calendar("DTSTART:19700101T000000", "RRULE:FREQ=SECONDLY"))[0]
    path = store.create("a", "A", "#000000", [comp])
    client, before = store.open(path), path.read_bytes()
    with pytest.raises(GLib.Error):
        client.remove_object_sync("u", "20260101T000000", ECal.ObjModType.THIS_AND_FUTURE, 0, None)
    assert path.read_bytes() == before


def test_files_are_private_and_keep_their_permissions(tmp_path):
    path = tmp_path / "a.ics"
    atomic_write(path, "1")
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    path.chmod(0o644)
    atomic_write(path, "2")
    assert stat.S_IMODE(path.stat().st_mode) == 0o644


def test_writing_follows_the_calendars_link_but_no_planted_one(tmp_path):
    real, link, other = tmp_path / "sync" / "a.ics", tmp_path / "a.ics", tmp_path / "other"
    real.parent.mkdir()
    real.write_text("1")
    other.write_text("untouched")
    link.symlink_to(real)
    (real.parent / ".a.ics.tmp").symlink_to(other)
    atomic_write(link, "2")
    assert link.is_symlink() and real.read_text() == "2" and other.read_text() == "untouched"


def test_a_failed_write_leaves_the_file_as_it_was(tmp_path, monkeypatch):
    path = tmp_path / "a.ics"
    atomic_write(path, "old")

    def full(*_args):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(os, "fsync", full)
    with pytest.raises(OSError):
        atomic_write(path, "new", tmp_path / "backup.ics")
    assert path.read_text() == "old"


@pytest.mark.parametrize(
    "text", ["", "[]", "null", "[" * 100000, '{"undo": 5, "redo": []}', '{"undo": [[1]], "redo": []}']
)
def test_damaged_history_is_ignored(tmp_path, text):
    (tmp_path / "h.json").write_text(text)
    assert History(tmp_path / "h.json").undo == []


@pytest.mark.parametrize("text", ["", "[]", "null", "5", '{"calendars": 3}', "[" * 100000, "\udcff"])
def test_damaged_settings_dont_stop_the_calendars(tmp_path, text):
    store = LocalStore(tmp_path)
    path = store.create("a", "A", "#000000")
    store.state_path.write_bytes(text.encode("utf-8", "surrogateescape"))
    store = LocalStore(tmp_path)
    store.load_state()
    assert all(isinstance(store.state[key], list) for key in ("hidden", "migrated", "turned-off"))
    assert store.paths() == [path] and store.open(path).error is None


@pytest.mark.parametrize("data", [[], 5, None, {"details": 3}, {"details": {"a": 1}}, {"search": [[]]}])
def test_damaged_place_cache_is_ignored(tmp_path, monkeypatch, data):
    path = tmp_path / "places.json"
    path.write_text(json.dumps(data))
    monkeypatch.setattr(places, "_cache_path", lambda: path)
    places.load_cache()


def test_random_damage_never_crashes_or_hangs():
    """A real-looking calendar with bytes changed, lines dropped and doubled."""
    good = calendar(
        "DTSTART;TZID=America/Toronto:20260105T090000",
        "DTEND;TZID=America/Toronto:20260105T100000",
        "SUMMARY:Standup",
        "RRULE:FREQ=WEEKLY;INTERVAL=2;BYDAY=MO,WE;COUNT=20",
        "EXDATE;TZID=America/Toronto:20260119T090000",
        "GEO:43.6;-79.4",
        "COLOR:red",
        "ATTENDEE;CN=Sam;PARTSTAT=ACCEPTED:mailto:sam@example.org",
        "BEGIN:VALARM\r\nACTION:DISPLAY\r\nTRIGGER:-PT10M\r\nEND:VALARM",
    )
    pick = random.Random(int(os.environ.get("DIN_FUZZ_SEED", "1")))
    slowest = 0.0
    for _ in range(int(os.environ.get("DIN_FUZZ", "400"))):
        lines = good.split("\r\n")
        for _ in range(pick.randint(1, 4)):
            i = pick.randrange(len(lines))
            match pick.randrange(5):
                case 0:
                    lines[i] = ""
                case 1:
                    lines.insert(i, pick.choice(lines))
                case 2:
                    lines[i] = lines[i][: pick.randint(0, len(lines[i]))]
                case 3:
                    old = pick.choice(["WEEKLY", "2026", "MO", "COUNT=20", "T09", "10M", "INTERVAL=2"])
                    new = pick.choice(["SECONDLY", "0000", "9999", "-1", "99999999999", "", "UNTIL=1", "é\0"])
                    lines[i] = lines[i].replace(old, new)
                case 4:
                    at, bad = (
                        pick.randint(0, len(lines[i])),
                        chr(pick.choice([0, 9, 34, 58, 59, 92, 200, 8238])),
                    )
                    lines[i] = lines[i][:at] + bad + lines[i][at:]
        text, before = "\r\n".join(lines), time.monotonic()
        try:
            events = ical.parse_calendar(text)[0]
        except ValueError:
            continue
        for comp in events:
            try:
                ev = ical.event_from_component(comp, ical.builtin_zone)
                assert ev.end >= ev.start, text
                series = ical.fast_forward(comp, YEAR[0], ical.builtin_zone)
                ical.expand(series, *YEAR, ical.builtin_zone)
            except (ValueError, OverflowError, OSError):
                pass  # the backend skips such an event (see eds._report_bad)
        slowest = max(slowest, time.monotonic() - before)
    assert slowest < 5


class _Server(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        body = {
            "/ok": b'{"a": 1}',
            "/empty": b"",
            "/junk": b"<html>",
            "/deep": b"[" * 200000,
            "/huge": b" " * (online.MAX_ANSWER + 100000) + b"1",
        }.get(self.path.partition("?")[0])
        self.send_response(200 if body is not None else 500)
        self.end_headers()
        try:
            self.wfile.write(body or b"")
        except OSError:
            pass

    def log_message(self, *_args):
        pass


@pytest.mark.parametrize(
    "path, want",
    [("ok", {"a": 1}), ("empty", None), ("junk", None), ("deep", None), ("huge", None), ("error", None)],
)
def test_web_answers(path, want):
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Server)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    answers, loop = [], GLib.MainLoop()

    def done(answer):
        answers.append(answer)
        GLib.timeout_add(50, loop.quit)  # a second call would be caught

    online.get_json(f"http://127.0.0.1:{server.server_port}/{path}", {}, done)
    guard = GLib.timeout_add_seconds(10, loop.quit)
    loop.run()
    GLib.source_remove(guard)
    server.shutdown()
    server.server_close()
    assert answers == [want]
