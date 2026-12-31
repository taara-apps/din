# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Accounts from signing in to removing them, with the real backend and a real CalDAV
server on this computer. Run via tests/run-eds-tests.sh."""

import base64
import os
import stat
import threading
import time
from dataclasses import replace
from datetime import datetime, timedelta

import pytest

if not os.environ.get("DIN_EDS_TEST"):
    pytest.skip("needs a private EDS session: run tests/run-eds-tests.sh", allow_module_level=True)

import gi

gi.require_version("ECal", "2.0")
from gi.repository import ECal
from lxml import etree
from test_eds import pump
from test_findtime import ANSWER, ONE, freebusy
from test_oauth import Service as SignInService
from test_oauth import identity
from test_sync import MKCOL, PASSWORD, RICH, USER, World, ics, titles

from din.model import accounts, oauth
from din.model.accounts import Accounts, links_of
from din.model.caldav import C, D
from din.model.eds import SHARED_PREFIX, AccountCalendar, Backend, ChangedError
from din.model.models import Attendee, Event, Reply, Scope, Task
from din.model.trash import Trash

NINE = datetime(2026, 12, 24, 9)
TEN = datetime(2026, 12, 24, 10)


class Memory:
    """In place of the computer's password store."""

    def __init__(self):
        self.kept = {}

    def get(self, account):
        return self.kept.get(account)

    def set(self, account, password, _label):
        self.kept[account] = password
        return True

    def forget(self, account):
        self.kept.pop(account, None)


class Din:
    def __init__(self, folder, config, passwords, share=False):
        self.folder = folder
        self.backend = Backend(folder, share=share)
        pump(self.backend, lambda: not self.backend.starting)
        self.trash = Trash(folder)
        self.accounts = Accounts(self.backend, config, self.trash, passwords)
        self.reports = []
        self.accounts.connect("synced", lambda _a, report: self.reports.append(report))

    def sign_in(self, world, password=PASSWORD, user=USER):
        got = []
        self.accounts.look(world.address, user, password, lambda *answer: got.append(answer))
        pump(self.backend, lambda: got)
        return got[0]

    def add(self, world):
        found, problem = self.sign_in(world)
        assert problem is None
        links = links_of(found)
        for link in links:
            link.id = f"copy-of-{link.name.lower()}"
        account = self.accounts.add("caldav", "Server", world.address, USER, PASSWORD, found, links)
        self.settled()
        return account

    def edit(self, occ, **changes):
        self.backend.on_worker(self.backend.plan_save(occ, replace(occ.event, **changes), Scope.ALL))

    def settled(self):
        pump(
            self.backend,
            lambda: not self.accounts._stops and not self.accounts._waiting and not self.backend.writing,
        )

    def sync(self):
        done = []
        assert self.accounts.sync_now(lambda: done.append(1))
        pump(self.backend, lambda: done)
        self.settled()

    def titles(self, name="work"):
        cal = self.backend.calendar(f"copy-of-{name}")
        return sorted(c.get_summary() for c in cal.components())


@pytest.fixture
def world(tmp_path):
    (tmp_path / "server").mkdir()
    w = World(tmp_path / "server")
    yield w
    w.httpd.shutdown()
    w.httpd.server_close()


@pytest.fixture
def config():
    return {"sync-interval": 0, "sync-metered": True, "work-offline": False}


@pytest.fixture
def make(tmp_path, config, monkeypatch):
    monkeypatch.setattr(accounts, "AFTER_CHANGE_S", 0)
    made, passwords = [], Memory()

    def make(share=False):
        while made:
            made.pop().accounts.close()
        made.append(Din(tmp_path / "din", config, passwords, share))
        return made[-1]

    make.passwords = passwords
    yield make
    while made:
        made.pop().accounts.close()


