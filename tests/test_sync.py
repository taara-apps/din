# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Calendars on a server: against a real CalDAV server (Radicale, on this computer only)
that can be told to fail. Whatever happens, no event may be lost or doubled.

Radicale is among the packages for development (pyproject.toml)."""

import base64
import random
import socket
import ssl
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from datetime import datetime
from socketserver import ThreadingMixIn
from wsgiref.simple_server import WSGIRequestHandler, WSGIServer, make_server
from zoneinfo import ZoneInfo

import gi
import pytest

gi.require_version("ECal", "2.0")
from gi.repository import ECal, Gio
from gi.repository import ICalGLib as I

from din.model import caldav, ical, sync
from din.model.caldav import DavError, Server
from din.model.localstore import CalendarFile, FileClient, read_calendar
from din.model.models import Event, Freq

radicale = pytest.importorskip("radicale")
from radicale import config as radicale_config

USER, PASSWORD = "ana", "s3cret pässword"
MKCOL = (
    '<D:mkcol xmlns:D="DAV:" xmlns:C="urn:ietf:params:xml:ns:caldav" xmlns:A="http://apple.com/ns/ical/">'
    "<D:set><D:prop><D:resourcetype><D:collection/><C:calendar/></D:resourcetype>"
    "<D:displayname>{name}</D:displayname><A:calendar-color>#3584e4ff</A:calendar-color>"
    "<C:supported-calendar-component-set>{comps}</C:supported-calendar-component-set>"
    "</D:prop></D:set></D:mkcol>"
)


class Quiet(WSGIRequestHandler):
    def log_message(self, *args):
        pass


class Threaded(ThreadingMixIn, WSGIServer):
    daemon_threads = True


class World:
    """The server, with every request written down, and a hook to answer in its place."""

    def __init__(self, folder):
        settings = radicale_config.load()
        settings.update(
            {
                "auth": {
                    "type": "htpasswd",
                    "htpasswd_filename": str(folder / "users"),
                    "htpasswd_encryption": "plain",
                    "delay": "0",
                    "failed_auth_delay_min": "0",
                    "failed_auth_delay_max": "0",
                },
                "storage": {"filesystem_folder": str(folder / "server")},
                "logging": {"level": "critical"},
            },
            "test",
        )
        (folder / "users").write_text(f"{USER}:{PASSWORD}\n", "utf-8")
        self.app = radicale.Application(settings)
        self.log: list[tuple[str, str]] = []
        self.hook = None  # (method, path, environ) -> None or (status, headers, body)
        self.after = None  # (method, status, body) -> body
        self.httpd = make_server("127.0.0.1", 0, self.answer, Threaded, Quiet)
        self.address = f"http://127.0.0.1:{self.httpd.server_port}/"
        self.serve()
        self.other = Server(self.address, USER, PASSWORD, "Other")  # another device
        for name, comps in (("work", ["VEVENT"]), ("todo", ["VTODO"])):
            body = MKCOL.format(name=name.title(), comps="".join(f'<C:comp name="{c}"/>' for c in comps))
            assert self.other._write("MKCOL", self.url(name), body, {}).status == 201
        self.log.clear()

    def serve(self):
        threading.Thread(target=self.httpd.serve_forever, args=(0.02,), daemon=True).start()

    def unplug(self):
        """No internet: nothing answers at this address."""
        self.httpd.shutdown()
        self.httpd.server_close()

    def plug_in(self):
        port = int(self.address.rstrip("/").rpartition(":")[2])
        self.httpd = make_server("127.0.0.1", port, self.answer, Threaded, Quiet)
        self.serve()

    def url(self, name="work"):
        return f"{self.address}{USER}/{name}/"

    def answer(self, environ, start):
        method, path = environ["REQUEST_METHOD"], environ["PATH_INFO"]
        if environ.get("HTTP_AUTHORIZATION"):
            self.log.append((method, path))
            if self.hook and (made := self.hook(method, path, environ)):
                status, headers, body = made
                start(status, [*headers, ("Content-Length", str(len(body)))])
                return [body]
        if not self.after:
            return self.app(environ, start)
        environ.pop("HTTP_ACCEPT_ENCODING", None)  # the hook reads the answer
        got = []
        body = b"".join(self.app(environ, lambda status, headers, *_a: got.extend((status, headers))))
        body = self.after(method, got[0], body)
        start(
            got[0],
            [(k, v) for k, v in got[1] if k.lower() not in ("content-length", "content-encoding")]
            + [("Content-Length", str(len(body)))],
        )
        return [body]

    def writes(self):
        return [m for m, _p in self.log if m in ("PUT", "DELETE")]

    # What another device does.

    def put(self, uid, text, name="work"):
        assert self.other._write(
            "PUT", self.url(name) + f"{uid}.ics", text, {"Content-Type": "text/calendar"}
        ).status in (201, 204)

    def drop(self, uid):
        assert self.other._write("DELETE", self.url() + f"{uid}.ics", "", {}).status in (200, 204)

    def stored(self, name="work"):
        kind = "tasks" if name == "todo" else "events"
        hrefs = [href for href, _e in self.other.etags(self.url(name), kind).values()]
        out = {}
        for _h, _e, text in self.other.texts(self.url(name), hrefs):
            uid, comps, _z = sync.parse_object(text, kind)
            assert uid not in out, "the same event twice"
            out[uid] = comps
        return out


@pytest.fixture
def world(tmp_path):
    w = World(tmp_path)
    yield w
    w.httpd.shutdown()
    w.httpd.server_close()


class Device:
    """Din on one computer."""

    def __init__(self, world, folder, name="work", readonly=False):
        self.world, self.folder, self.name = world, folder, name
        self.kind = "tasks" if name == "todo" else "events"
        self.readonly = readonly
        self.trash = []
        self.worker = ThreadPoolExecutor(1)
        self.path = folder / "work.ics"
        self.stop = Gio.Cancellable()
        self.start()

    def start(self):
        """As when Din starts: everything is read from the files."""
        if not self.path.exists():
            CalendarFile.create(self.path, "Work", "#3584e4", None).save()
        self.client = FileClient(CalendarFile.load(self.path, None))

    def sync(self, password=PASSWORD):
        server = Server(self.world.address, USER, password, "Din", self.stop)
        mirror = sync.Mirror(self.client, self.kind, self.trash.extend)
        state = sync.State.load(self.folder / "work.json")
        job = sync.Sync(
            server,
            self.world.url(self.name),
            mirror,
            state,
            lambda op: self.worker.submit(op).result(),
            self.folder / "removed",
            self.readonly,
        )
        return job.run()

    def add(self, title, **more):
        ev = Event(title, datetime(2026, 12, 24, 9), datetime(2026, 12, 24, 10), tzid="Europe/Berlin", **more)
        return self.client.create_object_sync(ical.component_from_event(ev))[1]

    def rename(self, uid, title):
        comp = self.client.get_objects_for_uid_sync(uid)[1][0]
        comp.set_summary(title)
        self.client.modify_object_sync(comp, ECal.ObjModType.ALL)

    def remove(self, uid):
        self.client.remove_object_sync(uid, None, ECal.ObjModType.ALL)

    def titles(self):
        return {
            uid: sorted(c.get_summary() for c in self.client.get_objects_for_uid_sync(uid)[1])
            for uid in self.client.uids()
        }


@pytest.fixture
def din(world, tmp_path):
    (tmp_path / "din").mkdir()
    return Device(world, tmp_path / "din")


def titles(stored):
    return {uid: sorted(c.get_summary() for c in comps) for uid, comps in stored.items()}


def ics(uid, title, more="", kind="VEVENT"):
    times = "DTSTART:20261224T090000Z\r\nDTEND:20261224T100000Z\r\n" if kind == "VEVENT" else ""
    return (
        "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//Other//EN\r\n"
        f"BEGIN:{kind}\r\nUID:{uid}\r\nDTSTAMP:20260101T000000Z\r\n{times}SUMMARY:{title}\r\n{more}END:{kind}\r\n"
        "END:VCALENDAR\r\n"
    )


RICH = """BEGIN:VCALENDAR
VERSION:2.0
PRODID:-//Apple Inc.//iOS 26//EN
BEGIN:VTIMEZONE
TZID:Office Time
BEGIN:STANDARD
DTSTART:19701101T020000
TZOFFSETFROM:-0230
TZOFFSETTO:-0330
RRULE:FREQ=YEARLY;BYMONTH=11;BYDAY=1SU
END:STANDARD
BEGIN:DAYLIGHT
DTSTART:19700308T020000
TZOFFSETFROM:-0330
TZOFFSETTO:-0230
RRULE:FREQ=YEARLY;BYMONTH=3;BYDAY=2SU
END:DAYLIGHT
END:VTIMEZONE
BEGIN:VEVENT
UID:rich@example.org
DTSTAMP:20260101T000000Z
DTSTART;TZID=Office Time:20261201T090000
DTEND;TZID=Office Time:20261201T093000
RRULE:FREQ=DAILY;COUNT=20
EXDATE;TZID=Office Time:20261203T090000
SUMMARY:Stand-up\\, with a comma\\; and more
DESCRIPTION:A long line that has to be folded because it is longer than 75 characters\\nand ünïcode 🎉
X-APPLE-STRUCTURED-LOCATION;VALUE=URI;X-TITLE="Room; 4":geo:1.5,2.5
X-SOMETHING-NEW;X-P="a:b":kept
CONFERENCE;VALUE=URI;FEATURE=VIDEO:https://meet.example.org/x
BEGIN:VALARM
ACTION:DISPLAY
DESCRIPTION:Soon
TRIGGER:-PT10M
X-WR-ALARMUID:77
END:VALARM
END:VEVENT
BEGIN:VEVENT
UID:rich@example.org
DTSTAMP:20260101T000000Z
RECURRENCE-ID;TZID=Office Time:20261204T090000
DTSTART;TZID=Office Time:20261204T110000
DTEND;TZID=Office Time:20261204T113000
SUMMARY:Stand-up\\, later
END:VEVENT
END:VCALENDAR
""".replace("\n", "\r\n")


# -- finding the calendars


def test_finds_the_calendars(world):
    found = Server(world.address, USER, PASSWORD, "Din").find()
    assert {(c.name, c.kinds, c.color, c.readonly) for c in found.calendars} == {
        ("Work", ("events",), "#3584e4", False),
        ("Todo", ("tasks",), "#3584e4", False),
    }


def test_wrong_password_and_address(world):
    with pytest.raises(DavError) as e:
        Server(world.address, USER, "wrong", "Din").find()
    assert e.value.kind == caldav.PASSWORD
    with pytest.raises(DavError) as e:
        Server("http://127.0.0.1:1/", USER, PASSWORD, "Din").find()
    assert e.value.kind == caldav.OFFLINE


def test_an_ordinary_website_is_not_a_calendar_server(world):
    world.hook = lambda *_a: ("200 OK", [("Content-Type", "text/html")], b"<html>Hello</html>")
    with pytest.raises(DavError) as e:
        Server(world.address, USER, PASSWORD, "Din").find()
    assert e.value.kind == caldav.ADDRESS


@pytest.mark.parametrize(
    "typed, full",
    [
        ("cloud.example.org", "https://cloud.example.org/"),
        (" https://me:secret@cloud.example.org/dav?x=1#y ", "https://cloud.example.org/dav"),
        ("http://localhost:5232", "http://localhost:5232/"),
    ],
)
def test_addresses(typed, full):
    assert caldav.full_address(typed) == full


@pytest.mark.parametrize(
    "typed",
    [
        "http://cloud.example.org",
        "ftp://x.org",
        "",
        "https://",
        "a b",
        "https://x:99999/",
        "file:///etc/passwd",
    ],
)
def test_refused_addresses(typed):
    with pytest.raises(DavError):
        caldav.full_address(typed)


@pytest.mark.parametrize(
    "home, url, ok",
    [
        ("https://caldav.icloud.com/", "https://p42-caldav.icloud.com:443/1/", True),
        ("https://cloud.example.org/", "https://evil.example.com/", False),
        ("https://cloud.example.org/", "http://cloud.example.org/", False),
        ("https://a.co.uk/", "https://b.co.uk/", False),
        ("https://10.0.0.1/", "https://10.0.0.2/", False),
        ("https://x.org/", "https://x.org.evil.com/", False),
    ],
)
def test_who_gets_the_password(home, url, ok):
    assert caldav.may_send(home, url) is ok


@pytest.mark.parametrize(
    "url",
    [
        "https://evil.example.net\\@cloud.example.org/",
        "https://evil.example.net\\.cloud.example.org/",
        "https://evil.example.net/\\@cloud.example.org/",
        "https://cloud.example.org\\@evil.example.net/",
        "https://evil.example.net@cloud.example.org/",
        "https://cloud.example.org\t.evil.example.net/",
        "https://cloud.example.org\n@evil.example.net/",
        "https:\\\\evil.example.net\\cloud.example.org/",
        "https://cloud.example.org:x/",
        "https://[cloud.example.org/",
    ],
)
def test_an_address_in_doubt_gets_no_password(url):
    try:
        assert not caldav.may_send("https://cloud.example.org/", url)
    except ValueError:
        pass  # no address at all


def test_ordinary_addresses_still_do():
    for url in ("/a b/", "/%40me/", "/me@home/", "/ü/", "/a?b=c", ":443/x", "/~me/"):
        assert caldav.may_send("https://cloud.example.org/", f"https://cloud.example.org{url}"), url
    assert caldav.may_send("https://müller.example/", "https://xn--mller-kva.example/") is False  # as before
    assert caldav.may_send("https://müller.example/", "https://müller.example/cal/")


def test_what_reads_a_page_follows_nothing_by_itself(world):
    """GET is the one the package leaves to what's below it."""
    asked = []

    def trap(environ, start):
        asked.append(environ["PATH_INFO"])
        start("200 OK", [])
        return [b""]

    thief = make_server("127.0.0.1", 0, trap, WSGIServer, Quiet)
    threading.Thread(target=thief.serve_forever, daemon=True).start()
    world.hook = lambda *_a: ("302 Found", [("Location", f"http://localhost:{thief.server_port}/x")], b"")
    client = Server(world.address, USER, PASSWORD, "Din")._client
    with pytest.raises(DavError) as e:
        client.request(world.url(), "GET")
    thief.shutdown()
    assert e.value.kind == caldav.INSECURE and asked == []


