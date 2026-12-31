# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Keeping a calendar on a server and its copy on this computer the same.

The copy is an ordinary calendar file (localstore.py), and Din reads and changes only that,
so everything works offline and nothing waits for the network. Beside it, a state file has
what each event was like when both sides last agreed: its address and version on the server,
and a fingerprint of the copy's text. A sync compares both sides with that:

    changed here only       -> sent
    changed there only      -> taken
    changed on both sides   -> the server's stays; yours goes to Recently Deleted
    deleted on one side,
      changed on the other  -> the change stays

Nobody has to write down what was changed: undo, imports, restored events and changes made
while Din wasn't running are all found by comparing. What the server says is only believed
when the whole answer was read, and every write names the version it replaces, so whatever
stops a sync halfway, the next one goes on from there."""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urljoin

from gi.repository import ICalGLib as I

from . import caldav, ical
from .caldav import DavError, Server
from .files import atomic_write
from .localstore import MIRROR_PROPERTY, FileClient, plain_tzids, tzids_of

ROUNDS = 3  # someone else may be changing the calendar at this moment
SAVE_S = 2  # while sending many events, how often it's written down which ones were sent
MANY = 10  # the server took away this many events and more than half: keep a copy

KINDS = {"events": I.ComponentKind.VEVENT_COMPONENT, "tasks": I.ComponentKind.VTODO_COMPONENT}


@dataclass
class Known:
    """An event when both sides last agreed."""

    href: str
    etag: str
    base: str  # the fingerprint of the copy


@dataclass
class State:
    path: Path
    mirror: str = ""
    marker: str = ""
    items: dict[str, Known] = field(default_factory=dict)  # by UID
    unusable: dict[str, str] = field(default_factory=dict)  # key -> version: Din can't read it
    refused: dict[str, str] = field(default_factory=dict)  # UID -> the fingerprint not accepted
    _written: str | None = field(default=None, repr=False)  # the file's text
    _saved_at: float = field(default=0.0, repr=False)

    @classmethod
    def load(cls, path: Path) -> State:
        try:
            text = path.read_text("utf-8")
            data = json.loads(text)
            return cls(
                path,
                str(data["mirror"]),
                str(data["marker"]),
                {str(uid): Known(*map(str, known)) for uid, known in data["items"].items()},
                {str(k): str(v) for k, v in data["unusable"].items()},
                {str(k): str(v) for k, v in data["refused"].items()},
                text,
            )
        except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError):
            return cls(path)  # both sides are compared from scratch: slower, nothing is lost

    def save(self) -> None:
        data = {
            "mirror": self.mirror,
            "marker": self.marker,
            "items": {uid: [k.href, k.etag, k.base] for uid, k in self.items.items()},
            "unusable": self.unusable,
            "refused": self.refused,
        }
        text = json.dumps(data, ensure_ascii=False)
        if text != self._written or not self.path.exists():  # most syncs find nothing new
            atomic_write(self.path, text, sync=False)
            self._written = text
        self._saved_at = time.monotonic()

    def save_soon(self) -> None:
        """After each event that was sent: the whole state is written, so not hundreds of
        times when hundreds are sent. run() saves at the end. What the last seconds before a
        crash sent is found by comparing, and is the same on both sides."""
        if time.monotonic() - self._saved_at >= SAVE_S:
            self.save()


@dataclass
class Result:
    sent: int = 0
    taken: int = 0
    removed: int = 0
    conflicts: int = 0  # yours are in Recently Deleted
    refused: list[str] = field(default_factory=list)  # titles the server didn't accept


# -- the copy: all of this runs on the worker that writes calendar files -------------


def _again(text: str) -> str:
    """As it reads after being written and read once more."""
    comp = I.Component.new_from_string(text)
    return comp.as_ical_string() if comp else text


def _print_of(texts: list[str]) -> str:
    return hashlib.sha256("\n".join(sorted(texts)).encode()).hexdigest()


def fingerprints(comps: list[I.Component]) -> tuple[str, Callable[[], str]]:
    """Of an event as it's in memory, and as it will be when the file is read again."""
    texts = [comp.as_ical_string() for comp in comps]
    return _print_of(texts), lambda: _print_of([_again(text) for text in texts])