def test_from_signing_in_to_removing(world, make):
    world.put("e", ics("e", "Theirs"))
    world.put("t", ics("t", "Milk", kind="VTODO"), "todo")
    din = make()
    account = din.add(world)
    cal = din.backend.calendar("copy-of-work")
    assert isinstance(cal, AccountCalendar) and cal.is_account and cal.account == "Server"
    assert din.titles() == ["Theirs"] and din.titles("todo") == ["Milk"]
    assert account.synced and not din.accounts.problems

    din.backend.create(cal.uid, Event("Mine", NINE, TEN))
    pump(din.backend, lambda: len(world.stored()) == 2)  # sent by itself
    din.settled()
    din.backend.on_worker(din.backend.plan_create_task("copy-of-todo", Task("Bread")))
    pump(din.backend, lambda: len(world.stored("todo")) == 2)
    din.settled()

    world.put("later", ics("later", "Later"))
    again = make()  # Din starts again
    pump(again.backend, lambda: again.titles() == ["Later", "Mine", "Theirs"])
    again.settled()
    [account] = again.accounts.all
    before = world.stored().keys()
    again.accounts.remove(account)
    pump(again.backend, lambda: not again.backend.writing)
    assert again.backend.calendar("copy-of-work") is None and again.accounts.all == []
    assert make.passwords.kept == {} and world.stored().keys() == before
    assert not list((again.folder / "accounts").glob("copy*"))
    assert len(list((again.folder / "backups" / "removed").iterdir())) == 2
    assert make().accounts.all == []


def test_a_wrong_password_is_not_tried_again(world, make):
    din = make()
    found, problem = din.sign_in(world, "wrong")
    assert found is None and problem.kind == accounts.PASSWORD
    account = din.add(world)
    make.passwords.kept[account.id] = "changed there"
    din.sync()
    assert din.accounts.problems[account.id].kind == accounts.PASSWORD
    world.log.clear()
    din.backend.create("copy-of-work", Event("Mine", NINE, TEN))
    pump(din.backend, lambda: din.titles() == ["Mine"])
    din.settled()
    assert world.log == []  # not until the person gives the new one
    answers = []
    din.accounts.change_password(account, "also wrong", answers.append)
    pump(din.backend, lambda: answers)
    assert answers[0].kind == accounts.PASSWORD and make.passwords.kept[account.id] == "changed there"
    din.accounts.change_password(account, PASSWORD, answers.append)
    pump(din.backend, lambda: len(answers) == 2)
    din.settled()
    assert answers[1] is None and not din.accounts.problems
    assert titles(world.stored()).popitem()[1] == ["Mine"]


def test_no_password_in_the_files(world, make):
    din = make()
    din.add(world)
    for path in din.folder.rglob("*"):
        if path.is_file():
            assert PASSWORD.encode() not in path.read_bytes(), path
            assert b"p\\u00e4ssword" not in path.read_bytes(), path
            assert stat.S_IMODE(path.stat().st_mode) == 0o600, path


def test_working_offline_sends_nothing(world, make, config):
    din = make()
    din.add(world)
    config["work-offline"] = True
    world.log.clear()
    din.backend.create("copy-of-work", Event("Mine", NINE, TEN))
    pump(din.backend, lambda: din.titles() == ["Mine"])
    din.settled()
    assert din.accounts.sync_now(lambda: None) == 0 and world.log == []
    config["work-offline"] = False
    din.sync()
    assert len(world.stored()) == 1


def test_undo_leaves_what_a_phone_changed(world, make):
    din = make()
    din.add(world)
    din.backend.create("copy-of-work", Event("Mine", NINE, TEN))
    pump(din.backend, lambda: din.titles() == ["Mine"])
    [uid] = {comp.get_uid() for comp in din.backend.calendar("copy-of-work").components()}
    left, added = {}, [("copy-of-work", uid, [])]
    din.backend.note(added, left)
    din.sync()  # the server has it now, and nothing has changed for a person
    now = din.backend.plan_restore_all(added, left, anyway=False)()
    pump(din.backend, lambda: din.titles() == [])
    din.backend.plan_restore_all(now, left, anyway=False)()
    pump(din.backend, lambda: din.titles() == ["Mine"])
    din.sync()
    world.put(uid, ics(uid, "From the phone"))
    din.sync()
    pump(din.backend, lambda: din.titles() == ["From the phone"])
    with pytest.raises(ChangedError):
        din.backend.plan_restore_all(added, left, anyway=False)()
    assert din.titles() == ["From the phone"]