def test_an_answer_that_never_ends_is_given_up(world, monkeypatch):
    """A byte now and then, so nothing ever seems to be wrong."""
    monkeypatch.setattr(caldav, "MAX_WAIT_S", 1)
    door = socket.create_server(("127.0.0.1", 0))

    def drip():
        with suppress(OSError):
            for _n in range(3):
                guest, _ = door.accept()
                guest.recv(65536)
                guest.sendall(b"HTTP/1.1 207 Multi-Status\r\nContent-Length: 100000\r\n\r\n")
                for _m in range(200):
                    guest.sendall(b" ")
                    time.sleep(0.05)

    threading.Thread(target=drip, daemon=True).start()
    address, before = f"http://127.0.0.1:{door.getsockname()[1]}/", time.monotonic()
    with pytest.raises(DavError):
        Server(address, USER, PASSWORD, "Din").marker(address)
    door.close()
    assert time.monotonic() - before < 4


def test_a_redirect_elsewhere_gets_no_password(world):
    asked = []

    def trap(environ, start):
        asked.append(environ.get("HTTP_AUTHORIZATION"))
        start("401 Unauthorized", [("WWW-Authenticate", 'Basic realm="x"')])
        return [b""]

    thief = make_server("127.0.0.1", 0, trap, WSGIServer, Quiet)
    threading.Thread(target=thief.serve_forever, daemon=True).start()
    world.hook = lambda *_a: ("302 Found", [("Location", f"http://localhost:{thief.server_port}/")], b"")
    with pytest.raises(DavError) as e:
        Server(world.address, USER, PASSWORD, "Din").marker(world.url())
    thief.shutdown()
    assert e.value.kind == caldav.INSECURE and asked == []