def parse_object(text: str, kind: str) -> tuple[str, list[I.Component], list[I.Component]]:
    """One event as the server has it: UID, the event with its changed occurrences, and
    time zones. Raises ValueError if it isn't exactly one."""
    if max(map(len, text.split("\n"))) > ical.MAX_LINE:
        raise ValueError("A line is too long")
    try:
        root = I.Component.new_from_string(text)
    except TypeError:
        root = None
    if root is None or root.isa() != I.ComponentKind.VCALENDAR_COMPONENT:
        raise ValueError("Not iCalendar")
    comps = [comp.clone() for comp in ical.children(root, KINDS[kind])]
    uids = {comp.get_uid() for comp in comps}
    if len(uids) != 1 or None in uids or "" in uids:
        raise ValueError("Not one event")
    rids = [ical.rid_string(comp.get_recurrenceid()) for comp in comps]
    if len(set(rids)) != len(rids):
        raise ValueError("The same occurrence twice")
    for comp in comps:
        ical.drop_empty_errors(comp)
        plain_tzids(comp)
    return uids.pop(), comps, [z.clone() for z in ical.children(root, I.ComponentKind.VTIMEZONE_COMPONENT)]


class Mirror:
    """The copy of one calendar on this computer."""

    def __init__(self, client: FileClient, kind: str, keep: Callable[[list[I.Component]], None]):
        """keep: puts the person's version of an event in Recently Deleted (and on the disk)."""
        self.client, self.kind, self._keep = client, kind, keep

    def id(self) -> str:
        """The copy's own mark. A copy that had to be made anew has another one, so its
        empty file can't be mistaken for one whose events were all deleted."""
        with self.client.batch():  # raises if the file can't be read
            prop = ical.x_property(self.client.file.root, MIRROR_PROPERTY)
            if prop is None:
                self.client.set_mark(MIRROR_PROPERTY, str(uuid.uuid4()))
                prop = ical.x_property(self.client.file.root, MIRROR_PROPERTY)
            return prop.get_value_as_string()

    def compare(self, bases: dict[str, str]) -> dict[str, str]:
        """Every event's fingerprint: the one in bases if it's still like that."""
        with self.client.batch():
            out = {}
            for uid in self.client.uids():
                now, later = fingerprints(self.client.get_objects_for_uid_sync(uid)[1])
                base = bases.get(uid)
                out[uid] = base if base is not None and (now == base or later() == base) else now
            return out

    def _is(self, uid: str, expected: str | None) -> bool:
        comps = self.client.get_objects_for_uid_sync(uid)[1]
        if not comps or expected is None:
            return not comps and expected is None
        now, later = fingerprints(comps)
        return now == expected or later() == expected

    def title(self, uid: str) -> str:
        comps = self.client.get_objects_for_uid_sync(uid)[1]
        return (comps[0].get_summary() if comps else None) or ""

    def text(self, uid: str) -> tuple[str, str] | None:
        """What to send for an event, and its fingerprint."""
        with self.client.batch():
            comps = self.client.get_objects_for_uid_sync(uid)[1]
            if not comps:
                return None
            zones = [self.client.zone(tzid) for comp in comps for tzid in sorted(tzids_of(comp))]
            comps.sort(key=lambda comp: not comp.get_recurrenceid().is_null_time())
            root = I.Component.new_from_string(ical.calendar_text(comps, [z for z in zones if z]))
            ical.drop_empty_errors(root)
            plain_tzids(root)
            return root.as_ical_string(), fingerprints(comps)[0]

    def apply(self, changes: list[Change]) -> dict[str, str | None]:
        """Take the server's versions, except of events that were changed here meanwhile.
        Returns the fingerprint of each one taken (None: removed)."""
        done: dict[str, str | None] = {}
        with self.client.batch():
            ready = [c for c in changes if self._is(c.uid, c.expected)]
            yours = [self.client.get_objects_for_uid_sync(c.uid)[1] for c in ready if c.keep_yours]
            if yours:
                self._keep([comps for comps in yours if comps])
            for change in ready:
                comps, zones = change.comps(self.kind)
                self.client.replace(change.uid, comps, zones)
                done[change.uid] = fingerprints(comps)[0] if comps else None
        return done

    def back_up(self, folder: Path) -> None:
        folder.mkdir(parents=True, exist_ok=True)
        atomic_write(
            folder / f"{self.client.file.id}-{uuid.uuid4().hex[:8]}.ics",
            self.client.file.root.as_ical_string(),
        )


@dataclass
class Change:
    uid: str
    expected: str | None  # the copy's fingerprint, to be changed only if it's still this
    text: str | None  # the server's version, None: gone
    href: str = ""
    etag: str = ""
    keep_yours: bool = False

    def comps(self, kind: str) -> tuple[list[I.Component], list[I.Component]]:
        if self.text is None:
            return [], []
        _uid, comps, zones = parse_object(self.text, kind)
        return comps, zones