def test_a_conflict_is_told_and_kept(world, make):
    world.put("e", ics("e", "First"))
    din = make()
    din.add(world)
    world.hook = lambda *_a: ("503 Busy", [], b"")
    [o] = din.backend.occurrences(datetime(2026, 12, 24), datetime(2026, 12, 25))
    din.edit(o, title="Mine")
    pump(din.backend, lambda: din.titles() == ["Mine"])
    din.settled()
    world.hook = None
    world.put("e", ics("e", "Theirs"))
    din.sync()
    assert din.titles() == ["Theirs"] and [r.conflicts for r in din.reports] == [1]
    [kept] = din.trash.shown()
    assert "SUMMARY:Mine" in kept.text and kept.calendar == "copy-of-work"
    assert "SUMMARY:Mine" in Trash(din.folder).shown()[0].text  # and on the disk


def test_choosing_calendars(world, make):
    world.put("e", ics("e", "Theirs"))
    din = make()
    account = din.add(world)
    [work] = [link for link in account.links if link.name == "Work"]
    din.accounts.use(account, work, False)
    pump(din.backend, lambda: not din.backend.writing)
    assert din.backend.calendar("copy-of-work") is None and "e" in world.stored()
    din.accounts.use(account, work, True)
    pump(din.backend, lambda: (cal := din.backend.calendar(work.id)) and cal.components())
    din.settled()
    assert world.writes() == ["PUT"]


def test_read_only_calendars(world, make, monkeypatch):
    from din.model import caldav

    world.put("e", ics("e", "Theirs"))
    real = caldav._calendar
    monkeypatch.setattr(
        caldav,
        "_calendar",
        lambda *a: (c := real(*a)) and caldav.Remote(c.url, c.name, c.color, c.kinds, True),
    )
    din = make()
    din.add(world)
    cal = din.backend.calendar("copy-of-work")
    assert cal.readonly and din.titles() == ["Theirs"] and cal not in din.backend.writable_calendars()
    monkeypatch.undo()
    din.sync()  # the person was given the right to change it
    assert not cal.readonly
    [o] = din.backend.occurrences(datetime(2026, 12, 24), datetime(2026, 12, 25))
    assert not o.event.readonly


def test_a_calendar_that_is_gone_keeps_its_copy(world, make):
    world.put("e", ics("e", "Theirs"))
    din = make()
    account = din.add(world)
    assert world.other._write("DELETE", world.url(), "", {}).status == 200
    din.sync()
    assert din.titles() == ["Theirs"]
    assert din.accounts.problems[account.id].calendar == "Work"


def test_damaged_list_of_accounts(world, make):
    din = make()
    din.add(world)
    path = din.folder / "accounts" / "accounts.json"
    path.write_text('{"accounts": [{"id"')
    assert make().accounts.all == []
    assert path.with_suffix(".damaged").exists()


def test_gnome_sees_an_accounts_calendars(world, make):
    world.put("e", ics("e", "Theirs"))
    din = make(share=True)
    account = din.add(world)
    cal = din.backend.calendar("copy-of-work")
    pump(din.backend, lambda: din.backend.shared(cal))
    din.accounts.remove(account)
    pump(din.backend, lambda: din.backend.registry.ref_source(SHARED_PREFIX + "copy-of-work") is None)