# -- both ways


def test_both_directions(world, din):
    world.put("theirs", ics("theirs", "Theirs"))
    mine = din.add("Mine")
    result = din.sync()
    assert (result.sent, result.taken) == (1, 1)
    assert din.titles() == titles(world.stored()) == {"theirs": ["Theirs"], mine: ["Mine"]}
    din.rename(mine, "Mine, changed")
    world.put("theirs", ics("theirs", "Theirs, changed"))
    din.sync()
    assert din.titles() == titles(world.stored()) == {"theirs": ["Theirs, changed"], mine: ["Mine, changed"]}
    din.remove(mine)
    world.drop("theirs")
    din.sync()
    assert din.titles() == titles(world.stored()) == {}
    assert din.trash == []


def test_nothing_changed_sends_nothing(world, din):
    world.put("rich", RICH)
    for n in range(5):
        world.put(f"e{n}", ics(f"e{n}", f"Event {n}"))
    mine = din.add("Mine", freq=Freq.WEEKLY)
    din.sync()
    din.sync()  # after sending something, the list is read once more
    world.log.clear()
    din.sync()
    assert world.log == [("PROPFIND", f"/{USER}/work/")]
    din.start()  # read from the file again
    (din.folder / "work.json").write_text(
        (din.folder / "work.json").read_text().replace('"marker": "', '"marker": "x')
    )
    din.sync()
    assert world.writes() == []
    assert mine in din.titles()


