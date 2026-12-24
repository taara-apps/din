# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Accounts from signing in to removing them, with the real backend and a real CalDAV
server on this computer. Run via tests/run-eds-tests.sh."""

import os
import stat
from dataclasses import replace
from datetime import datetime

import pytest

if not os.environ.get("DIN_EDS_TEST"):
    pytest.skip("needs a private EDS session: run tests/run-eds-tests.sh", allow_module_level=True)

from test_eds import pump
from test_sync import PASSWORD, USER, World, ics, titles

from din.model import accounts
from din.model.accounts import Accounts, links_of
from din.model.eds import SHARED_PREFIX, AccountCalendar, Backend
from din.model.models import Event, Scope, Task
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