@pytest.mark.parametrize("status", ["403 Forbidden", "409 Conflict", "412 Precondition Failed"])
@pytest.mark.parametrize("target_first", [True, False])
def test_moving_an_event_between_two_calendars(world, make, tmp_path, status, target_first):
    """Many servers don't take an event that's still in another of the person's calendars."""
    body = MKCOL.format(name="Home", comps='<C:comp name="VEVENT"/>')
    assert world.other._write("MKCOL", world.url("home"), body, {}).status == 201
    world.put("event-to-move", ics("event-to-move", "Moving"))
    world.log.clear()
    din = make()
    account = din.add(world)
    account.links.sort(key=lambda link: (link.name == "Home") != target_first)

    def once(method, path, _environ):
        name = path.rpartition("/")[2]
        homes = tmp_path.glob(f"server/server/collection-root/{USER}/*/{name}")
        if method == "PUT" and any(home.parent.name not in path for home in homes):
            return status, [], b""
        return None

    world.hook = once
    work, home = (din.backend.calendar(f"copy-of-{name}") for name in ("work", "home"))

    def move():
        [comp] = work.client.get_objects_for_uid_sync("event-to-move")[1]
        home.client.create_object_sync(comp)
        work.client.remove_object_sync("event-to-move", None, ECal.ObjModType.ALL)

    din.backend.on_worker(move)
    for _n in range(2):
        din.sync()
    assert din.titles("home") == ["Moving"] and din.titles() == []
    assert titles(world.stored("home")) == {"event-to-move": ["Moving"]} and world.stored() == {}
    assert din.reports == [] and not din.accounts.problems


def test_invitations(world, make):
    """Answering changes only your answer; inviting writes who invites whom."""
    guests = (
        "ORGANIZER:mailto:sam@example.org\r\nATTENDEE;PARTSTAT=ACCEPTED:mailto:sam@example.org\r\n"
        "ATTENDEE;PARTSTAT=NEEDS-ACTION;RSVP=TRUE;X-ODD=1:mailto:ana@example.org\r\n"
    )
    world.put("invited", ics("invited", "Dinner", guests))
    din = make()
    account = din.add(world)
    account.email = "ana@example.org"
    din.backend.update_account(account)
    cal = din.backend.calendar("copy-of-work")
    assert cal.email == "ana@example.org"
    [o] = din.backend.occurrences(datetime(2026, 12, 24), datetime(2026, 12, 25))
    o.event.load_people()
    assert o.event.my_reply(cal.email) == Reply.NONE
    o.event.attendee(cal.email).reply = Reply.YES
    din.edit(o)
    din.backend.create(cal.uid, Event("Party", NINE, TEN, attendees=[Attendee("kim@example.org")]))
    pump(din.backend, lambda: len(world.stored()) == 2)
    din.settled()
    stored = {
        comps[0].get_summary(): comps[0].as_ical_string().replace("\r\n ", "")
        for comps in world.stored().values()
    }
    dinner, party = stored["Dinner"], stored["Party"]
    assert "PARTSTAT=ACCEPTED;RSVP=TRUE;X-ODD=1:mailto:ana" in dinner and "ORGANIZER:mailto:sam" in dinner
    assert "ORGANIZER:mailto:ana@example.org" in party and "mailto:kim@example.org" in party
    # Nothing here may tell the server, and so the guests, that a meeting is off.
    world.log.clear()
    din.accounts.use(account, next(link for link in account.links if link.name == "Work"), False)
    din.accounts.remove(account)
    pump(din.backend, lambda: not din.backend.writing)
    assert world.writes() == []


def with_outbox(world, answer):
    """The server also answers when people are busy (RFC 6638; Radicale itself doesn't)."""
    asked = []

    def hook(method, path, environ):
        if path.endswith("/outbox/") and method == "POST":
            asked.append(environ["wsgi.input"].read(int(environ["CONTENT_LENGTH"])).decode())
            return answer()
        return None

    def after(method, _status, body):
        if method != "PROPFIND" or b"schedule-outbox-URL" not in body:
            return body
        root = etree.fromstring(body)
        for prop in list(root.iter(f"{C}schedule-outbox-URL")):  # among those it doesn't have
            prop.getparent().remove(prop)
        have = etree.SubElement(root.find(f"{D}response"), f"{D}propstat")
        etree.SubElement(etree.SubElement(have, f"{D}prop"), f"{C}schedule-outbox-URL").append(
            etree.fromstring(f'<href xmlns="DAV:">/{USER}/outbox/</href>')
        )
        etree.SubElement(have, f"{D}status").text = "HTTP/1.1 200 OK"
        return etree.tostring(root)

    world.hook, world.after = hook, after
    return asked