EMPTY = "X-LIC-ERROR;X-LIC-ERRORTYPE=VALUE-PARSE-ERROR:No value for LOCATION property. Removing:\r\n"


def test_libicals_errors_about_empty_fields_arent_sent(world, din, monkeypatch):
    """Copies from before Din dropped them have them still. They don't count as a change."""
    with monkeypatch.context() as before:
        before.setattr(ical, "drop_empty_errors", lambda _comp: None)
        world.put("old", ics("old", "Lunch", EMPTY))
        din.sync()
    assert "X-LIC-ERROR" in din.path.read_text()
    din.start()
    world.log.clear()
    assert din.sync().sent == 0 and world.writes() == []
    (din.folder / "work.json").write_text("{nonsense")
    assert din.sync().conflicts == 0 and world.writes() == []
    world.put("new", ics("new", "Dinner", EMPTY + "LOCATION:\r\n"))
    din.rename("old", "Brunch")
    din.sync()
    [(_href, _etag, text)] = world.other.texts(world.url(), [f"{world.url()}old.ics"])
    assert "Brunch" in text and "X-LIC-ERROR" not in text
    [new] = din.client.get_objects_for_uid_sync("new")[1]
    assert "X-LIC-ERROR" not in new.as_ical_string()


def test_state_lost_sends_and_doubles_nothing(world, din):
    world.put("rich", RICH)
    mine = din.add("Mine")
    din.sync()
    before = titles(world.stored())
    (din.folder / "work.json").write_text("{nonsense")
    din.start()
    world.log.clear()
    result = din.sync()
    assert world.writes() == [] and result.conflicts == 0 and din.trash == []
    assert din.titles() == titles(world.stored()) == before and mine in before