# -- the sync: on the sync thread ----------------------------------------------------


class Sync:
    def __init__(
        self,
        server: Server,
        url: str,
        mirror: Mirror,
        state: State,
        on_worker: Callable[[Callable], object],
        removed_folder: Path,
        readonly: bool = False,
    ):
        """on_worker: runs a function on the worker that writes calendar files, waits for
        it and returns what it returned."""
        self.server, self.url, self.mirror, self.state = server, url, mirror, state
        self._on_worker = on_worker
        self._removed_folder = removed_folder
        self._readonly = readonly
        self.result = Result()
        self.refused_new: set[str] = set()  # UIDs the server didn't take as new events

    def run(self) -> Result:
        """Raises DavError, or GLib.Error if the copy can't be written. What was done until
        then stays done."""
        mark = self._on_worker(self.mirror.id)
        if self.state.mirror != mark:
            self.state = State(self.state.path, mark)
        try:
            for _n in range(ROUNDS):
                if not self._round():
                    break
        finally:
            self.state.save()
        return self.result

    def try_again(self) -> None:
        """Send the refused new events once more. An event moved between two calendars of
        an account can only be added to one once it's gone from the other: many servers
        don't take the same UID twice."""
        for uid in self.refused_new:
            self.state.refused.pop(uid, None)
        self.refused_new = set()
        self.result.refused = []
        self.run()

    def _round(self) -> bool:
        """One comparison of both sides. True: something was in the way, compare again."""
        state = self.state
        bases = {uid: known.base for uid, known in state.items.items()}
        local: dict[str, str] = self._on_worker(lambda: self.mirror.compare(bases))
        marker = self.server.marker(self.url)
        edits = {uid for uid, now in local.items() if now != bases.get(uid) and state.refused.get(uid) != now}
        deleted = {uid for uid in bases if uid not in local}
        if marker and marker == state.marker and not edits and not deleted:
            return False
        remote = self._listing()

        # What's new or changed on the server.
        at = {caldav.key(known.href): uid for uid, known in state.items.items()}
        wanted = {
            k: href
            for k, (href, etag) in remote.items()
            if state.unusable.get(k) != etag and (k not in at or state.items[at[k]].etag != etag)
        }
        state.unusable = {k: etag for k, etag in state.unusable.items() if k in remote}
        theirs, missed = self._fetch(wanted, at, remote)
        gone = {uid for uid, known in state.items.items() if caldav.key(known.href) not in remote} - set(
            theirs
        )

        again = missed
        changes = []
        for uid, change in theirs.items():
            now = local.get(uid)
            if now is not None and now != bases.get(uid):  # changed here as well
                change.keep_yours = True
            change.expected = now
            changes.append(change)
        for uid in gone:
            if uid in local and local[uid] == bases[uid]:
                changes.append(Change(uid, bases[uid], None))
        again |= self._take(changes, local)
        for uid in gone & deleted:
            del state.items[uid]

        if not self._readonly:
            for uid in sorted(deleted - set(theirs) - gone):
                again |= self._delete(uid)
            for uid in sorted(edits - set(theirs)):
                again |= self._send(uid, new=uid not in state.items or uid in gone)
        if not again:
            state.marker = marker
        return again

    def _listing(self) -> dict[str, tuple[str, str]]:
        remote = self.server.etags(self.url, self.mirror.kind)
        if not remote and self.state.items:  # everything gone? ask once more before believing it
            remote = self.server.etags(self.url, self.mirror.kind)
        return remote

    def _fetch(self, wanted: dict[str, str], at: dict[str, str], remote) -> tuple[dict[str, Change], bool]:
        """The server's version of these, by UID; and whether some weren't there after all."""
        out: dict[str, Change] = {}
        got = set()
        for href, etag, text in self.server.texts(self.url, wanted.values()):
            k = caldav.key(href)
            got.add(k)
            try:
                uid, _comps, _zones = parse_object(text, self.mirror.kind)
            except (ValueError, TypeError):
                self.state.unusable[k] = etag
                continue
            before = self.state.items.get(uid)
            elsewhere = before is not None and at.get(k) != uid and caldav.key(before.href) in remote
            if uid in out or elsewhere:  # the same event at two addresses: the first one counts
                self.state.unusable[k] = etag
                continue
            self.state.unusable.pop(k, None)
            out[uid] = Change(uid, None, text, href, etag)
        return out, got != set(wanted)

    def _take(self, changes: list[Change], local: dict[str, str]) -> bool:
        if not changes:
            return False
        for change in changes:  # both sides made the same change, or a sync was cut short
            if change.keep_yours and self._same(change):
                change.keep_yours = False
        going = sum(change.text is None for change in changes)
        if going >= MANY and going * 2 > len(local):
            self._on_worker(lambda: self.mirror.back_up(self._removed_folder))
        done = self._on_worker(lambda: self.mirror.apply(changes))
        for change in changes:
            if change.uid not in done:
                continue
            base = done[change.uid]
            self.state.refused.pop(change.uid, None)
            if base is None:
                self.state.items.pop(change.uid, None)
                self.result.removed += 1
            else:
                self.state.items[change.uid] = Known(change.href, change.etag, base)
                self.result.taken += 1
                self.result.conflicts += change.keep_yours
        self.state.save()
        return len(done) < len(changes)

    def _same(self, change: Change) -> bool:
        def same() -> bool:
            comps, _zones = change.comps(self.mirror.kind)
            stored = self.mirror.client.get_objects_for_uid_sync(change.uid)[1]
            return _meaning(comps) == _meaning(stored)

        return self._on_worker(same)

    def _delete(self, uid: str) -> bool:
        known = self.state.items[uid]
        answer = self.server.delete(known.href, known.etag)
        if answer.status == 412:
            return True  # changed there meanwhile: the next round brings it back
        if answer.status in (403, 405):  # not allowed: it comes back
            del self.state.items[uid]
            self.state.marker = ""
            return True
        if not (200 <= answer.status < 300 or answer.status in (404, 410)):
            raise DavError(caldav.SERVER, f"DELETE answered {answer.status}")
        del self.state.items[uid]
        self.result.sent += 1
        self.state.save_soon()
        return False

    def _send(self, uid: str, new: bool) -> bool:
        out = self._on_worker(lambda: self.mirror.text(uid))
        if out is None:
            return True  # deleted meanwhile
        text, now = out
        known = self.state.items.get(uid)
        href = known.href if known and not new else urljoin(self.url.rstrip("/") + "/", _file_name(uid))
        answer = self.server.put(href, text, known.etag if known and not new else None)
        if answer.status == 412 or (answer.status in (404, 409, 410) and not new):
            return True  # changed or deleted there meanwhile
        if answer.status in (404, 410):
            raise DavError(caldav.ADDRESS, f"PUT answered {answer.status}")
        if 400 <= answer.status < 500 and answer.status not in (408, 423, 425, 429):
            self.state.refused[uid] = now  # not sent again until it's changed
            if new:
                self.refused_new.add(uid)
            self.result.refused.append(self._on_worker(lambda: self.mirror.title(uid)))
            return False
        if not 200 <= answer.status < 300:
            raise DavError(caldav.SERVER, f"PUT answered {answer.status}")
        self.state.refused.pop(uid, None)
        # Without a version, the server may have changed something: the next round reads it.
        etag = answer.etag if answer.etag and not answer.etag.startswith("W/") else ""
        self.state.items[uid] = Known(answer.url, etag, now)
        self.result.sent += 1
        self.state.save_soon()
        return not etag


def _file_name(uid: str) -> str:
    plain = re.fullmatch(r"[A-Za-z0-9_-]{8,120}", uid)
    return f"{uid if plain else uuid.uuid5(uuid.NAMESPACE_OID, uid)}.ics"


# Servers write these themselves, so they don't make two versions different.
_THEIRS = re.compile(
    r"^(DTSTAMP|CREATED|LAST-MODIFIED|SEQUENCE|X-RADICALE[^:;]*|X-NC-[^:;]*|X-MOZ-GENERATION)[:;]", re.I
)


def _meaning(comps: list[I.Component]) -> list[list[str]]:
    again = [I.Component.new_from_string(c.as_ical_string()) for c in comps]
    for comp in again:
        ical.drop_empty_errors(comp)
    lines = [c.as_ical_string().replace("\r\n", "\n").replace("\n ", "").split("\n") for c in again]
    return sorted(sorted(line for line in part if line and not _THEIRS.match(line)) for part in lines)


def forget(path: Path) -> None:
    """The calendar isn't synced any more."""
    try:
        os.remove(path)
    except FileNotFoundError:
        pass