def ask_busy(din, who=("kim@example.org", "sam@example.org")):
    got = []
    cal = din.backend.calendar("copy-of-work")
    cal.email = "ana@example.org"
    din.accounts.busy_times(cal, list(who), NINE, TEN, "an-event", lambda *answer: got.append(answer))
    pump(din.backend, lambda: got)
    return got[0]


def test_when_guests_are_busy(world, make):
    din = make()
    din.add(world)
    assert ask_busy(din) == ({}, None)  # a server that doesn't do invitations: nobody is known

    text = freebusy("kim@example.org", "FREEBUSY:20261126T090000Z/PT1H")
    one = ONE.format(who="kim@example.org", status="2.0;Success", text=text)
    other = ONE.format(who="sam@example.org", status="3.7;Unknown", text="")
    body = ANSWER.format(one + other).encode()
    asked = with_outbox(world, lambda: ("200 OK", [("Content-Type", "application/xml")], body))
    found, problem = ask_busy(din)
    assert problem is None and list(found) == ["kim@example.org"] and len(found["kim@example.org"]) == 1
    [request] = asked
    assert "ATTENDEE:mailto:sam@example.org" in request and "ORGANIZER:mailto:ana@example.org" in request
    assert world.writes() == []


def test_when_guests_are_busy_but_the_server_fails(world, make):
    din = make()
    din.add(world)
    with_outbox(world, lambda: ("500 No", [], b""))
    found, problem = ask_busy(din)
    assert found is None and problem.kind == "server"
    with_outbox(world, lambda: ("403 No", [], b""))
    assert ask_busy(din)[1].kind == "server"  # the password is right: it isn't asked for again
    # Closed before the answer came: nothing is told.
    got = []
    cal = din.backend.calendar("copy-of-work")
    din.accounts.busy_times(cal, ["kim@example.org"], NINE, TEN, None, lambda *a: got.append(a)).cancel()
    pump(din.backend, lambda: not any(t.name == "din-sync" for t in threading.enumerate()))
    din.settled()
    assert got == []


def test_the_guests_go_only_to_the_accounts_own_server(world, make, monkeypatch):
    din = make()
    din.add(world)
    asked = with_outbox(world, lambda: ("307 Over there", [("Location", "https://evil.invalid/")], b""))
    assert ask_busy(din)[1].kind == "insecure" and len(asked) == 1
    monkeypatch.setattr("din.model.caldav.MAX_ANSWER", 100_000)
    with_outbox(world, lambda: ("200 OK", [], b" " * 200_000))
    assert ask_busy(din)[1].detail == "The answer is too long"


def test_mobile_data_and_how_often(world, make, config, monkeypatch):
    din = make()
    account = din.add(world)
    monkeypatch.setattr(din.accounts, "_network", Metered())
    config["sync-metered"] = False
    assert not din.accounts.sync(account.id)
    assert din.accounts.sync(account.id, asked=True)  # Sync Now does, all the same
    din.settled()
    config["sync-metered"] = True
    assert din.accounts.sync(account.id)
    din.settled()

    started = []
    monkeypatch.setattr(din.accounts, "sync", lambda account_id, **_more: started.append(account_id))
    din.accounts._tried = time.monotonic() - 16 * 60
    config["sync-interval"] = 0  # only when asked
    din.accounts._tick()
    config["sync-interval"] = 30
    din.accounts._tick()
    assert started == []
    config["sync-interval"] = 15
    din.accounts._tick()
    din.accounts._tick()  # not again right away
    assert started == [account.id]


class Metered:
    """A connection that's charged by use."""

    def get_network_metered(self):
        return True

    def get_network_available(self):
        return True