def test_everything_in_an_event_survives(world, din):
    world.put("rich", RICH)
    din.sync()
    uid = "rich@example.org"
    din.start()
    comps = din.client.get_objects_for_uid_sync(uid)[1]
    master = next(c for c in comps if c.get_recurrenceid().is_null_time())
    master.set_location("Room 5")
    din.client.modify_object_sync(master, ECal.ObjModType.ALL)
    din.sync()
    hrefs = [h for h, _e in world.other.etags(world.url(), "events").values()]
    [(_h, _e, text)] = world.other.texts(world.url(), hrefs)
    flat = text.replace("\r\n", "\n").replace("\n ", "")
    for line in (
        "LOCATION:Room 5",
        "BEGIN:VTIMEZONE",
        "TZID:Office Time",
        "TZOFFSETTO:-0330",
        "EXDATE;TZID=Office Time:20261203T090000",
        "RECURRENCE-ID;TZID=Office Time:20261204T090000",
        "X-SOMETHING-NEW",
        "X-APPLE-STRUCTURED-LOCATION",
        "https://meet.example.org/x",
        "X-WR-ALARMUID:77",
        "ünïcode 🎉",
    ):
        assert line in flat, line
    assert "METHOD" not in flat and "freeassociation" not in flat


def test_a_known_time_zone_is_sent_along(world, din):
    din.add("Berlin")
    din.sync()
    [(_h, _e, text)] = world.other.texts(
        world.url(), [h for h, _e in world.other.etags(world.url(), "events").values()]
    )
    start = datetime(2026, 12, 24, 9).astimezone(ZoneInfo("Europe/Berlin"))
    assert "TZID:Europe/Berlin" in text and f"DTSTART;TZID=Europe/Berlin:{start:%Y%m%dT%H%M%S}" in text


def test_one_occurrence(world, din):
    uid = din.add("Yoga", freq=Freq.DAILY, count=5)
    din.sync()
    comp = din.client.get_objects_for_uid_sync(uid)[1][0]
    din.client.remove_object_sync(uid, "20261226T090000", ECal.ObjModType.THIS)
    din.sync()
    [stored] = world.stored()[uid]
    assert "EXDATE" in stored.as_ical_string() and comp.get_summary() == "Yoga"


def test_tasks(world, tmp_path):
    (tmp_path / "t").mkdir()
    dev = Device(world, tmp_path / "t", "todo")
    world.put("a", ics("a", "Milk", kind="VTODO"), "todo")
    dev.sync()
    assert dev.titles() == {"a": ["Milk"]}
    dev.rename("a", "Oat milk")
    dev.sync()
    assert titles(world.stored("todo")) == {"a": ["Oat milk"]}


# -- both sides changed


def test_conflict_keeps_both(world, din):
    world.put("e", ics("e", "First"))
    din.sync()
    din.rename("e", "Mine")
    world.put("e", ics("e", "Theirs"))
    result = din.sync()
    assert result.conflicts == 1
    assert din.titles() == titles(world.stored()) == {"e": ["Theirs"]}
    assert [c.get_summary() for comps in din.trash for c in comps] == ["Mine"]


def test_the_same_change_on_both_sides_is_no_conflict(world, din):
    world.put("e", ics("e", "First"))
    din.sync()
    din.rename("e", "Same")
    world.put("e", ics("e", "Same"))
    assert din.sync().conflicts == 0
    assert din.trash == [] and din.titles() == {"e": ["Same"]}


