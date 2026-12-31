# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Calendar files come from anyone (invitations, subscriptions): a bad or malicious
one must not freeze Din, take other events with it, or damage a file."""

import http.server
import json
import os
import random
import re
import stat
import threading
import time
from datetime import datetime
from types import SimpleNamespace
from xml.etree import ElementTree

import gi
import pytest

gi.require_version("ECal", "2.0")
gi.require_version("Gdk", "4.0")
from gi.repository import ECal, GLib, Pango
from gi.repository import ICalGLib as I

from din import online, places, weather
from din.model import eds, ical
from din.model.history import History
from din.model.localstore import LocalStore, atomic_write, read_calendar
from din.search_provider import SearchProvider
from din.widgets import style
from din.widgets.eventpopover import linkify

YEAR = (datetime(2026, 1, 1), datetime(2027, 1, 1))


def calendar(*lines: str, uid: str = "u") -> str:
    body = "\r\n".join(lines)
    event = f"BEGIN:VEVENT\r\nUID:{uid}\r\n{body}\r\nEND:VEVENT\r\n"
    return f"BEGIN:VCALENDAR\r\nVERSION:2.0\r\n{event}END:VCALENDAR\r\n"


def instances(*lines: str) -> list:
    comp = ical.parse_calendar(calendar(*lines))[0][0]
    return ical.instances(comp, *YEAR, ical.builtin_zone)


@pytest.mark.parametrize(
    "rule",
    [
        "RRULE:FREQ=SECONDLY",
        "RRULE:FREQ=SECONDLY;BYMONTH=2;BYMONTHDAY=30",
        "RRULE:FREQ=MINUTELY",
        "RRULE:FREQ=DAILY;COUNT=999999999;BYHOUR={h};BYMINUTE={m};BYSECOND={m}",
        "RRULE:FREQ=DAILY\r\nEXRULE:FREQ=SECONDLY",
        "RRULE:FREQ=YEARLY;BYMONTH=2;BYMONTHDAY=30",
        "RRULE:FREQ=MONTHLY;BYDAY=MO,TU,WE,TH,FR,SA,SU;BYHOUR={h};BYMINUTE={m}",
        "RRULE:FREQ=YEARLY;BYDAY=MO,TU,WE,TH,FR,SA,SU;BYHOUR={h};BYMINUTE={m}",
        "RRULE:FREQ=YEARLY;BYMONTH=1,2,3,4,5,6,7,8,9,10,11,12;BYHOUR={h};BYMINUTE={m};BYSECOND={m}",
        "RRULE:FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR;BYHOUR={h};BYMINUTE={m}",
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


def test_a_refused_rule_shows_no_made_up_events():
    """Only the real first one: here in 1970, not one just before the year asked for."""
    assert instances("DTSTART:19700101T000000", "DURATION:P3D", "RRULE:FREQ=SECONDLY") == []
    assert instances("DTSTART:20200101T000000", "DURATION:P3D", "RRULE:FREQ=MINUTELY") == []


def test_weekday_rules_with_many_times_still_work():
    rule = "RRULE:FREQ=WEEKLY;BYDAY=MO;BYHOUR=9,10,11,12,13,14,15,16;BYMINUTE=0,10,20,30,40,50"
    assert len(instances("DTSTART:20260105T090000", rule)) == 52 * 48


@pytest.mark.parametrize("text", ["", "x", "BEGIN:VCALENDAR", "BEGIN:A\r\n" * 5000, "\0" * 50])
def test_not_a_calendar(text):
    with pytest.raises(ValueError):
        ical.parse_calendar(text)


def test_a_line_that_would_take_minutes_is_refused():
    with pytest.raises(ValueError):
        ical.parse_calendar(calendar("DTSTART:20260101", "SUMMARY:" + "x" * (ical.MAX_LINE + 1)))


def test_many_long_lines_are_refused():
    before = time.monotonic()
    with pytest.raises(ValueError):
        ical.parse_calendar(calendar("DTSTART:20260101", *["COMMENT:" + "x" * (ical.MAX_LINE // 2)] * 5))
    assert time.monotonic() - before < 1


def test_a_big_attachment_is_no_long_line():
    lines = "\r\n ".join(["QUJD" * 18] * 100_000)
    text = calendar("DTSTART:20260101", f"ATTACH;ENCODING=BASE64;VALUE=BINARY:{lines}")
    assert len(ical.parse_calendar(text)[0]) == 1


@pytest.mark.parametrize(
    ("begin", "end"),
    [
        ("BEGIN:X-A", "END:X-A"),
        ("begin:x-a", "end:x-a"),
        ("BEGIN:VEVENT", "END:VEVENT"),
        ("BE\r\n GIN:X-A", "END:X-A"),
        ("BEGIN\r\n\t:X-A", "END:X-A"),
        ("BEGIN;X=1:X-A", "END:X-A"),
        ("BEGIN:X-A\r\nEND;X=1:X-A\r\nEND:\r\nEND", "END:X-A"),
        ("BEGIN:X-A\r\nnot a line", "END:X-A"),
    ],
)
def test_parts_inside_parts_dont_end_din(tmp_path, begin, end):
    """Enough of them take more memory for calls than a program has: it would be gone, each time
    it starts."""
    for deep in (ical.MAX_DEPTH + 5, 200_000):
        text = calendar("DTSTART:20260101", *[begin] * deep, *[end] * deep)
        with pytest.raises(ValueError):
            ical.parse_calendar(text)
        (tmp_path / "x.ics").write_text(text)
        with pytest.raises(ValueError):
            read_calendar(tmp_path / "x.ics")
        client = LocalStore(tmp_path).open(tmp_path / "x.ics")
        assert client.is_readonly()  # shown as unreadable, and never written over
    assert (tmp_path / "x.ics").read_text(newline="") == text


def _depth(comp) -> int:
    return 1 + max((_depth(child) for child in ical.children(comp)), default=0)


def test_no_text_is_deeper_than_counted(monkeypatch):
    """Whatever way it's written: libical never finds more parts inside each other than were counted."""
    pick, passed = random.Random(7), 0
    bits = ["BEGIN:X-A", "BEGIN:VEVENT", "begin;a=b:X-A", "END:X-A", "END:VEVENT", "END:", "END", "END;x:X-A"]
    bits += ["END:X-B", "BEGIN", ":X-A", " ", "\t", " END:X-A", "\r", "X:1", "BEGIN :X-A", "END :X-A"]
    bits += ["END: X-A", "\x0b", "\u2028END:X-A", "\xa0BEGIN:X-A", "END:VCALENDAR", "BEGIN:VCALENDAR"]
    for _n in range(3000):
        lines = [pick.choice(bits[:3]) if pick.random() < 0.3 else pick.choice(bits) for _m in range(60)]
        lines += ["END:VCALENDAR"] * 60
        text = "BEGIN:VCALENDAR" + "".join(pick.choice(["\n", "\r\n"]) + line for line in lines)
        try:
            comp = I.Component.new_from_string(text)
        except TypeError:
            continue
        deep = _depth(comp)
        if deep > 3:
            passed += 1
            monkeypatch.setattr(ical, "MAX_DEPTH", deep - 2)  # (libical puts several calendars into one part)
            with pytest.raises(ValueError):
                ical.check_text(text)
    assert passed > 500