def test_reminders_while_din_is_closed(world, make):
    """GNOME doesn't see the calendars: the small helper gets their reminders."""
    from collections import defaultdict

    from din import notify, reminders

    din = make()
    din.add(world)
    soon = datetime.now().replace(microsecond=0) + timedelta(hours=2)
    din.backend.create("copy-of-work", Event("Dentist", soon, soon + timedelta(hours=1), reminders=[10]))
    pump(din.backend, lambda: din.titles() == ["Dentist"])
    settings = defaultdict(lambda: None, {"event-reminders": True, "run-in-background": True})
    service = reminders.ReminderService(None, din.backend, settings)
    service._ready = True
    assert service.hand_over()
    assert any("Dentist" in str(item) for item in notify.read_list()[1])


def test_stopping_a_calendar_while_it_syncs(world, make):
    world.put("e", ics("e", "Theirs"))
    din = make()
    account = din.add(world)
    go = threading.Event()
    world.hook = lambda *_a: go.wait(5) and None
    din.accounts.sync(account.id, asked=True)
    din.accounts.use(account, next(link for link in account.links if link.name == "Work"), False)
    go.set()
    din.settled()
    assert not din.accounts.problems and din.backend.calendar("copy-of-work") is None
    assert "e" in world.stored()


def test_quitting_sends_what_was_just_changed(world, make, monkeypatch):
    din = make()
    din.add(world)
    monkeypatch.setattr(accounts, "AFTER_CHANGE_S", 60)
    din.backend.create("copy-of-work", Event("Just now", NINE, TEN))
    pump(din.backend, lambda: din.accounts._waiting)
    din.accounts.send_now()
    pump(din.backend, lambda: not din.accounts.unsent)
    assert len(world.stored()) == 1


# -- signing in in the browser (Google) ---------------------------------------------


@pytest.fixture
def google(world, monkeypatch):
    """A sign-in service, and the calendar server taking its passes instead of a password."""
    service = SignInService()
    service.good = {"pass-1", "pass-2"}

    def passes(_method, _path, environ):
        kind, _space, given = environ["HTTP_AUTHORIZATION"].partition(" ")
        if kind == "Basic":
            return None  # the other device
        if kind != "Bearer" or given not in service.good:
            return "401 Unauthorized", [("WWW-Authenticate", "Bearer")], b""
        environ["HTTP_AUTHORIZATION"] = "Basic " + base64.b64encode(f"{USER}:{PASSWORD}".encode()).decode()
        return None

    world.hook = passes
    at = replace(service.at, address=world.address + "{user}/")
    monkeypatch.setitem(oauth.PROVIDERS, "google", lambda: at)
    service.who = USER_ADDRESS
    give = service.give
    service.give = lambda form: (lambda s, b: (s, b | {"id_token": identity(service.who)}))(*give(form))
    yield service
    service.httpd.shutdown()
    service.httpd.server_close()


USER_ADDRESS = "ana@example.org"


def in_browser(din, service, account=None):
    got = []
    din.accounts.sign_in("google", service.browser(), ("a", "b"), lambda *a: got.append(a), account)
    pump(din.backend, lambda: got)
    return got[0]


def add_google(din, service):
    (address, user, key, found), problem = in_browser(din, service)
    assert problem is None and user == USER_ADDRESS and key == "key-1"
    links = links_of(found)
    for link in links:
        link.id = f"copy-of-{link.name.lower()}"
    account = din.accounts.add("google", "Google", address, user, key, found, links)
    din.settled()
    return account


def test_google_from_signing_in_to_syncing_both_ways(world, make, google):
    world.put("e", ics("e", "Theirs"))
    din = make()
    account = add_google(din, google)
    assert din.titles() == ["Theirs"] and not din.accounts.problems
    din.backend.create(din.backend.calendar("copy-of-work").uid, Event("Mine", NINE, TEN))
    pump(din.backend, lambda: len(world.stored()) == 2)
    # Only the key is kept, in the password store, and nothing of it in Din's files.
    assert make.passwords.kept == {account.id: "key-1"}
    for file in din.folder.rglob("*"):
        if file.is_file():
            assert not any(word in file.read_bytes() for word in (b"key-1", b"pass-1", b"pass-2"))


def test_a_pass_that_ended_early_is_replaced_quietly(world, make, google):
    din = make()
    account = add_google(din, google)
    google.good = {"pass-3"}
    google.answer = (200, {"access_token": "pass-3", "expires_in": 3600, "refresh_token": "key-3"})
    din.sync()
    assert not din.accounts.problems and make.passwords.kept[account.id] == "key-3"