def test_deleted_there_changed_here_stays(world, din):
    world.put("e", ics("e", "First"))
    din.sync()
    din.rename("e", "Mine")
    world.drop("e")
    din.sync()
    assert din.titles() == titles(world.stored()) == {"e": ["Mine"]}


def test_deleted_here_changed_there_comes_back(world, din):
    world.put("e", ics("e", "First"))
    din.sync()
    din.remove("e")
    world.put("e", ics("e", "Theirs"))
    din.sync()
    assert din.titles() == titles(world.stored()) == {"e": ["Theirs"]}


def test_changed_there_between_reading_and_writing(world, din):
    world.put("e", ics("e", "First"))
    din.sync()
    din.rename("e", "Mine")

    def meanwhile(method, _path, _environ):
        if method == "PUT":
            world.hook = None
            world.put("e", ics("e", "Theirs"))

    world.hook = meanwhile
    din.sync()
    assert din.titles() == titles(world.stored()) == {"e": ["Theirs"]}
    assert len(din.trash) == 1


def test_changed_here_while_syncing(world, din):
    world.put("e", ics("e", "First"))
    din.sync()
    world.put("e", ics("e", "Theirs"))

    def meanwhile(method, _path, environ):
        if method == "REPORT":
            world.hook = None
            din.worker.submit(din.rename, "e", "Mine").result()

    world.hook = meanwhile
    din.sync()
    assert din.titles() == titles(world.stored()) == {"e": ["Theirs"]}
    assert [c.get_summary() for comps in din.trash for c in comps] == ["Mine"]


# -- nothing is deleted because of a bad answer