def test_many_events_that_repeat_all_the_time_dont_freeze(tmp_path):
    def shown(how_many: int, rule: str) -> tuple[int, float]:
        text = calendar("DTSTART:20260101T000000", rule, uid="0")
        event = text[text.index("BEGIN:VEVENT") : text.index("END:VCALENDAR")]
        whole = text.replace(event, "".join(event.replace("UID:0", f"UID:{n}") for n in range(how_many)))
        cal = eds.Calendar(SimpleNamespace())
        cal.resolve_zone = ical.builtin_zone
        backend = eds.Backend.__new__(eds.Backend)
        before, there = time.monotonic(), 0
        for comp in ical.parse_calendar(whole)[0]:
            there += len(backend._instances(cal, comp.get_uid(), comp, *YEAR))
        took = time.monotonic() - before
        for uid in list(cal.expansions):
            cal.event_changed(uid)
        assert abs(sum(cal.work.values())) < 1  # what's forgotten counts no more
        return there, took

    assert shown(200, "RRULE:FREQ=HOURLY")[1] < 8
    # and nobody's own calendar is like that:
    assert shown(200, "RRULE:FREQ=DAILY")[0] == 200 * 365
    assert shown(1000, "RRULE:FREQ=WEEKLY")[0] in range(52_000, 53_001)
    assert shown(5, "RRULE:FREQ=HOURLY")[0] in range(5 * 8759, 5 * 8760 + 1)


def test_events_sharing_a_uid_are_told_apart():
    one = calendar("DTSTART:20260101", "SUMMARY:A").split("BEGIN:VEVENT")[1].split("END:VEVENT")[0]
    text = "BEGIN:VCALENDAR\r\n"
    for event in (one, one.replace(":A", ":B"), one.replace("UID:u\r\n", "")):
        text += f"BEGIN:VEVENT{event}END:VEVENT\r\n"
    text += f"BEGIN:VEVENT{one}RECURRENCE-ID;VALUE=DATE:20260101\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n"
    uids = [c.get_uid() for c in ical.parse_calendar(text)[0]]
    assert uids[0] == uids[3] == "u" and len(set(uids)) == 3 and all(uids)
    assert uids == [c.get_uid() for c in ical.parse_calendar(text)[0]]  # the same each time


def test_an_edited_occurrence_before_its_series_stays_part_of_it(tmp_path):
    """Files may have them in any order, and saving must not split them."""
    event = "BEGIN:VEVENT\r\nUID:u\r\nDTSTART:20260105T090000\r\n{}\r\nEND:VEVENT\r\n"
    text = "BEGIN:VCALENDAR\r\nVERSION:2.0\r\n" + event.format("RECURRENCE-ID:20260112T090000")
    text += event.format("RRULE:FREQ=WEEKLY") + "END:VCALENDAR\r\n"
    assert [c.get_uid() for c in ical.parse_calendar(text)[0]] == ["u", "u"]
    store = LocalStore(tmp_path)
    path = store.create("a", "A", "#000000")
    path.write_text(text)
    other = ical.parse_calendar(calendar("DTSTART:20260101", uid="other"))[0][0]
    store.open(path).create_object_sync(other, 0, None)
    assert sorted(c.get_uid() for c in store.open(path).file.items()) == ["other", "u", "u"]


