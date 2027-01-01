# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""The person's accounts on calendar servers (iCloud, Nextcloud, any CalDAV server).

Each calendar used from one is an ordinary file in Din's accounts folder, which the
backend shows like any other (eds.AccountCalendar). This keeps the files and the server
the same (sync.py): when Din starts, every few minutes, after a change, and when asked.
Each account syncs on a thread of its own, so a slow server holds up nothing else."""

from __future__ import annotations

import json
import os
import sys
import threading
import time
import traceback
import uuid
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import datetime
from importlib.util import find_spec
from pathlib import Path

import gi

gi.require_version("EDataServer", "1.2")
from gi.repository import EDataServer, Gio, GLib, GObject

from . import ical
from .files import ACCOUNTS_DIR, atomic_write
from .freetimes import Span
from .ical import I

FILE = "accounts.json"
AFTER_CHANGE_S = 2  # a change made in Din is sent this long after the last one
AFTER_NETWORK_S = 5  # the connection has just come up: give it a moment
PASSWORD, OFFLINE = "password", "offline"  # as in caldav.py, which is only loaded to sync
STORAGE, UNKNOWN = "storage", "unknown"

ICLOUD, NEXTCLOUD, CALDAV, GOOGLE = "icloud", "nextcloud", "caldav", "google"
OTHER = "other"  # someone else signed in
ICLOUD_ADDRESS = "https://caldav.icloud.com/"


@dataclass
class Link:
    """A calendar (or task list) on the server, and Din's copy of it if it's used."""

    url: str
    name: str
    color: str
    kind: str  # "events" or "tasks"
    readonly: bool
    id: str = ""  # the copy's file is accounts/<id>.ics; "": not used


@dataclass
class Account:
    id: str
    service: str
    name: str
    address: str
    user: str
    email: str = ""  # the person's address there, for invitations
    synced: float = 0.0  # when everything was last the same on both sides
    links: list[Link] = field(default_factory=list)

    def used(self) -> list[Link]:
        return [link for link in self.links if link.id]


@dataclass
class Problem:
    kind: str  # one of the DavError kinds, STORAGE or UNKNOWN
    detail: str  # for the terminal, never shown as it is
    calendar: str = ""  # only this one


@dataclass
class Report:
    """What a sync did that the person should know."""

    account: str
    conflicts: int = 0
    refused: list[str] = field(default_factory=list)


class AccountStore:
    """accounts.json: everything about the accounts but their passwords."""

    def __init__(self, root: Path):
        self.folder = root / ACCOUNTS_DIR
        self.path = self.folder / FILE

    def load(self) -> list[Account]:
        try:
            data = json.loads(self.path.read_text("utf-8"))
            return [
                Account(**{**one, "links": [Link(**link) for link in one["links"]]})
                for one in data["accounts"]
            ]
        except FileNotFoundError:
            return []
        except (OSError, ValueError, KeyError, TypeError, RecursionError) as e:
            # Never written over: someone may still get something out of it.
            print(f"Din: couldn't read {self.path}: {e}", file=sys.stderr)
            try:
                os.replace(self.path, self.path.with_suffix(".damaged"))
            except OSError:
                pass
            return []

    def save(self, accounts: list[Account]) -> None:
        self.write(self.text(accounts))

    @staticmethod
    def text(accounts: list[Account]) -> str:
        return json.dumps({"accounts": [asdict(a) for a in accounts]}, ensure_ascii=False, indent=2)

    def write(self, text: str) -> None:
        atomic_write(self.path, text)

    def file_of(self, link_id: str) -> Path:
        return self.folder / f"{link_id}.ics"

    def state_of(self, link_id: str) -> Path:
        return self.folder / f"{link_id}.json"


def available() -> bool:
    """Is the package that talks to calendar servers installed?"""
    return find_spec("caldav") is not None


def sign_in_of(service: str):
    """Where the person signs in in the browser (an oauth.Provider), or None: a password."""
    if service != GOOGLE:
        return None
    from . import oauth

    return oauth.provider(service)


class Accounts(GObject.Object):
    """changed: an account was added, removed or synced, or has a problem.
    synced: a sync ended with something to tell (a Report).
    not-stored: an account's password couldn't be put in the password store."""

    __gsignals__ = {
        "changed": (GObject.SignalFlags.RUN_LAST, None, ()),
        "synced": (GObject.SignalFlags.RUN_LAST, None, (object,)),
        "not-stored": (GObject.SignalFlags.RUN_LAST, None, ()),
    }

    def __init__(self, backend, config, trash, passwords=None, agent: str = "Din"):
        super().__init__()
        if passwords is None:
            from .passwords import Passwords

            passwords = Passwords()
        self.backend, self.config, self.trash, self.passwords = backend, config, trash, passwords
        self.agent = agent
        self.problems: dict[str, Problem] = {}  # by account
        self._stops: dict[str, Gio.Cancellable] = {}  # the accounts syncing now
        self._again: set[str] = set()  # changed while syncing
        self._passes: dict[str, object] = {}  # account -> its oauth.Pass
        self._looked: set[str] = set()  # their list of calendars was read since Din started
        self._waiting: dict[str, int] = {}  # account -> the timeout that will sync it
        self._told: dict[str, list[Callable[[], None]]] = {}  # who waits for a sync to end
        self._applying = threading.local()  # set while a sync writes the copies
        self._tried = 0.0
        self._network = Gio.NetworkMonitor.get_default()
        self._handlers = [
            (self._network, self._network.connect("network-changed", lambda *_a: self._on_network())),
            (backend, backend.connect("calendars-changed", lambda *_a: self._on_ready())),
        ]
        backend.on_account_change = self._on_copy_changed
        self._timer = GLib.timeout_add_seconds(60, self._tick)
        self._started = False
        self._on_ready()

    @property
    def all(self) -> list[Account]:
        return self.backend.accounts

    def get(self, account_id: str) -> Account | None:
        return next((a for a in self.all if a.id == account_id), None)

    def close(self) -> None:
        """Din quits. What wasn't sent yet is found and sent when it starts again."""
        for source, handler in self._handlers:
            source.disconnect(handler)
        self._handlers = []
        GLib.source_remove(self._timer)
        for source in self._waiting.values():
            GLib.source_remove(source)
        self._waiting.clear()
        for stop in self._stops.values():
            stop.cancel()
        self.backend.on_account_change = None

    # -- when to sync ---------------------------------------------------------------

    def _on_ready(self) -> None:
        if not self._started and not self.backend.starting:
            self._started = True
            self._sync_all()

    def _tick(self) -> bool:
        minutes = self.config["sync-interval"]
        if self._started and minutes and time.monotonic() - self._tried >= minutes * 60 - 1:
            self._sync_all()
        return GLib.SOURCE_CONTINUE

    def _on_network(self) -> None:
        if self._started and self._network.get_network_available():
            for account in self.all:
                self._soon(account.id, AFTER_NETWORK_S)

    def _on_copy_changed(self, account_id: str) -> None:
        """On the worker: one of the copies was written."""
        if not getattr(self._applying, "now", False):  # not by the sync itself
            GLib.idle_add(self._soon, account_id, AFTER_CHANGE_S)

    def _soon(self, account_id: str, seconds: int) -> bool:
        if source := self._waiting.pop(account_id, 0):
            GLib.source_remove(source)
        if self._handlers:  # not closed

            def due() -> bool:
                self._waiting.pop(account_id, None)
                self.sync(account_id)
                return GLib.SOURCE_REMOVE

            self._waiting[account_id] = GLib.timeout_add_seconds(seconds, due)
        return GLib.SOURCE_REMOVE

    def _sync_all(self) -> None:
        self._tried = time.monotonic()
        for account in self.all:
            self.sync(account.id)

    def _may(self, account_id: str) -> bool:
        """May it sync without being asked to?"""
        problem = self.problems.get(account_id)
        if problem and problem.kind == PASSWORD:
            return False  # trying a wrong password again and again locks accounts
        return self.config["sync-metered"] or not self._network.get_network_metered()

    def syncing(self, account_id: str) -> bool:
        return account_id in self._stops

    def sync(self, account_id: str, asked: bool = False, done: Callable[[], None] | None = None) -> bool:
        """Sync an account; done() when that's over. False: not now."""
        account = self.get(account_id)
        if account is None or self.config["work-offline"] or not (asked or self._may(account_id)):
            return False
        if done:
            self._told.setdefault(account_id, []).append(done)
        if account_id in self._stops:
            self._again.add(account_id)
            return True
        stop = self._stops[account_id] = Gio.Cancellable()
        look = asked or account_id not in self._looked
        calendars = [
            (link, self.backend.calendar(link.id))
            for link in account.used()
            if self.backend.calendar(link.id) is not None
        ]
        self.emit("changed")
        self._thread(
            lambda: self._work(account, calendars, look, stop),
            lambda out, error: self._over(account, stop, out, error),
        )
        return True

    def sync_now(self, done: Callable[[], None]) -> int:
        """Every account, because the person asked. Returns how many."""
        ids = [a.id for a in self.all]
        waiting = [0]

        def one() -> None:
            waiting[0] -= 1
            if waiting[0] == 0:
                done()

        for account_id in ids:
            waiting[0] += 1
            if not self.sync(account_id, asked=True, done=one):
                waiting[0] -= 1
        return waiting[0]

    @property
    def unsent(self) -> bool:
        """Is there a change to send, or one on its way?"""
        return bool(self._waiting or self._stops)

    def send_now(self) -> None:
        """Din is about to quit: don't wait for more changes."""
        for account_id, source in list(self._waiting.items()):
            GLib.source_remove(source)
            del self._waiting[account_id]
            self.sync(account_id)

    def pause(self) -> None:
        """Work Offline was turned on."""
        for stop in self._stops.values():
            stop.cancel()

    # -- syncing ----------------------------------------------------------------------

    @staticmethod
    def _thread(work: Callable[[], object], done: Callable[[object, Exception | None], None]) -> None:
        def run() -> None:
            try:
                out, error = work(), None
            except Exception as e:  # told to done, which knows what to do with it
                out, error = None, e
            GLib.idle_add(lambda: done(out, error) and False)

        # A daemon: quitting never waits for a server that doesn't answer.
        threading.Thread(target=run, name="din-sync", daemon=True).start()

    def _on_worker(self, op: Callable) -> object:
        def applying():
            self._applying.now = True
            try:
                return op()
            finally:
                self._applying.now = False

        return self.backend.on_worker(applying)

    def _server(self, account: Account, stop: Gio.Cancellable):
        from .caldav import DavError, Server

        password = self.passwords.get(account.id)
        if password is None:
            raise DavError(PASSWORD, "No password is stored")
        at = sign_in_of(account.service)
        if at is not None:
            password = self._access(account, at, password)
        return Server(account.address, account.user, password, self.agent, stop, at is not None)

    def _access(self, account: Account, at, key: str) -> str:
        """The pass that's used in place of a password; a new one if it has ended."""
        from . import oauth

        have = self._passes.get(account.id)
        if have is None or have.ends <= oauth.now():
            have = self._passes[account.id] = oauth.renew(at, key, self.agent)
            if have.key != key:  # some services change the key each time
                self.passwords.set(account.id, have.key, f"Din: {account.name}")
        return have.access

    def _work(self, account: Account, calendars, look: bool, stop: Gio.Cancellable):
        """On a thread: (what the server has, the report, a problem with one calendar)."""
        return self._signed_in(account, lambda: self._sync(account, calendars, look, stop))

    def _signed_in(self, account: Account, work: Callable[[], object]) -> object:
        """On a thread: work that needs the server, once more if only its pass had ended."""
        had = self._passes.get(account.id)
        try:
            return work()
        except Exception as e:
            if had is None or getattr(e, "kind", "") != PASSWORD:
                raise
        # A pass from before can end early. With a new one, it's known whether the person
        # really has to sign in again.
        if self._passes.get(account.id) is had:
            self._passes.pop(account.id, None)
        return work()

    def _sync(self, account: Account, calendars, look: bool, stop: Gio.Cancellable):
        from . import sync
        from .caldav import ADDRESS, SERVER, DavError

        server = self._server(account, stop)
        try:
            found = server.find() if look else None
            report, problem = Report(account.id), None
            jobs = []
            for link, cal in calendars:
                if cal.client is None or cal.error:
                    continue
                mirror = sync.Mirror(cal.client, cal.kind, self._keeper(cal))
                job = sync.Sync(
                    server,
                    link.url,
                    mirror,
                    sync.State.load(self.backend.account_store.state_of(link.id)),
                    self._on_worker,
                    self.backend.local.backups / "removed",
                    cal.readonly,
                )
                jobs.append(job)
                try:
                    job.run()
                except DavError as e:
                    if e.kind not in (ADDRESS, SERVER):
                        raise
                    problem = Problem(e.kind, str(e), link.name)  # the others may still work
            if len(jobs) > 1:
                for job in jobs:
                    if job.refused_new:  # it may only now be gone from another calendar
                        job.try_again()
            for job in jobs:
                report.conflicts += job.result.conflicts
                report.refused += job.result.refused
            return found, report, problem
        finally:
            server.close()

    def _keeper(self, cal):
        """Puts the person's versions of events in Recently Deleted. On the worker."""

        def keep(events) -> None:
            self.trash.add([self.backend.deleted_entry(cal, comps) for comps in events])
            self.trash.save()

        return keep

    def _over(self, account: Account, stop: Gio.Cancellable, out, error: Exception | None) -> None:
        if self._stops.get(account.id) is stop:
            del self._stops[account.id]
        told = self._told.pop(account.id, [])
        if self.get(account.id) is None or stop.is_cancelled():
            # The account was removed, or this sync was stopped: maybe to start another.
            if account.id in self._again:
                self._again.discard(account.id)
                self._soon(account.id, 1)
            self.emit("changed")
            for done in told:
                done()
            return
        if error is not None:
            self._passes.pop(account.id, None)
            self.problems[account.id] = _problem(error)
            print(f"Din: {account.name} didn't sync: {self.problems[account.id].detail}", file=sys.stderr)
        else:
            found, report, problem = out
            if found is not None:
                self._looked.add(account.id)
                self._refresh_links(account, found)
            if problem:
                self.problems[account.id] = problem
                print(f"Din: {problem.calendar} didn't sync: {problem.detail}", file=sys.stderr)
            else:
                self.problems.pop(account.id, None)
                account.synced = time.time()
            self._save()
            if report.conflicts or report.refused:
                self.emit("synced", report)
        self.emit("changed")
        again = account.id in self._again
        self._again.discard(account.id)
        if again and error is None:
            self._soon(account.id, 1)
        for done in told:
            done()

    def _refresh_links(self, account: Account, found) -> None:
        """The server's list of calendars: new ones, and other names or rights."""
        account.email = found.email or account.email
        known = {(link.url, link.kind): link for link in account.links}
        fresh = links_of(found, known)
        # One that's used stays, even if the server doesn't name it any more.
        account.links = fresh + [link for link in account.used() if link not in fresh]
        self.backend.update_account(account)

    def _save(self) -> None:
        text = self.backend.account_store.text(self.all)

        def saved(_result, error: GLib.Error | None) -> None:
            if error:
                print(f"Din: couldn't save the accounts: {error.message}", file=sys.stderr)

        self.backend.run(lambda: self.backend.account_store.write(text), saved)

    # -- when others are busy -----------------------------------------------------------

    def busy_times(
        self,
        cal,
        who: list[str],
        start: datetime,
        end: datetime,
        uid: str | None,
        done: Callable[[dict[str, list[Span]] | None, Problem | None], None],
    ) -> Gio.Cancellable:
        """Ask the account of a calendar when these people are busy: done({address in small
        letters: times}, None), without those it doesn't know about, or done(None, Problem).
        uid: an event that doesn't count. Cancel what it returns to stop: done isn't called."""
        stop = Gio.Cancellable()

        def over(found, error: Exception | None) -> None:
            if not stop.is_cancelled():
                done(found, _problem(error) if error else None)

        account = next((a for a in self.all if any(link.id == cal.uid for link in a.used())), None)
        if account is None:
            self._busy_in_gnome(cal, who, start, end, stop, over)
            return stop

        def ask():
            server = self._server(account, stop)
            try:
                return server.busy_times(cal.email, who, start, end, uid)
            finally:
                server.close()

        self._thread(lambda: self._signed_in(account, ask), over)
        return stop

    @staticmethod
    def _busy_in_gnome(cal, who, start, end, stop: Gio.Cancellable, over) -> None:
        """An account of GNOME's: its calendar service asks (Microsoft 365 and Exchange too)."""

        def came(client, result) -> None:
            found: dict[str, list[Span]] = {}
            unread = set()
            try:
                for comp in client.get_free_busy_finish(result)[1]:
                    try:
                        person, spans = ical.busy_times(comp.get_icalcomponent())
                    except ValueError:
                        whose = comp.get_icalcomponent().get_first_property(I.PropertyKind.ATTENDEE_PROPERTY)
                        unread.add(ical.email_of(whose.get_attendee()).casefold() if whose else "")
                        continue
                    if person:
                        found.setdefault(person, []).extend(spans)
            except GLib.Error as e:
                if not e.matches(EDataServer.client_error_quark(), EDataServer.ClientError.NOT_SUPPORTED):
                    from .caldav import SERVER, DavError

                    over(None, DavError(SERVER, e.message))
                    return
            over({who: spans for who, spans in found.items() if who not in unread}, None)

        cal.client.get_free_busy(int(start.timestamp()), int(end.timestamp()), who, stop, came)

    # -- adding, changing and removing -------------------------------------------------

    def look(
        self, address: str, user: str, password: str, done: Callable[[object, Problem | None], None]
    ) -> Gio.Cancellable:
        """Sign in and find the calendars: done(Found, None), or done(None, Problem). (None
        of it is kept yet.) Cancel what it returns to stop, then done isn't called."""
        stop = Gio.Cancellable()

        def work():
            from .caldav import Server

            server = Server(address, user, password, self.agent, stop)
            try:
                return server.find()
            finally:
                server.close()

        def over(found, error) -> None:
            if not stop.is_cancelled():
                done(found, _problem(error) if error else None)

        self._thread(work, over)
        return stop

    def sign_in(
        self,
        service: str,
        open_page: Callable[[str], None],
        words: tuple[str, str],
        done: Callable[[object, Problem | None], None],
        account: Account | None = None,
    ) -> Gio.Cancellable:
        """As look, but the person signs in in the browser, where open_page shows an address:
        done((address, user, key, found), None). With an account, it's for that one again."""
        stop = Gio.Cancellable()

        def work():
            from . import oauth
            from .caldav import DavError, Server

            at = oauth.provider(service)

            def show(url: str) -> None:
                GLib.idle_add(lambda: None if stop.is_cancelled() else open_page(url))

            new = oauth.sign_in(at, show, words, self.agent, stop, account.user if account else "")
            if account and new.user.lower() != account.user.lower():
                raise DavError(OTHER, "Someone else signed in")
            address = oauth.address(at, new.user)
            server = Server(address, new.user, new.access, self.agent, stop, True)
            try:
                return address, new.user, new.key, server.find()
            finally:
                server.close()

        def over(got, error) -> None:
            if stop.is_cancelled():
                return
            if error or account is None:
                done(got, _problem(error) if error else None)
            else:
                self._keep(account, got[2], lambda: done(got, None))

        self._thread(work, over)
        return stop

    def add(
        self, service: str, name: str, address: str, user: str, password: str, found, links: list[Link]
    ) -> Account:
        """links: from links_of(found); those with an id are used."""
        names = {a.name for a in self.all}
        if name in names:
            name = f"{name} ({user})"
        account = Account(str(uuid.uuid4()), service, name, address, user, found.email, links=links)
        self._looked.add(account.id)

        self.backend.add_account(account)
        self._save()
        self._stops[account.id] = Gio.Cancellable()  # not before the password is there

        def store() -> bool:
            return self.passwords.set(account.id, password, f"Din: {name}")

        def after(ok, _error) -> None:
            self._stops.pop(account.id, None)
            if not ok:
                self.emit("not-stored")
            self._when_open(account.id)

        self._thread(store, after)
        self.emit("changed")
        return account

    def change_password(
        self, account: Account, password: str, done: Callable[[Problem | None], None]
    ) -> Gio.Cancellable:
        """Kept only if the server accepts it."""

        def looked(_found, problem: Problem | None) -> None:
            if problem:
                done(problem)
                return

            self._keep(account, password, lambda: done(None))

        return self.look(account.address, account.user, password, looked)

    def _keep(self, account: Account, password: str, done: Callable[[], None]) -> None:
        """A new password (or key) that works: store it, and sync."""

        def after(ok, _error) -> None:
            if not ok:
                self.emit("not-stored")
            self._passes.pop(account.id, None)
            self.problems.pop(account.id, None)
            self.sync(account.id, asked=True)
            self.emit("changed")
            done()

        self._thread(lambda: self.passwords.set(account.id, password, f"Din: {account.name}"), after)

    def use(self, account: Account, link: Link, on: bool) -> None:
        """Start or stop using one of the server's calendars. Its copy goes to
        backups/removed, so a change that wasn't sent yet isn't lost."""
        if bool(link.id) == on:
            return
        if on:
            link.id = str(uuid.uuid4())
            self.backend.open_link(account, link)
        else:
            if stop := self._stops.get(account.id):  # it may be using the copy: start over
                stop.cancel()
                self._again.add(account.id)
            self.backend.close_link(link)
            link.id = ""
        self._save()
        self.emit("changed")
        if on:
            self._when_open(account.id)

    def _when_open(self, account_id: str) -> None:
        """Sync once the calendars just added are open: the worker does one thing after another."""
        self.backend.run(lambda: None, lambda *_args: self.sync(account_id, asked=True))

    def remove(self, account: Account) -> None:
        """Nothing changes on the server."""
        if stop := self._stops.pop(account.id, None):
            stop.cancel()
        if source := self._waiting.pop(account.id, 0):
            GLib.source_remove(source)
        self._again.discard(account.id)
        self.problems.pop(account.id, None)
        self._passes.pop(account.id, None)
        self.backend.remove_account(account)
        self._save()
        self._thread(lambda: self.passwords.forget(account.id), lambda *_args: None)
        self.emit("changed")


def links_of(found, known: dict[tuple[str, str], Link] | None = None) -> list[Link]:
    """What the server has, as links; the known ones keep their copies."""
    links = []
    for remote in found.calendars:
        for kind in remote.kinds:
            link = (known or {}).get((remote.url, kind))
            if link is None:
                link = Link(remote.url, remote.name, remote.color or "", kind, remote.readonly)
            else:
                link.name, link.readonly = remote.name, remote.readonly
            links.append(link)
    return links


def _problem(error: Exception) -> Problem:
    kind = getattr(error, "kind", None)
    if isinstance(kind, str):
        return Problem(kind, str(error))
    if isinstance(error, GLib.Error):  # one of the copies couldn't be written
        return Problem(STORAGE, error.message)
    if isinstance(error, OSError):
        return Problem(STORAGE, str(error))
    traceback.print_exception(error)  # a bug: let it show
    return Problem(UNKNOWN, str(error) or type(error).__name__)