def cut(method, _status, body):
    return body[: len(body) // 2] if method == "REPORT" else body


def empty_error(method, _status, body):
    return b"<html>Gateway timeout</html>" if method == "REPORT" else body


def short(method, _status, body):
    """A list that says it isn't complete (RFC 5323)."""
    if method != "REPORT":
        return body
    part = (
        f"<response><href>/{USER}/work/</href><status>HTTP/1.1 507 Insufficient Storage</status></response>"
    )
    head, _sep, _rest = body.decode().partition("<response>")
    return (head + part + "</multistatus>").encode()


@pytest.mark.parametrize("spoil", [cut, empty_error, short])
def test_half_an_answer_deletes_nothing(world, din, spoil):
    for n in range(12):
        world.put(f"e{n}", ics(f"e{n}", f"Event {n}"))
    din.sync()
    world.put("new", ics("new", "New"))
    world.after = spoil
    with pytest.raises(DavError) as e:
        din.sync()
    assert e.value.kind == caldav.SERVER
    assert len(din.titles()) == 12
    world.after = None
    din.sync()
    assert len(din.titles()) == 13


@pytest.mark.parametrize(
    "status, kind",
    [
        ("401 No", "password"),
        ("500 Oops", "server"),
        ("503 Busy", "server"),
        ("404 Gone", "address"),
        ("200 OK", "server"),
    ],
)
def test_errors_delete_nothing(world, din, status, kind):
    world.put("e", ics("e", "First"))
    mine = din.add("Mine")
    din.sync()
    din.rename(mine, "Changed")
    world.hook = lambda *_a: (status, [], b"")
    with pytest.raises(DavError) as e:
        din.sync()
    assert e.value.kind == kind
    assert din.titles() == {"e": ["First"], mine: ["Changed"]}
    world.hook = None
    din.sync()
    assert titles(world.stored()) == {"e": ["First"], mine: ["Changed"]}


def test_lost_copy_is_not_everything_deleted(world, din):
    for n in range(12):
        world.put(f"e{n}", ics(f"e{n}", f"Event {n}"))
    din.sync()
    din.path.unlink()
    din.start()
    world.log.clear()
    din.sync()
    assert world.writes() == [] and len(din.titles()) == len(world.stored()) == 12


def test_many_deleted_there_leave_a_copy(world, din):
    for n in range(12):
        world.put(f"e{n}", ics(f"e{n}", f"Event {n}"))
    din.sync()
    for n in range(12):
        world.drop(f"e{n}")
    din.sync()
    assert din.titles() == {}
    [kept] = (din.folder / "removed").iterdir()
    assert len(ical.children(read_calendar(kept), I.ComponentKind.VEVENT_COMPONENT)) == 12


# -- stopped halfway


def test_offline_changes_go_out_later(world, din):
    world.put("e", ics("e", "First"))
    world.put("f", ics("f", "Second"))
    din.sync()
    world.hook = lambda *_a: ("503 Busy", [], b"")
    new = din.add("New")
    din.rename("e", "Changed")
    din.remove("f")
    for _n in range(3):
        with pytest.raises(DavError):
            din.sync()
    din.start()
    world.hook = None
    din.sync()
    assert din.titles() == titles(world.stored()) == {"e": ["Changed"], new: ["New"]}


@pytest.mark.parametrize("stop_at", range(12))
def test_killed_at_any_moment(world, din, stop_at):
    """Stopped at each request in turn, before or after the server did it; then started again."""
    for n in range(3):
        world.put(f"e{n}", ics(f"e{n}", f"Event {n}"))
    din.sync()
    a, b = din.add("A"), din.add("B")
    din.rename("e0", "Changed")
    din.remove("e1")
    world.put("e2", ics("e2", "Theirs"))
    world.put("n", ics("n", "New there"))
    count = [0]

    def fail(_method, _status, body):
        count[0] += 1
        if count[0] > stop_at:
            din.stop.cancel()  # the server did it, Din never hears of it
            time.sleep(0.02)
        return body

    world.after = fail
    try:
        din.sync()
    except DavError as e:
        assert e.kind == caldav.STOPPED
    world.after = None
    din.stop = Gio.Cancellable()
    din.start()
    din.sync()
    want = {"e0": ["Changed"], "e2": ["Theirs"], "n": ["New there"], a: ["A"], b: ["B"]}
    assert din.titles() == titles(world.stored()) == want
    assert din.trash == []


def test_the_copy_is_free_while_the_server_hangs(world, din):
    world.put("e", ics("e", "First"))
    din.sync()
    go = threading.Event()
    world.put("e", ics("e", "Theirs"))
    world.hook = lambda *_a: go.wait(10) and None
    syncing = threading.Thread(target=din.sync)
    syncing.start()
    time.sleep(0.1)
    began = time.monotonic()
    new = din.worker.submit(din.add, "Quick").result()
    took = time.monotonic() - began
    go.set()
    syncing.join(10)
    assert took < 0.1
    din.sync()
    assert titles(world.stored()) == {"e": ["Theirs"], new: ["Quick"]}


# -- things servers do


def test_refused_events_stay_and_are_not_sent_again(world, din):
    mine = din.add("Mine")
    world.hook = lambda method, *_a: ("403 Forbidden", [], b"") if method == "PUT" else None
    assert din.sync().refused == ["Mine"]
    world.log.clear()
    assert din.sync().refused == [] and world.writes() == []
    assert din.titles() == {mine: ["Mine"]}
    world.hook = None
    din.rename(mine, "Again")
    din.sync()
    assert titles(world.stored()) == {mine: ["Again"]}


def test_read_only_calendars_send_nothing(world, tmp_path):
    (tmp_path / "r").mkdir()
    dev = Device(world, tmp_path / "r", readonly=True)
    world.put("e", ics("e", "First"))
    dev.sync()
    dev.remove("e")
    world.log.clear()
    dev.sync()
    assert world.writes() == [] and "e" in world.stored()


def test_unreadable_events_are_left_alone(world, din):
    world.put("e", ics("e", "First"))
    world.put("bad", ics("bad", "Bad"))
    world.after = lambda m, _s, body: body.replace(b"UID:bad", b"NOT:bad") if m == "REPORT" else body
    din.sync()
    assert din.titles() == {"e": ["First"]}
    world.log.clear()
    world.put("e", ics("e", "Changed"))
    din.sync()
    world.after = None
    assert din.titles() == {"e": ["Changed"]} and world.writes() == ["PUT"]  # the other device's
    assert set(world.stored()) == {"e", "bad"}


def test_odd_uids(world, din):
    for uid in ("a/b c@x.org", "../../etc/passwd", "ü" * 40, "x" * 300):
        comp = I.Component.new_from_string(ics("U", "Odd")).get_first_component(
            I.ComponentKind.VEVENT_COMPONENT
        )
        comp.set_uid(uid)
        din.client.create_object_sync(comp)
    din.sync()
    assert titles(world.stored()) == din.titles() and len(din.titles()) == 4
    world.log.clear()
    din.sync()
    assert world.writes() == []


@pytest.mark.parametrize(
    "body",
    [
        b'<!DOCTYPE x [<!ENTITY a "b">]><multistatus xmlns="DAV:"/>',
        b"",
        b"<a/>",
        b'<multistatus xmlns="DAV:"><response/></multistatus>',
        "<x>é</x>".encode("latin-1"),
    ],
)
def test_hostile_lists(body):
    with pytest.raises(DavError):
        caldav.read_multistatus(body)


def test_the_password_is_not_in_the_files(world, din):
    din.add("Mine")
    din.sync()
    secret = PASSWORD.encode()
    for path in din.folder.rglob("*"):
        if path.is_file():
            data = path.read_bytes()
            assert secret not in data and base64.b64encode(f"{USER}:{PASSWORD}".encode()) not in data


def test_a_false_certificate_gets_no_password(tmp_path):
    """Someone in between, with a certificate nobody vouches for."""
    key, cert = tmp_path / "key.pem", tmp_path / "cert.pem"
    made = subprocess.run(
        ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1", "-subj", "/CN=localhost"]
        + ["-addext", "subjectAltName=DNS:localhost", "-keyout", str(key), "-out", str(cert)],
        capture_output=True,
    )
    if made.returncode:
        pytest.skip("openssl isn't here")
    heard = []

    def answer(environ, start):
        heard.append(environ.get("HTTP_AUTHORIZATION"))
        start("401 No", [("WWW-Authenticate", 'Basic realm="x"')])
        return [b""]

    httpd = make_server("127.0.0.1", 0, answer, Threaded, Quiet)
    httpd.handle_error = lambda *_args: None
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(cert, key)
    httpd.socket = context.wrap_socket(httpd.socket, server_side=True)
    threading.Thread(target=httpd.serve_forever, args=(0.02,), daemon=True).start()
    try:
        with pytest.raises(DavError) as e:
            Server(f"https://localhost:{httpd.server_port}/", USER, PASSWORD, "Din").find()
        assert e.value.kind == caldav.CERTIFICATE and heard == []
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_scrambled_lists():
    """Whatever is in it: a list, or a DavError."""
    whole = (
        b'<?xml version="1.0"?><multistatus xmlns="DAV:"><response><href>/a/b.ics</href><propstat>'
        b"<prop><getetag>&quot;1&quot;</getetag></prop><status>HTTP/1.1 200 OK</status></propstat>"
        b"</response></multistatus>"
    )
    chance = random.Random(1)
    for _n in range(4000):
        body = bytearray(whole)
        for _m in range(chance.randint(1, 6)):
            at = chance.randrange(len(body))
            body[at : at + chance.randint(0, 9)] = bytes(
                chance.randrange(256) for _ in range(chance.randint(0, 4))
            )
        try:
            caldav.read_multistatus(bytes(body))
        except DavError:
            pass


@pytest.mark.parametrize(
    "text",
    [
        "",
        "<html>Sign in</html>",
        "BEGIN:VEVENT\r\nUID:a\r\nEND:VEVENT\r\n",  # an event, but not in a calendar
        "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nEND:VCALENDAR\r\n",
        "BEGIN:VCALENDAR\r\nBEGIN:VEVENT\r\nUID:a\r\nEND:VEVENT\r\nBEGIN:VEVENT\r\nUID:b\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n",
    ],
)
def test_what_isnt_one_event_is_refused(text):
    """A server's answer can be anything: it's a ValueError, that sync knows how to handle."""
    with pytest.raises(ValueError):
        sync.parse_object(text, "events")


def test_sending_many_writes_the_state_only_now_and_then(world, din, monkeypatch):
    written = []
    write = sync.atomic_write
    monkeypatch.setattr(sync, "atomic_write", lambda *args, **more: written.append(1) or write(*args, **more))
    monkeypatch.setattr(sync, "SAVE_S", 1000)
    mine = {din.add(f"Event {n}") for n in range(12)}
    assert din.sync().sent == 12
    assert mine <= din.titles().keys() and len(written) <= 5
    din.sync()
    written.clear()
    din.sync()  # nothing new
    assert not written


def test_killed_before_the_state_was_written(world, din, monkeypatch):
    """What was sent just before is found by comparing: nothing twice, nothing lost."""
    for n in range(3):
        world.put(f"e{n}", ics(f"e{n}", f"Event {n}"))
    din.sync()
    a, b = din.add("A"), din.add("B", freq=Freq.WEEKLY)
    din.rename("e0", "Changed")
    din.remove("e1")
    with monkeypatch.context() as killed:
        killed.setattr(sync.State, "save", lambda _self: None)
        assert din.sync().sent == 4
    din.start()
    world.log.clear()
    result = din.sync()
    want = {"e0": ["Changed"], "e2": ["Event 2"], a: ["A"], b: ["B"]}
    assert din.titles() == titles(world.stored()) == want
    assert result.conflicts == 0 and din.trash == [] and world.writes() == []