@pytest.mark.parametrize(
    "color", ["red", "000;} * { opacity: 0; } x {", "#zzzzzz", "", "x" * 9999, "rgb(1,2,3)"]
)
def test_an_events_color_cant_carry_css(color):
    name = style.color_css_class(color)
    assert re.fullmatch(r"event-color-[0-9a-f]{6}", name)
    assert all(re.fullmatch(r"[0-9a-f]{6}", c) for c in style._colors)


def test_links_in_notes_are_always_valid_markup():
    pick = random.Random(3)
    parts = [
        "https://a.b/",
        "<b>",
        "&amp;",
        "'",
        '"',
        "javascript:x",
        " ",
        "\n",
        "é",
        "\u202e",
        "me@x.org",
        ">",
        "%",
    ]
    for _ in range(3000):
        text = "".join(pick.choices(parts, k=pick.randint(1, 12)))
        for address in (False, True):
            markup = linkify(text, address)
            ok, _attrs, shown, _accel = Pango.parse_markup(re.sub(r"</?a\b[^>]*>", "", markup), -1, "\0")
            assert ok and shown == text
            ElementTree.fromstring(f"<x>{markup}</x>")  # each quote and tag closed


def _junk(pick: random.Random, depth: int = 0):
    """Any JSON at all."""
    kinds = [None, True, -1, 1e308, 10**30, "", "2026-13-45", "Mo-Su 25:99-", "é" * 50]
    if depth < 3 and pick.random() < 0.5:
        keys = [
            "properties",
            "geometry",
            "coordinates",
            "extratags",
            "hourly",
            "time",
            "current",
            "daily",
            "name",
        ]
        if pick.random() < 0.5:
            return {pick.choice(keys): _junk(pick, depth + 1) for _ in range(3)}
        return [_junk(pick, depth + 1) for _ in range(pick.randint(0, 3))]
    return pick.choice(kinds)


def test_junk_from_the_web_services_is_no_answer(monkeypatch):
    pick, now = random.Random(4), {}
    monkeypatch.setattr(online, "get_json", lambda _url, _params, done, *_rest: done(now["data"]))
    for n in range(3000):
        now["data"] = pick.choice([_junk(pick), [_junk(pick)], {"features": [_junk(pick)]}])
        for ask in (
            lambda done: places.search("x", None, done),
            lambda done, n=n: weather.forecast(n % 180, n / 100, done),
        ):
            answers = []
            ask(answers.append)
            assert len(answers) == 1


def test_opening_hours_junk():
    pick = random.Random(5)
    parts = ["Mo", "-", "Fr", " ", "09:00", "25:99", ";", ",", "off", "24/7", "PH", "+", "99999999999", "é"]
    for _ in range(5000):
        hours = places.OpeningHours.parse("".join(pick.choices(parts, k=pick.randint(0, 9))))
        assert hours is None or isinstance(hours, places.OpeningHours)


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
                ical.instances(comp, *YEAR, ical.builtin_zone)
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


@pytest.mark.parametrize(
    "method, args", [("GetInitialResultSet", (["a"],)), ("ActivateResult", ("x", [], 0))]
)
def test_the_shells_search_always_gets_an_answer(method, args):
    """Even if Din has a bug: the Shell would wait for it."""

    class Broken:
        busy = False

        def __getattr__(self, _name):
            raise RuntimeError("a bug")

    app = Broken()
    app.backend = app
    answers = []
    call = SimpleNamespace(
        return_value=lambda value: answers.append(value),
        return_dbus_error=lambda *error: answers.append(error),
    )
    types = {"GetInitialResultSet": "(as)", "ActivateResult": "(sasu)"}
    SearchProvider(app)._on_call(None, "", "", "", method, GLib.Variant(types[method], args), call)
    assert len(answers) == 1


def test_a_hostile_update_server_changes_nothing(monkeypatch):
    """Check for Updates with any answer at all: no crash, and only Din's own page and a
    plain version number ever come out of it."""
    from din.model import updates

    pick = random.Random(8)
    for _ in range(3000):
        answer = {"tag_name": pick.choice(["v9.9.9", "9.9", "v9; reboot", _junk(pick)])}
        for key in ("body", "html_url", "published_at", "assets"):
            answer[key] = pick.choice([_junk(pick), [_junk(pick)], "https://evil.example/", "file:///etc"])
        update = updates.read_release(pick.choice([answer, _junk(pick)]), "1.0.0")
        if update is not None:
            assert update.page.startswith(updates.REPO)
            assert re.fullmatch(r"[0-9.]+", update.version)
            assert update.file in (None, f"din-{update.version}.flatpak")
            assert len(update.new) <= updates.FEW