def test_access_taken_back_and_signing_in_again(world, make, google):
    din = make()
    account = add_google(din, google)
    google.good, google.keys = set(), set()
    din.sync()
    assert din.accounts.problems[account.id].kind == "password"
    google.good, google.keys = {"pass-1", "pass-2"}, {"key-1"}
    google.who = "someone.else@example.org"
    assert in_browser(din, google, account)[1].kind == "other"
    assert din.accounts.problems[account.id].kind == "password"  # nothing was changed
    google.who = USER_ADDRESS
    assert in_browser(din, google, account)[1] is None
    din.settled()
    assert not din.accounts.problems


def test_a_new_name_on_the_server_is_shown(world, make):
    din = make()
    account = din.add(world)
    [link] = [link for link in account.used() if link.id == "copy-of-work"]
    cal = din.backend.calendar(link.id)
    old = cal.name
    link.name = f"{old} and home"
    din.backend.update_account(account)
    pump(din.backend, lambda: cal.name == f"{old} and home")


DECEMBER = datetime(2026, 12, 1), datetime(2027, 1, 1)


def month(din):
    """What a month shows, and everything in its events."""
    occs = din.backend.occurrences(*DECEMBER)
    return sorted((o.start, o.end, o.event.title, o.event.location, o.event.notes, o.color) for o in occs)


@pytest.mark.parametrize("service", ["caldav", "google"])
def test_connected_once_then_never_online_again(world, make, google, service):
    """Synced once, then no internet: Din is started, used and closed as ever. Weeks later
    it all goes out."""
    world.put("rich", RICH)
    world.put("e", ics("e", "Theirs"))
    world.put("f", ics("f", "Not for long"))
    world.put("t", ics("t", "Water the plants", kind="VTODO"), "todo")
    din = make()
    add_google(din, google) if service == "google" else din.add(world)
    online = month(din)
    assert len(online) > 15 and din.titles("todo") == ["Water the plants"]
    world.unplug()
    google.httpd.shutdown()  # a new pass can't be had either, and Din keeps none
    google.httpd.server_close()

    for _day in range(2):
        din = make()  # started again
        pump(din.backend, lambda din=din: din.accounts.problems)
        din.settled()
        [problem] = din.accounts.problems.values()
        assert problem.kind == "offline"  # not a wrong password: nobody has to sign in again
        assert month(din) == online and din.titles("todo") == ["Water the plants"]
        copy = din.backend.calendar("copy-of-work")
        assert not copy.error and not copy.readonly

    work = din.backend.calendar("copy-of-work")
    din.backend.create(work.uid, Event("Mine", NINE, TEN))
    occ = lambda title: next(o for o in din.backend.occurrences(*DECEMBER) if o.event.title == title)  # noqa: E731
    pump(din.backend, lambda: "Mine" in din.titles())
    din.edit(occ("Theirs"), title="Changed", location="Café")
    pump(din.backend, lambda: "Changed" in din.titles())
    din.backend.on_worker(din.backend.plan_remove(occ("Not for long"), Scope.ALL))
    pump(din.backend, lambda: "Not for long" not in din.titles())
    din.settled()
    changed, names = month(din), din.titles()
    assert {"Mine", "Changed"} <= set(names)
    din = make()
    pump(din.backend, lambda: din.accounts.problems)
    din.settled()
    assert month(din) == changed and din.titles() == names  # kept, though nobody else has it

    world.plug_in()
    if service == "google":
        google.httpd = type(google.httpd)(google.httpd.server_address, google.httpd.RequestHandlerClass)
        threading.Thread(target=google.httpd.serve_forever, args=(0.02,), daemon=True).start()
    din.sync()
    assert not din.accounts.problems and month(din) == changed
    there = titles(world.stored())
    assert there["e"] == ["Changed"] and "f" not in there and ["Mine"] in there.values()
    assert not any(report.conflicts for report in din.reports)
