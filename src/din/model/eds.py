# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""All of Din's calendars, in one place.

Calendars on this computer are Din's own .ics files (see localstore). Online
accounts (Google, Microsoft 365, Nextcloud, CalDAV/iCloud, set up in GNOME
Settings), subscriptions and task lists come from Evolution Data Server, the
same service GNOME Calendar and the GNOME Shell clock menu use.

The first time it runs, Din copies the calendars Evolution keeps on this
computer into its own files (Evolution's copies are left as they were).

Each calendar keeps a live cache of its components and we expand recurrences
ourselves, handling individually edited instances.
"""

from __future__ import annotations

import difflib
import sys
import threading
import traceback
import uuid
from bisect import bisect_left, bisect_right
from calendar import isleap
from collections import defaultdict
from collections.abc import Callable, Collection, Iterable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager, nullcontext
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
from functools import partial
from pathlib import Path
from urllib.parse import urlsplit

import gi

gi.require_version("EDataServer", "1.2")
gi.require_version("ECal", "2.0")
gi.require_version("ICalGLib", "3.0")
from gi.repository import ECal, Gio, GLib, GObject
from gi.repository import EDataServer as E
from gi.repository import ICalGLib as I

from . import holidays, ical, trash
from .accounts import Account, AccountStore, Link
from .backups import Backups
from .history import name_of
from .localstore import HOLIDAYS_PROPERTY, LocalStore, read_calendar, tzids_of
from .models import DEFAULT_COLOR, Event, Occurrence, Scope, Task, days_covered, overlaps, sort_occurrences
from .tasks import numbered, with_steps
from .templates import as_starts, as_words
from .trash import Deleted

MOD_TYPES = {
    Scope.THIS: ECal.ObjModType.THIS,
    Scope.FUTURE: ECal.ObjModType.THIS_AND_FUTURE,
    Scope.ALL: ECal.ObjModType.ALL,
}
FLAGS = ECal.OperationFlags.NONE
NOT_FOUND = ("e-cal-client-error-quark", int(ECal.ClientError.OBJECT_NOT_FOUND))
TIMES = (
    I.PropertyKind.DTSTART_PROPERTY,
    I.PropertyKind.DTEND_PROPERTY,
    I.PropertyKind.DUE_PROPERTY,
    I.PropertyKind.RECURRENCEID_PROPERTY,
)
CONNECT_TRIES = 4  # more tries for a calendar that was only just added
CONNECT_AGAIN_MS = 250  # before the first of them; twice as long before each next one
CONNECT_WAIT_S = 3  # for an online calendar's server; then the copy on this computer is shown
GATHER_MS = 50  # changes reported this close together are shown at once
SOURCE_CHECK_MS = 100  # how often a changed Evolution calendar is looked at, to see if it stays so
SOURCE_CHECKS = 20  # so many times
SOURCE_WRITES = 50  # and it's written no more often than this
EXPANDED_YEARS = 6  # years of instances kept per repeating event
PREFETCH_SLICE_US = 6000  # idle work in slices this long, so drawing never waits for it
LONG_EVENT = timedelta(days=7)  # events at least this long are checked one by one
FEW_EVENTS = 50  # so many changed at once are changed in the index, more build it again
IMPORT_BATCH = 200  # events sent to the calendar service at once when importing
SUBSCRIPTION_REFRESH_MINUTES = 24 * 60  # subscriptions are refreshed daily
SHARED_PREFIX = "din-"  # Evolution's IDs for Din's own calendars, as GNOME sees them
DISK_SETTLE_MS = 300  # wait for other programs to finish writing a calendar file


EXTENSIONS = {"events": E.SOURCE_EXTENSION_CALENDAR, "tasks": E.SOURCE_EXTENSION_TASK_LIST}
SOURCE_TYPES = {"events": ECal.ClientSourceType.EVENTS, "tasks": ECal.ClientSourceType.TASKS}


@dataclass
class Calendar:
    """A calendar, or a task list (kind "tasks")."""

    source: E.Source
    kind: str = "events"
    client: ECal.Client | None = None
    view: ECal.ClientView | None = None
    loaded: bool = False
    error: str | None = None
    # uid -> {rid key or None -> (component, Event)}
    items: dict = field(default_factory=lambda: defaultdict(dict))
    # Events Din can't read, so doesn't show, but never loses: (uid, rid string) -> component
    unread: dict = field(default_factory=dict)
    # Repeating events' instances, a year at a time: uid -> {year -> Expansion}
    expansions: dict = field(default_factory=dict)
    work: dict = field(default_factory=lambda: defaultdict(float))  # what all of those took, by year
    index: TimeIndex | None = None  # built when needed, dropped when items change
    tasks: list[Task] | None = None  # a task list's, with their steps: the same
    titles: dict[str, tuple[str, Event]] | None = None  # by_title()'s: the same
    texts: list[tuple[str, str]] | None = None  # searchable()'s: the same
    zones: dict = field(default_factory=dict)
    # Events in a time zone of their own that Evolution was asked about: (UID, recurrence id) -> it
    held: dict[tuple[str, str | None], I.Component] = field(default_factory=dict)
    asked: set[str] = field(default_factory=set)  # these time zones
    email: str = ""  # your address in this calendar's account (for invitations), if it has one
    # The Year view's busy days, by year: (the calendar's color, {date: [colors]}). Kept until
    # the calendar changes, or its color (another program can change that).
    busy: dict = field(default_factory=dict)
    # What one repeating event adds to them: uid -> {year -> [(color, dates)]} (_days_of)
    event_days: dict = field(default_factory=dict)

    @property
    def uid(self) -> str:
        return self.source.get_uid()

    @property
    def name(self) -> str:
        return self.source.get_display_name()

    @property
    def _ext(self) -> E.SourceSelectable:
        return self.source.get_extension(EXTENSIONS[self.kind])

    @property
    def color(self) -> str:
        return self._ext.get_color() or DEFAULT_COLOR

    @property
    def visible(self) -> bool:
        return self._ext.get_selected()

    @property
    def backend_name(self) -> str:
        return self._ext.get_backend_name() or ""

    @property
    def readonly(self) -> bool:
        return self.client is None or self.client.is_readonly()

    @property
    def removable(self) -> bool:
        return self.source.get_removable()

    @property
    def account(self) -> str:
        """Name of the account (collection) this calendar belongs to."""
        return self._account_name

    @property
    def is_account(self) -> bool:
        """From an online account (Google, Nextcloud…), not a subscription or this computer."""
        return self._is_account

    @property
    def events(self) -> int:
        """How many events it holds (a repeating event counts once)."""
        return len(self.items)

    _account_name: str = ""
    _is_account: bool = False

    def time_index(self) -> TimeIndex:
        if self.index is None:
            self.index = TimeIndex.of(self.items)
        return self.index

    def components(self, uid: str | None = None) -> list[I.Component]:
        """Everything stored (for one event), the ones Din can't read too, series first."""
        groups = self.items.values() if uid is None else [self.items.get(uid, {})]
        comps = [comp for group in groups for comp, _item in group.values()]
        comps += [comp for (of, _rid), comp in self.unread.items() if uid in (None, of)]
        return sorted(comps, key=lambda comp: not comp.get_recurrenceid().is_null_time())

    def event_changed(self, uid: str) -> None:
        """Forget what was worked out from one event."""
        years = self.expansions.pop(uid, {})
        for year in list(years):
            self.forget_year(years, year)
        self.event_days.pop(uid, None)

    def forget_year(self, years: dict, year: int) -> None:
        """Of one event's expansions."""
        self.work[year] -= years.pop(year).work

    def items_changed(self) -> None:
        """Forget what was worked out from all the items together."""
        self.index = self.tasks = self.titles = self.texts = None
        self.busy.clear()

    @contextmanager
    def changing(self, uids: set[str]) -> Iterator[None]:
        """Around changing the items of these events. A few are changed in the index too, not
        built again from thousands; and the busy days stay if no event is on another day."""
        index = self.index if len(uids) <= FEW_EVENTS else None
        places, before, busy = {}, {}, dict(self.busy)
        if index is not None:
            before = {uid: _day_and_color(self.items.get(uid)) for uid in uids}
            places = {uid: index.take(self.items[uid]) for uid in uids if uid in self.items}
        self.items_changed()
        for uid in uids:
            self.event_changed(uid)
        yield
        if index is None or None in places.values():
            return
        for uid in [*reversed(places), *(uids - places.keys())]:  # as they were taken, the other way round
            if group := self.items.get(uid):
                index.put(group, places.get(uid))
        self.index = index
        years: set[int] = set()
        for uid in uids:
            after = _day_and_color(self.items.get(uid))
            if after != before[uid]:
                for at in (before[uid], after):
                    if at is REPEATS:
                        return
                    if at is not None:
                        years.update(range(at[0].year, at[1].year + 1))
            elif after is REPEATS:
                return
        self.busy.update((year, days) for year, days in busy.items() if year not in years)

    def clear(self) -> None:
        """Forget everything in it, to read it again."""
        for kept in (self.items, self.unread, self.expansions, self.event_days, self.work):
            kept.clear()
        self.items_changed()

    def by_title(self) -> dict[str, tuple[str, Event]]:
        """Each title, folded -> (its words, the latest event that has it)."""
        if self.titles is None:
            self.titles = {}
            for group in self.items.values():
                for _comp, ev in group.values():
                    known = self.titles.get(title := ev.title.casefold())
                    if known is None:
                        self.titles[title] = as_words(ev.title), ev
                    elif ev.start > known[1].start:
                        self.titles[title] = known[0], ev
        return self.titles

    def searchable(self) -> list[tuple[str, str]]:
        """The folded text of every event, with its uid. Days of a series that were
        changed have their own."""
        if self.texts is None:
            self.texts = [
                (f"{ev.title}\n{ev.location}\n{ev.notes}".casefold(), uid)
                for uid, group in self.items.items()
                for _comp, ev in group.values()
            ]
        return self.texts

    def with_steps(self) -> list[Task]:
        """The same objects until something changes: the agenda builds only what's new."""
        if self.tasks is None:
            self.tasks = with_steps([group[None][1] for group in self.items.values() if None in group])
        return self.tasks

    def resolve_zone(self, tzid: str) -> I.Timezone | None:
        if tzid in self.zones:
            return self.zones[tzid]
        zone = ical.builtin_zone(tzid)
        if zone is None and self.client is not None:
            try:
                zone = self.client.get_timezone_sync(tzid, None)[1]
            except GLib.Error:
                zone = None
        self.zones[tzid] = zone
        return zone


def _read_tzids(comp: I.Component) -> set[str]:
    """The time zones needed to show an event. Quick, as every event is asked at startup."""
    if comp.get_first_property(I.PropertyKind.RRULE_PROPERTY) or comp.get_first_property(
        I.PropertyKind.RDATE_PROPERTY
    ):
        return tzids_of(comp)  # its skipped and extra dates have some too
    out = set()
    for kind in TIMES:
        if (prop := comp.get_first_property(kind)) is not None:
            param = prop.get_first_parameter(I.ParameterKind.TZID_PARAMETER)
            if param is not None and (tzid := param.get_tzid()):
                out.add(tzid)
    return out


@dataclass
class LocalCalendar(Calendar):
    """One of Din's own calendars: an .ics file in Din's data folder. Its name and
    color are stored in the file; whether it's shown, in Din's state file."""

    source: E.Source | None = None
    path: Path | None = None
    details: dict = field(default_factory=dict)  # name, color, visible
    setting: int = 0  # changes of its name or color that aren't in the file yet

    @property
    def uid(self) -> str:
        return self.path.stem

    @property
    def name(self) -> str:
        return self.details.get("name") or self.path.stem

    @property
    def color(self) -> str:
        return self.details.get("color") or DEFAULT_COLOR

    @property
    def visible(self) -> bool:
        return self.details.get("visible", True)

    @property
    def backend_name(self) -> str:
        return "holidays" if self.details.get("holidays") else "local"

    @property
    def removable(self) -> bool:
        return True

    @property
    def account(self) -> str:
        return ""


@dataclass
class AccountCalendar(LocalCalendar):
    """The copy of a calendar on a server, in an account of Din's own (accounts.py)."""

    _is_account: bool = True

    @property
    def backend_name(self) -> str:
        return "caldav"

    @property
    def removable(self) -> bool:
        return False  # it's turned off in its account

    @property
    def account(self) -> str:
        return self._account_name


@dataclass
class ImportPlan:
    """An import, ready to run (call it; it returns how many events it read),
    with what undoing it needs: the events it adds, and the ones it replaces
    as they were before."""

    op: Callable[[ImportPlan], int]
    snapshots: list  # Backend.snapshot()s: empty for added events, the old version for replaced ones
    replaced: int
    total: int = 0  # events (and edited occurrences) in the file
    # Set from the UI: called on the worker as (done, total) after each batch.
    progress: Callable[[int, int], None] | None = None
    stop: threading.Event = field(default_factory=threading.Event)  # set to stop after this batch

    def __call__(self) -> int:
        return self.op(self)


@dataclass
class Expansion:
    """A repeating event's instances in one year, sorted by start."""

    starts: list[datetime]
    # (start, end, recurrence id (see ical.small_rids), its time_key): the key is worked out once here, not
    # each time a view asks (it's what edited occurrences are matched by)
    instances: list[tuple[datetime, datetime, I.Time | tuple, int]]
    longest: timedelta  # the longest instance
    work: float = 0.0  # what it took (see MOST_WORK)

    @classmethod
    def of_year(cls, comp: I.Component, year: int, resolve, before: float = 0.0) -> Expansion:
        """before: what the calendar's other repeating events took for this year. One with far too
        many of them (no real one has) would stop everything, so then only the first instance of
        an event is shown, as with a rule that never ends."""
        work = 0.0

        def allow(steps: float, found: float) -> bool:
            nonlocal work
            this = steps + FOUND_WORK * found
            most = MOST_WORK if found > OFTEN or steps > OFTEN * 50 else MOST_WORK * 3
            if before and before + this > most:
                return False
            work = this
            return True

        # A day more on each side, so instances right at the year's edges aren't missed.
        first, last = datetime(year, 1, 1) - timedelta(days=1), datetime(year + 1, 1, 2)
        try:
            found = sorted(ical.instances(comp, first, last, resolve, allow), key=lambda inst: inst[0])
            instances = ical.small_rids(comp, found)
        except Exception as e:  # one event Din can't work out mustn't take the others with it
            _report_bad(comp, e)
            instances = []
        longest = max((e - s for s, e, _rid, _key in instances), default=timedelta(0))
        return cls([inst[0] for inst in instances], instances, longest, work)

    def overlapping(self, start: datetime, end: datetime):
        # Only instances starting within longest before start can reach into the range.
        first = bisect_left(self.starts, start - self.longest)
        last = bisect_left(self.starts, end, first)
        return [inst for inst in self.instances[first:last] if overlaps(inst[0], inst[1], start, end)]


@dataclass
class Parsed:
    """Components read into events (or tasks), ready to be shown. Reading many takes a
    while, so for Din's own files it's done on the worker."""

    zone: str  # the local zone their times are in
    entries: list[tuple]  # (uid, rid key or None, component, Event or Task)
    unread: list[I.Component] = field(default_factory=list)


# How much working out one calendar's repeating events may take for a year, in steps (some 4 µs): two
# seconds for those that are there several times a day, and three times that for all others.
MOST_WORK = 500_000
FOUND_WORK = 6  # an instance that's shown takes as long as this many that are passed over
OFTEN = 400  # instances a year

REPEATS = "repeats"  # or has changed occurrences: its days aren't one start and end


def _one_off(group: dict) -> Event | None:
    """The event, if it's a single one."""
    master = group.get(None)
    return master[1] if len(group) == 1 and master and not master[1].repeats else None


def _day_and_color(group: dict | None) -> tuple[datetime, datetime, str | None] | str | None:
    """What the busy days show of an event."""
    if not group:
        return None
    ev = _one_off(group)
    return REPEATS if ev is None else (ev.start, ev.end, ev.color)


@dataclass
class TimeIndex:
    """A calendar's one-off events sorted by start, to find a range's events quickly."""

    starts: list[datetime]
    events: list[Event]  # one-off events shorter than LONG_EVENT, by start
    long: list[Event]  # longer one-off events
    groups: list[dict]  # everything else: repeating events and edited instances

    @classmethod
    def of(cls, items: dict) -> TimeIndex:
        events, long, groups = [], [], []
        for group in items.values():
            if ev := _one_off(group):
                (long if ev.end - ev.start >= LONG_EVENT else events).append(ev)
            else:
                groups.append(group)
        events.sort(key=lambda ev: ev.start)
        return cls([ev.start for ev in events], events, long, groups)

    def take(self, group: dict) -> tuple[list, int] | None:
        """Take an event out: where it was, or None if it isn't here (then the index can't be kept)."""
        ev = _one_off(group)
        if ev is None:
            kept, item, first = self.groups, group, 0
        elif ev.end - ev.start >= LONG_EVENT:
            kept, item, first = self.long, ev, 0
        else:
            kept, item, first = self.events, ev, bisect_left(self.starts, ev.start)
        for i in range(first, len(kept)):
            if kept[i] is item:
                del kept[i]
                if kept is self.events:
                    del self.starts[i]
                return kept, i
            if kept is self.events and self.starts[i] != ev.start:
                break
        return None

    def put(self, group: dict, place: tuple[list, int] | None = None) -> None:
        """place: where it was before it changed, to keep the order of what's at the same time."""
        ev = _one_off(group)
        long = ev is not None and ev.end - ev.start >= LONG_EVENT
        kept, item = (self.groups, group) if ev is None else (self.long if long else self.events, ev)
        was = place[1] if place and place[0] is kept else None
        if kept is not self.events:
            kept.insert(len(kept) if was is None else was, item)
            return
        first, last = bisect_left(self.starts, ev.start), bisect_right(self.starts, ev.start)
        i = was if was is not None and first <= was <= last else last
        self.events.insert(i, ev)
        self.starts.insert(i, ev.start)

    def events_in(self, start: datetime, end: datetime):
        first = bisect_left(self.starts, start - LONG_EVENT)
        last = bisect_left(self.starts, end)
        for ev in self.events[first:last]:
            if overlaps(ev.start, ev.end, start, end):
                yield ev
        for ev in self.long:
            if overlaps(ev.start, ev.end, start, end):
                yield ev


class Backend(GObject.Object):
    """All enabled calendars. Emits "changed" when events or calendars change."""

    __gsignals__ = {
        "changed": (GObject.SignalFlags.RUN_LAST, None, ()),
        "calendars-changed": (GObject.SignalFlags.RUN_LAST, None, ()),
    }

    def __init__(self, local_root: Path | None = None, share: bool = False, ask: bool = False):
        """local_root: Din's data folder (tests use a temporary one). share: show Din's
        own calendars in GNOME Calendar and the top bar too (see set_sharing). ask: on the
        very first start, wait for begin() before copying calendars from Evolution."""
        super().__init__()
        self._share = share
        self._being_shared: set[str] = set()  # being registered with Evolution right now
        self._source_changes: dict[str, dict] = {}  # by UID: settings changed just now
        # Evolution's list of calendars, connected in the background (see _on_registry).
        self.registry: E.SourceRegistry | None = None
        self._registry_settled = False  # connected, or failed (then only Din's own calendars)
        self._waiting_sources: list[E.Source] = []  # added before the registry was there
        self.local = LocalStore(local_root)
        # The very first start: the welcome page asks what to begin with.
        self.asking = ask and not self.local.state_path.exists() and not self.local.paths()
        self.backups = Backups(self.local.calendars, self.local.backups)
        self.account_store = AccountStore(self.local.root)
        self.accounts: list[Account] = []  # Din's own, on calendar servers (accounts.py)
        # Called on the worker with an account's ID when one of its copies was written.
        self.on_account_change: Callable[[str], None] | None = None
        self.calendars: dict[str, Calendar] = {}
        self.task_lists: dict[str, Calendar] = {}
        self._changed_timer = 0  # until "changed" is emitted
        self._file_changed = False  # it's (also) about one of Din's own files
        self._reporting: set[str] = set()  # the calendars it's about
        self.reported: set[str] = set()  # those the last "changed" was about
        self._disk_changes: set[str] = set()  # calendar files to read again
        self._expansion_zone = ical.local_tzid()  # expansions are in this time zone
        self._prefetching = 0  # the idle source working out repeating events ahead
        # One worker keeps writes in order. It also reads Din's own files, so file
        # work never blocks the window.
        self._worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="din-eds")
        # On the worker, in a batch: what's to be taken out of Evolution's calendars (_take_out).
        self._leaving: list[tuple] | None = None
        self._pending = 0
        self._local_ready = False  # Din's own calendars are read (Evolution's wait for that)
        self._migrating: set[str] = set()  # Evolution calendars being copied into Din's files
        E.SourceRegistry.new(None, self._on_registry)
        self.run(self._read_local, self._on_local_read)

    def _on_registry(self, _source, result) -> None:
        try:
            self.registry = E.SourceRegistry.new_finish(result)
        except GLib.Error as e:
            # No Evolution Data Server: Din's own calendars still work.
            print(f"Din: no online calendars ({e.message})", file=sys.stderr)
        self._registry_settled = True
        if self.registry is not None:
            for signal in (
                "source-added",
                "source-removed",
                "source-changed",
                "source-enabled",
                "source-disabled",
            ):
                self.registry.connect(signal, lambda *_args: GLib.idle_add(self._sync_sources))
            waiting, self._waiting_sources = self._waiting_sources, []
            for source in waiting:
                self._commit(source)
        self._start()

    def _start(self) -> None:
        """Once Din's own calendars are read and Evolution has answered."""
        if not (self._local_ready and self._registry_settled):
            return
        if self.registry is not None and not self.local.state["migration-done"] and not self.asking:
            self._start_migration()
        if self.registry is not None:
            for uid in self.local.state["migrated"]:  # copied before Din turned copies off
                self._turn_off_copied(uid)
        self._share_all()
        self._sync_sources()

    # -- calendars -------------------------------------------------------------------

    def _sync_sources(self) -> bool:
        if not (self._local_ready and self._registry_settled):
            return GLib.SOURCE_REMOVE  # called again once both are there (_start)
        if self.registry is None:  # no Evolution: only Din's own calendars
            self.notify("busy")
            self.emit("calendars-changed")
            self._queue_changed()
            return GLib.SOURCE_REMOVE
        for kind, known in (("events", self.calendars), ("tasks", self.task_lists)):
            # One without a backend can't be opened, by any app: it isn't a calendar.
            wanted = {
                s.get_uid(): s
                for s in self.registry.list_enabled(EXTENSIONS[kind])
                if s.get_extension(EXTENSIONS[kind]).get_backend_name()
            }
            if kind == "events":
                self._skip_copied(wanted)
            for uid in list(known):
                if uid not in wanted and not isinstance(known[uid], LocalCalendar):
                    cal = known.pop(uid)
                    if cal.view:
                        cal.view.stop()
            for uid, source in wanted.items():
                if uid not in known:
                    cal = Calendar(source, kind)
                    known[uid] = cal
                    self._connect(cal)
        for cal in (*self.calendars.values(), *self.task_lists.values()):
            if cal.source is None:
                continue
            collection = self.registry.find_extension(cal.source, E.SOURCE_EXTENSION_COLLECTION)
            parent = self.registry.ref_source(cal.source.get_parent()) if cal.source.get_parent() else None
            cal._account_name = (collection or parent).get_display_name() if (collection or parent) else ""
            cal._is_account = collection is not None
        self.notify("busy")
        self.emit("calendars-changed")
        self._queue_changed()
        return GLib.SOURCE_REMOVE

    # -- Din's own calendars ----------------------------------------------------------

    def _read_local(self) -> list[LocalCalendar]:
        """On the worker: the state file and every calendar file."""
        self.local.load_state()
        for folder in (self.local.calendars, self.account_store.folder):
            folder.mkdir(parents=True, exist_ok=True)  # so it can be watched
        cals = []
        for path in self.local.paths():
            try:
                cals.append(self._open_local(path))
            except Exception:  # a bug: the other calendars still work
                print(f"Din: couldn't open {path.name}:", file=sys.stderr)
                traceback.print_exc()
        self.accounts = self.account_store.load()
        for account in self.accounts:
            for link in account.used():
                try:
                    cals.append(self._open_link(account, link))
                except Exception as e:  # the disk is full, say: the other calendars still work
                    print(f"Din: couldn't open {link.name}: {e}", file=sys.stderr)
        return cals

    def _open_link(self, account: Account, link: Link) -> AccountCalendar:
        """On the worker: the copy of an account's calendar, made if it isn't there."""
        path = self.account_store.file_of(link.id)
        if not path.exists():
            self.local.write_new(path, link.name, link.color or DEFAULT_COLOR, kind=link.kind)
        cal = AccountCalendar(path=path, email=account.email, _account_name=account.name)
        cal.account_id = account.id
        cal.server_readonly = link.readonly
        return self._open_local(path, cal)

    def _open_local(self, path: Path, cal: LocalCalendar | None = None) -> LocalCalendar:
        """On the worker: one calendar file, ready to be shown."""
        cal = cal or LocalCalendar(path=path)
        of_account = isinstance(cal, AccountCalendar)

        def changed(added, removed, reset: bool) -> None:  # on the worker
            if of_account and self.on_account_change:
                self.on_account_change(cal.account_id)
            parsed = self._parse(cal, _items_of(cal.kind, added))
            GLib.idle_add(self._on_file_change, cal, parsed, removed, reset)

        client = self.local.open(path, changed)
        if client.file.holidays and not client.error:
            client.locked = True  # made by Din, not by the person
            self._renew_holidays(client)
        if of_account:
            client.locked = cal.server_readonly
        cal.kind = client.file.kind
        cal.client = client
        cal.error = client.error
        cal.details = {
            "name": client.file.name,
            "color": client.file.color,
            "visible": path.stem not in self.local.state["hidden"],
            "holidays": client.file.holidays,
        }
        # Copies: the file's own components change on the worker.
        cal._first = self._parse(cal, [c.clone() for c in _items_of(cal.kind, client.file.items())])
        return cal

    @staticmethod
    def _renew_holidays(client) -> None:
        """On the worker: a new year, or the package that knows the holidays was updated."""
        if not holidays.available():
            return  # the ones it has still show
        place, _space, made = client.file.holidays.partition(" ")
        today = datetime.now().date()
        if made == holidays.edition(today):
            return
        try:
            comps, _zones = ical.parse_calendar(holidays.calendar_text(place, today))
            with client.batch():
                for uid in client.uids():
                    client.replace(uid, [])
                for comp in comps:
                    client.replace(comp.get_uid(), [comp])
                client.set_mark(HOLIDAYS_PROPERTY, f"{place} {holidays.edition(today)}")
        except (ValueError, GLib.Error, OSError) as e:
            print(f"Din: couldn't renew the holidays of {place}: {e}", file=sys.stderr)

    def add_holidays(self, place: str, name: str, color: str) -> str:
        """A read-only calendar with the public holidays of a place ("CA", "CA-QC")."""
        return self.add_local_calendar(name, color, holidays_of=place)

    # What accounts.py needs of the calendars.

    def on_worker(self, op: Callable[[], object]) -> object:
        """From a sync thread: run op on the worker and wait for it."""
        return self._worker.submit(op).result()

    def deleted_entry(self, cal: Calendar, comps: list[I.Component]) -> Deleted:
        return self._deleted(cal, comps, comps[0].get_uid())

    def also_in_gnome(self, address: str, user: str) -> str:
        """The name of the same account in GNOME's Online Accounts (or Evolution), if it
        seems to be there: its calendars would show twice."""
        if self.registry is None:
            return ""
        for source in self.registry.list_enabled(E.SOURCE_EXTENSION_COLLECTION):
            ext = source.get_extension(E.SOURCE_EXTENSION_COLLECTION)
            if not ext.get_calendar_enabled() or (ext.get_identity() or "").casefold() != user.casefold():
                continue
            theirs = urlsplit(ext.get_calendar_url() or "").hostname
            if theirs in (None, "", urlsplit(address).hostname):
                return source.get_display_name()
        return ""

    def add_account(self, account: Account) -> None:
        self.accounts.append(account)
        for link in account.used():
            self.open_link(account, link)

    def open_link(self, account: Account, link: Link) -> None:
        """Show one of an account's calendars, empty until it has synced."""

        def opened(cal: AccountCalendar | None, error: GLib.Error | None) -> None:
            if error is not None:
                print(f"Din: couldn't open {link.name}: {error.message}", file=sys.stderr)
            elif link.id == cal.uid and any(a.id == account.id for a in self.accounts):
                self._add_local(cal)
            self.emit("calendars-changed")

        self.run(lambda: self._open_link(account, link), opened)

    def close_link(self, link: Link) -> None:
        """Stop showing one; its copy goes to backups/removed."""
        link_id = link.id
        cal = self.calendar(link_id)
        if cal is not None:
            self._known(cal).pop(link_id)
        self._unshare(link_id)
        path, state = self.account_store.file_of(link_id), self.account_store.state_of(link_id)

        def remove() -> None:
            self.local.remove(path)
            state.unlink(missing_ok=True)

        self.run(remove, self._report("stop using a calendar"))
        self.emit("calendars-changed")
        self._queue_changed()

    def update_account(self, account: Account) -> None:
        """The server gave its calendars other names, or the person other rights."""
        for link in account.used():
            cal = self.calendar(link.id)
            if cal is None or cal.client is None:
                continue
            cal.email = account.email
            if link.name != cal.name:
                self.rename_calendar(cal, link.name)
            if link.readonly != cal.client.locked:
                cal.client.locked = cal.server_readonly = link.readonly
                # Whether an event can be changed is part of it: read them again.
                self._store(cal, cal.components())
                self._share_one(cal)
        self.emit("calendars-changed")

    def remove_account(self, account: Account) -> None:
        self.accounts = [a for a in self.accounts if a.id != account.id]
        for link in account.used():
            self.close_link(link)

    def _add_local(self, cal: LocalCalendar) -> None:
        """Show a calendar file that was just read."""
        known = self._known(cal)
        old = known.get(cal.uid)
        if old is not None and old.view:  # Evolution's copy, now replaced by Din's own
            old.view.stop()
        known[cal.uid] = cal
        self._merge(cal, cal.__dict__.pop("_first"))
        cal.loaded = True
        self._share_one(cal)

    def _known(self, cal: Calendar) -> dict[str, Calendar]:
        return self.task_lists if cal.kind == "tasks" else self.calendars

    def _on_local_read(self, cals: list[LocalCalendar] | None, error: GLib.Error | None) -> None:
        if error is not None:
            print(f"Din: couldn't read calendars: {error.message}", file=sys.stderr)
        for cal in cals or []:
            self._add_local(cal)
        self._local_ready = True
        self._watch_files()
        self._start()

    # -- other programs changing Din's files (a sync tool, another calendar app) --------

    def _watch_files(self) -> None:
        self._monitors = []
        for path in (self.local.calendars, self.account_store.folder):
            try:
                folder = Gio.File.new_for_path(str(path))
                monitor = folder.monitor_directory(Gio.FileMonitorFlags.WATCH_MOVES, None)
            except GLib.Error as e:
                print(f"Din: can't watch {path}: {e.message}", file=sys.stderr)
                continue
            monitor.connect("changed", self._on_folder_changed)
            self._monitors.append(monitor)

    def _on_folder_changed(self, _monitor, file, other, _event) -> None:
        for f in (file, other):
            name = f.get_basename() if f else None
            if name and name.endswith(".ics") and not name.startswith("."):  # not Din's temporary files
                if not self._disk_changes:
                    GLib.timeout_add(DISK_SETTLE_MS, self._read_disk_changes)
                self._disk_changes.add(name)

    def _read_disk_changes(self) -> bool:
        """Read again the files another program changed, show the ones it added, and
        stop showing the ones it took away (nothing is deleted)."""
        names, self._disk_changes = self._disk_changes, set()
        for name in names:
            path = self.local.calendars / name
            uid = path.stem
            cal = self.calendar(uid)
            if uid in self._migrating:
                continue  # being copied from Evolution: shown when that's done
            if isinstance(cal, LocalCalendar):
                if cal.client is not None and cal.client.error:
                    self.run(lambda c=cal: self._open_again(c), partial(self._on_open_again, cal))
                elif cal.client is not None:
                    client = cal.client
                    self.run(lambda c=client: c.sync_from_disk(), self._report("read a changed calendar"))
            elif cal is None:
                self.run(lambda p=path: self._open_if_there(p), self._on_disk_calendar)
        for cal in (*self.calendars.values(), *self.task_lists.values()):
            if isinstance(cal, LocalCalendar) and cal.path.name in names and cal.client is not None:
                self.run(lambda c=cal: c.path.exists(), lambda there, _e, c=cal: there or self._gone(c))
        return GLib.SOURCE_REMOVE

    def restore_backup(self, backup: Path, on_done: Callable[[object, GLib.Error | None], None]) -> None:
        """Put a backup's calendar files back, then read them as if another program did."""

        def done(names: list[str] | None, error: GLib.Error | None) -> None:
            if names:
                self._disk_changes.update(names)
                self._read_disk_changes()
            on_done(names, error)

        def readable(path: Path) -> None:
            try:
                read_calendar(path)
            except ValueError as e:
                raise OSError(str(e)) from e  # reported like any trouble with a file

        self.run(lambda: self.backups.restore(backup, readable), done)

    def _open_if_there(self, path: Path) -> LocalCalendar | None:
        return self._open_local(path) if path.exists() else None

    def _on_disk_calendar(self, cal: LocalCalendar | None, error: GLib.Error | None) -> None:
        if cal is not None and error is None and self.calendar(cal.uid) is None:
            self._add_local(cal)
            self.emit("calendars-changed")

    def _open_again(self, cal: LocalCalendar) -> LocalCalendar | None:
        """On the worker: a calendar whose file couldn't be read, from the start. What it is
        (a task list, holidays) may not have been known either."""
        if not cal.path.exists():
            return None
        new = None
        if isinstance(cal, AccountCalendar):
            new = AccountCalendar(path=cal.path, email=cal.email, _account_name=cal._account_name)
            new.account_id, new.server_readonly = cal.account_id, cal.server_readonly
        return self._open_local(cal.path, new)

    def _on_open_again(self, cal: LocalCalendar, new: LocalCalendar | None, error: GLib.Error | None) -> None:
        if error is not None:
            print(f"Din: couldn't read a repaired calendar: {error.message}", file=sys.stderr)
        if new is None or new.error or self.calendar(cal.uid) is not cal:
            return  # still damaged, or removed meanwhile
        self._known(cal).pop(cal.uid)
        self._add_local(new)
        self.emit("calendars-changed")

    def _gone(self, cal: LocalCalendar) -> None:
        if self.calendar(cal.uid) is cal:
            self._known(cal).pop(cal.uid)
            self._unshare(cal.uid)
            self.emit("calendars-changed")
            self._queue_changed()

    def _on_file_change(self, cal: LocalCalendar, added: Parsed, removed, reset: bool) -> bool:
        """A calendar file changed: Din wrote it, or (reset) another program did."""
        if self.calendar(cal.uid) is not cal:
            return GLib.SOURCE_REMOVE  # removed meanwhile
        if cal.error != cal.client.error:
            cal.error = cal.client.error
            self.emit("calendars-changed")
        if reset:
            cal.clear()
            if self._read_details(cal):
                self.emit("calendars-changed")
        if removed:
            self._forget(cal, [ECal.ComponentId.new(uid, rid) for uid, rid in removed])
        self._merge(cal, added)
        self._file_changed = True
        return GLib.SOURCE_REMOVE

    @staticmethod
    def _read_details(cal: LocalCalendar) -> bool:
        """Its name and color, if another program changed them in the file."""
        if cal.setting:
            return False  # the file is about to have Din's own: _set_details reads it then
        now = {"name": cal.client.file.name, "color": cal.client.file.color}
        if all(cal.details[key] == value for key, value in now.items()):
            return False
        cal.details.update(now)
        return True

    # -- sharing Din's own calendars with GNOME -------------------------------------------
    #
    # GNOME Calendar, the top bar's clock and GNOME's alarm daemon read Evolution's
    # calendars. Each of Din's files is also registered there as a calendar kept in
    # that file (an Evolution "local" calendar with a custom file), so they show
    # Din's calendars, GNOME reminds of their events while Din is closed, and changes
    # made in GNOME Calendar land in Din's file (which Din notices: _watch_files).

    def set_sharing(self, share: bool) -> None:
        if share != self._share:
            self._share = share
            self._share_all()

    def shared(self, cal: Calendar) -> bool:
        """Is this one of Din's calendars that GNOME sees (and reminds of)?"""
        if not (self._share and self.registry is not None and isinstance(cal, LocalCalendar)):
            return False
        source = self.registry.ref_source(SHARED_PREFIX + cal.uid)
        return source is not None and source.get_enabled()

    def _share_all(self) -> None:
        if self.registry is None or not self._local_ready:
            return
        for cal in list(self.calendars.values()):
            if isinstance(cal, LocalCalendar):
                (self._share_one if self._share else lambda c: self._unshare(c.uid))(cal)

    def _share_one(self, cal: LocalCalendar) -> None:
        """Register (or update) a calendar file with Evolution. One GNOME turned off
        stays off; renames and colors follow Din's."""
        if not self._share or self.registry is None or cal.client is None or cal.error:
            return
        if cal.kind != "events":  # GNOME has no place that shows them
            return
        uid = SHARED_PREFIX + cal.uid
        source = self.registry.ref_source(uid)
        if source is None:  # not registered yet
            if uid in self._being_shared:
                return  # what changed meanwhile follows once it is
            self._being_shared.add(uid)
            source = E.Source.new_with_uid(uid, None)
            source.set_parent("local-stub")
            local = source.get_extension(E.SOURCE_EXTENSION_LOCAL_BACKEND)
            local.set_custom_file(Gio.File.new_for_path(str(cal.path)))
            local.set_writable(not cal.readonly)
            calendar = source.get_extension(E.SOURCE_EXTENSION_CALENDAR)
            calendar.set_backend_name("local")
            source.set_display_name(cal.name)
            calendar.set_color(cal.color)

            def registered() -> None:
                self._being_shared.discard(uid)
                if self.registry.ref_source(uid) is not None:
                    self._share_one(cal)

            self._commit(source, registered)
            return
        calendar = source.get_extension(E.SOURCE_EXTENSION_CALENDAR)
        if source.get_display_name() != cal.name or calendar.get_color() != cal.color:
            source.set_display_name(cal.name)
            calendar.set_color(cal.color)
            source.write(None, _report_source("update", "write_finish"))

    def _unshare(self, calendar_id: str) -> None:
        source = self.registry.ref_source(SHARED_PREFIX + calendar_id) if self.registry else None
        if source is not None:
            source.remove(None, _report_source("remove", "remove_finish"))

    # -- copying Evolution's calendars on this computer, once ---------------------------

    def _skip_copied(self, wanted: dict) -> None:
        """Evolution's calendars on this computer that Din copied are shown from Din's
        own files instead. While one is being copied it isn't shown at all, so nothing
        is added to it after its copy was taken. Ones made later (in GNOME Calendar,
        say) show as they are."""
        for uid, source in list(wanted.items()):
            if uid.startswith(SHARED_PREFIX):  # Din's own calendars, as GNOME sees them
                del wanted[uid]
            elif _is_local_source(source) and (
                uid in self.local.state["migrated"]
                or uid in self.local.state["left-out"]
                or uid in self._migrating
                or isinstance(self.calendars.get(uid), LocalCalendar)
            ):
                del wanted[uid]

    def _evolutions_own(self) -> list[E.Source]:
        """Evolution's calendars on this computer, without the ones Din shares with it."""
        return [
            s
            for s in self.registry.list_enabled(E.SOURCE_EXTENSION_CALENDAR)
            if _is_local_source(s) and not s.get_uid().startswith(SHARED_PREFIX)
        ]

    def others_calendars(self) -> list[E.Source]:
        """Calendars GNOME Calendar and Evolution keep on this computer, not copied yet."""
        if self.registry is None:
            return []
        copied = self.local.state["migrated"]
        return [s for s in self._evolutions_own() if s.get_uid() not in copied]

    def begin(self, bring: Collection[str]) -> None:
        """The welcome page's answer: copy these Evolution calendars, leave out the rest."""
        rest = [s.get_uid() for s in self.others_calendars() if s.get_uid() not in bring]
        self.local.state["left-out"] = rest
        self._sync_sources()  # they go first, or ensure_calendar() would count them
        self.asking = False
        self._start()
        self.run(self.local.save_state, self._report("remember the first start"))

    def bring_over(self, uids: Collection[str]) -> None:
        """Copy these Evolution calendars into Din's own files, at any time later."""
        left_out = self.local.state["left-out"]
        left_out[:] = [uid for uid in left_out if uid not in uids]
        self._copy([s for s in self.others_calendars() if s.get_uid() in uids])
        self._sync_sources()

    def _start_migration(self) -> None:
        left_out = self.local.state["left-out"]
        self._copy([s for s in self.others_calendars() if s.get_uid() not in left_out])

    def _copy(self, sources: list[E.Source]) -> None:
        if not sources:
            self._finish_migration()
            return
        for source in sources:
            self._migrating.add(source.get_uid())
            ECal.Client.connect(
                source, ECal.ClientSourceType.EVENTS, 30, None, self._on_copy_connected, source
            )

    def _on_copy_connected(self, _source, result, source: E.Source) -> None:
        uid = source.get_uid()
        try:
            client = ECal.Client.connect_finish(result)
        except GLib.Error as e:
            self._copied(uid, None, e)
            return
        ext = source.get_extension(E.SOURCE_EXTENSION_CALENDAR)
        name, color, visible = source.get_display_name(), ext.get_color() or DEFAULT_COLOR, ext.get_selected()

        def copy() -> LocalCalendar:
            comps = [
                c.get_icalcomponent().clone() for c in client.get_object_list_as_comps_sync("#t", None)[1]
            ]
            zones = []
            for tzid in sorted(set().union(*(tzids_of(c) for c in comps))) if comps else []:
                try:
                    vtz = client.get_timezone_sync(tzid, None)[1].get_component()
                except GLib.Error:
                    continue
                if vtz is not None:
                    zones.append(vtz)
            path = self.local.path_for(uid)
            if not path.exists():  # never replace a file (one copied before, say)
                self.local.create(uid, name, color, comps, zones)
            if not visible and uid not in self.local.state["hidden"]:
                self.local.state["hidden"].append(uid)
            if uid not in self.local.state["migrated"]:
                self.local.state["migrated"].append(uid)
            self.local.save_state()
            return self._open_local(path)

        self.run(copy, lambda cal, error: self._copied(uid, cal, error))

    def _copied(self, uid: str, cal: LocalCalendar | None, error: GLib.Error | None) -> None:
        self._migrating.discard(uid)
        if error is not None:
            # Evolution's copy stays in use; Din tries again next time it starts.
            print(f"Din: couldn't copy calendar {uid}: {error.message}", file=sys.stderr)
        else:
            self._add_local(cal)
            self._turn_off_copied(uid)
        if not self._migrating:
            self._finish_migration()
        self._sync_sources()

    def _turn_off_copied(self, uid: str) -> None:
        """Turn off, in Evolution, a calendar Din copied into its own files, so GNOME
        stops showing it and reminding of it twice (or of events since changed in
        Din). Once: if the person turns it back on, Din leaves it. Nothing is deleted."""
        if uid in self.local.state["turned-off"] or self.registry is None:
            return
        source = self.registry.ref_source(uid)

        def remember(*_args) -> None:
            def save() -> None:  # on the worker, like every change to the state file
                if uid not in self.local.state["turned-off"]:
                    self.local.state["turned-off"].append(uid)
                    self.local.save_state()

            self.run(save, self._report("remember a calendar turned off"))

        if source is None or not source.get_enabled():
            remember()
            return

        def written(source, result) -> None:
            try:
                source.write_finish(result)
            except GLib.Error as e:
                print(
                    f"Din: couldn't turn off Evolution's {source.get_display_name()}: {e.message}",
                    file=sys.stderr,
                )
                return  # tried again next time Din starts
            remember()

        source.set_enabled(False)
        source.write(None, written)

    def _finish_migration(self) -> None:
        """Done when every calendar was copied; failed ones are tried next time Din starts."""
        uids = [s.get_uid() for s in self._evolutions_own()]

        def save() -> None:  # on the worker, like every change to the state file
            if all(uid in self.local.state["migrated"] for uid in uids):
                self.local.state["migration-done"] = True
                self.local.save_state()

        self.run(save, lambda *_args: None)

    def _connect(self, cal: Calendar, tries: int = 0) -> bool:
        ECal.Client.connect(
            cal.source,
            SOURCE_TYPES[cal.kind],
            CONNECT_WAIT_S,
            None,
            lambda _source, result: self._on_connected(result, cal, tries),
        )
        return GLib.SOURCE_REMOVE

    def _on_connected(self, result, cal: Calendar, tries: int) -> None:
        try:
            cal.client = ECal.Client.connect_finish(result)
        except GLib.Error as e:
            if tries < CONNECT_TRIES and e.matches(Gio.io_error_quark(), Gio.IOErrorEnum.NOT_FOUND):
                # Just added: the part of Evolution that opens calendars hasn't heard of it yet.
                known = self.calendars if cal.kind == "events" else self.task_lists
                if known.get(cal.uid) is cal:
                    GLib.timeout_add(CONNECT_AGAIN_MS << tries, self._connect, cal, tries + 1)
                return
            cal.error = e.message
            self.notify("busy")
            self.emit("calendars-changed")
            return
        # Its own connect() is another one.
        GObject.Object.connect(cal.client, "notify::readonly", lambda *_args: self._on_server_known(cal))
        cal.client.get_view("#t", None, self._on_view, cal)
        self._ask_email(cal)

    def _on_server_known(self, cal: Calendar) -> None:
        """Its server answered only now, for the first time: whether the calendar can be
        changed, which its events say too, and your address in it."""
        comps = cal.components()
        cal.clear()
        self._store(cal, comps, clone=False)
        self._ask_email(cal)
        self.emit("calendars-changed")

    def _ask_email(self, cal: Calendar) -> None:
        if cal.kind == "events":
            cal.client.get_backend_property(
                ECal.BACKEND_PROPERTY_CAL_EMAIL_ADDRESS, None, self._on_email, cal
            )

    def _on_email(self, client, result, cal: Calendar) -> None:
        try:
            cal.email = ical.email_of(client.get_backend_property_finish(result)[1])
        except GLib.Error:
            cal.email = ""  # local calendars and subscriptions have none

    def _on_view(self, client, result, cal: Calendar) -> None:
        try:
            ok, view = client.get_view_finish(result)
        except GLib.Error as e:
            cal.error = e.message
            # No longer loading: stop the spinner, show the error, let reminders start.
            self.notify("busy")
            self.emit("calendars-changed")
            return
        cal.view = view
        view.connect("objects-added", lambda _v, comps: self._came(cal, comps))
        view.connect("objects-modified", lambda _v, comps: self._came(cal, comps))
        view.connect("objects-removed", lambda _v, ids: self._forget(cal, ids))
        view.connect("complete", lambda *_args: self._on_complete(cal))
        view.start()

    def _on_complete(self, cal: Calendar) -> None:
        cal.loaded = True
        self.notify("busy")
        self.emit("calendars-changed")
        self._queue_changed()

    def _came(self, cal: Calendar, comps) -> None:
        """Events of an Evolution calendar. The ones in a time zone only that calendar knows
        are held until it's known: Evolution may not answer before it gave up on a server
        that doesn't, and Din would stand still for so long."""
        ready = []
        for comp in comps:
            key = comp.get_uid(), ical.rid_string(comp.get_recurrenceid())
            cal.held.pop(key, None)
            unknown = {
                tzid for tzid in _read_tzids(comp) - cal.zones.keys() if ical.builtin_zone(tzid) is None
            }
            if not unknown:
                ready.append(comp)
                continue
            cal.held[key] = comp.clone()
            for tzid in unknown - cal.asked:
                cal.asked.add(tzid)
                cal.client.get_timezone(tzid, None, self._on_zone, cal, tzid)
        if ready:
            self._store(cal, ready)

    def _on_zone(self, client, result, cal: Calendar, tzid: str) -> None:
        try:
            cal.zones[tzid] = client.get_timezone_finish(result)[1]
        except GLib.Error:
            cal.zones[tzid] = None
        cal.asked.discard(tzid)
        ready = {key: comp for key, comp in cal.held.items() if not _read_tzids(comp) & cal.asked}
        for key in ready:
            del cal.held[key]
        if ready:
            self._store(cal, list(ready.values()), clone=False)

    def _store(self, cal: Calendar, comps, clone: bool = True) -> None:
        self._merge(cal, self._parse(cal, [c.clone() for c in comps] if clone else comps))

    def _parse(self, cal: Calendar, comps) -> Parsed:
        """Changes nothing, so it can run on the worker."""
        parsed = Parsed(ical.local_tzid(), [])
        for comp in comps:
            try:
                rid = comp.get_recurrenceid()
                key = None if rid.is_null_time() else self._rid_key(cal, comp)
                if cal.kind == "tasks":
                    item = ical.task_from_component(comp, cal.resolve_zone, cal.uid, cal.readonly)
                else:
                    item = ical.event_from_component(comp, cal.resolve_zone, cal.uid, cal.readonly)
            except Exception as e:  # it stays in the file; the others are still shown
                _report_bad(comp, e)
                parsed.unread.append(comp)
                continue
            parsed.entries.append((comp.get_uid(), key, comp, item))
        return parsed

    def _merge(self, cal: Calendar, parsed: Parsed) -> None:
        if parsed.zone != ical.local_tzid():  # the zone changed since: read the times again
            parsed = self._parse(cal, [entry[2] for entry in parsed.entries] + parsed.unread)
        for comp in parsed.unread:
            cal.unread[comp.get_uid(), ical.rid_string(comp.get_recurrenceid())] = comp
        with cal.changing({entry[0] for entry in parsed.entries}):
            for uid, key, comp, item in parsed.entries:
                if cal.unread:
                    cal.unread.pop((uid, ical.rid_string(comp.get_recurrenceid())), None)
                cal.items[uid][key] = (comp, item)
        self._queue_changed(cal)

    def _forget(self, cal: Calendar, ids) -> None:
        for cid in ids:
            uid, rid = cid.get_uid(), cid.get_rid()
            for key in [k for k in cal.held if k[0] == uid and (not rid or k[1] == rid)]:
                del cal.held[key]
            for key in [k for k in cal.unread if k[0] == uid and (not rid or k[1] == rid)]:
                del cal.unread[key]
            with cal.changing({uid}):
                group = cal.items.get(uid)
                if group is None:
                    continue
                if not rid:
                    cal.items.pop(uid, None)
                else:
                    for key, (comp, _ev) in list(group.items()):
                        if key is not None and ical.rid_string(comp.get_recurrenceid()) == rid:
                            group.pop(key)
                    if not group:
                        cal.items.pop(uid, None)
        self._queue_changed(cal)

    def _rid_key(self, cal: Calendar, comp: I.Component) -> int:
        t, _tzid = ical.prop_time(comp, I.PropertyKind.RECURRENCEID_PROPERTY, cal.resolve_zone)
        return ical.time_key(t)

    def _queue_changed(self, cal: Calendar | None = None) -> None:
        """cal: the calendar whose events changed."""
        if cal is not None:
            self._reporting.add(cal.uid)
        # Views often report many objects in a row; redraw once. A change written to one
        # of Din's own files is all there once it's written, and doesn't wait (_finish).
        if not self._changed_timer:
            self._changed_timer = GLib.timeout_add(GATHER_MS, self._emit_changed)

    def _emit_changed(self) -> bool:
        self._changed_timer, self._file_changed = 0, False
        self.reported, self._reporting = self._reporting, set()
        self.emit("changed")
        return GLib.SOURCE_REMOVE

    def refresh(self, done: Callable[[], None]) -> int:
        """Ask online calendars to sync now; done() once they all answered.
        Returns how many were asked (0: nothing to refresh)."""
        clients = [
            c.client
            for c in self.calendars.values()
            if c.client is not None and c.client.check_refresh_supported()
        ]
        waiting = [len(clients)]

        def finished(client, result):
            try:
                client.refresh_finish(result)
            except GLib.Error:
                pass  # offline, or the server didn't answer: the banner says so
            waiting[0] -= 1
            if waiting[0] == 0:
                done()

        for client in clients:
            client.refresh(None, finished)
        return len(clients)

    def sorted_calendars(self) -> list[Calendar]:
        return sorted(self.calendars.values(), key=lambda c: (c.account, c.name.lower()))

    def writable_calendars(self) -> list[Calendar]:
        return [c for c in self.sorted_calendars() if c.client and not c.readonly]

    def calendar(self, uid: str | None) -> Calendar | None:
        """A calendar or task list by its source UID."""
        return (self.calendars.get(uid) or self.task_lists.get(uid)) if uid else None

    def set_visible(self, cal: Calendar, visible: bool) -> None:
        if isinstance(cal, LocalCalendar):
            cal.details["visible"] = visible

            def save() -> None:
                hidden = [u for u in self.local.state["hidden"] if u != cal.uid]
                self.local.state["hidden"] = hidden if visible else [*hidden, cal.uid]
                self.local.save_state()

            self.run(save, self._report("show or hide a calendar"))
        else:
            # The same flag GNOME Calendar and the Shell clock menu use.
            self._set_source(cal, selected=visible)
        self._queue_changed()

    def set_color(self, cal: Calendar, color: str) -> None:
        if isinstance(cal, LocalCalendar):
            self._set_details(cal, "change a calendar's color", color=color)
        else:
            self._set_source(cal, color=color)
        self.emit("calendars-changed")
        self._queue_changed()

    def _set_source(self, cal: Calendar, **settings) -> None:
        """Change an Evolution calendar's settings. A while after each write Evolution says
        how all of them were then, which undoes what was changed since: so for a moment they're
        looked after, and written again if they aren't as chosen here."""
        wanted = self._source_changes.get(cal.uid)
        if wanted is not None:
            wanted.update(settings)
            self._put_settings(cal, settings)
            cal.source.write(None, _report_source("update", "write_finish"))  # Din may quit now
            return
        self._source_changes[cal.uid] = wanted = dict(settings)
        self._put_settings(cal, wanted)
        sent, checks, writes = dict(wanted), 0, 1
        report = _report_source("update", "write_finish")

        def check() -> bool:
            nonlocal sent, checks, writes
            checks += 1
            now = {name: getattr(part, f"get_{name}")() for name, part in self._parts(cal, wanted)}
            if not now == wanted == sent and writes < SOURCE_WRITES:
                sent, checks, writes = dict(wanted), 0, writes + 1
                self._put_settings(cal, wanted)
                cal.source.write(None, report)
                self._queue_changed()
            if checks < SOURCE_CHECKS:
                return GLib.SOURCE_CONTINUE
            del self._source_changes[cal.uid]
            return GLib.SOURCE_REMOVE

        cal.source.write(None, report)
        GLib.timeout_add(SOURCE_CHECK_MS, check)

    @staticmethod
    def _parts(cal: Calendar, settings: dict) -> list[tuple]:
        """Which part of an Evolution calendar has each of these settings."""
        return [(name, cal.source if name == "display_name" else cal._ext) for name in settings]

    def _put_settings(self, cal: Calendar, settings: dict) -> None:
        for name, part in self._parts(cal, settings):
            getattr(part, f"set_{name}")(settings[name])

    def _set_details(self, cal: LocalCalendar, what: str, **details: str) -> None:
        """Change its name or color: at once here, then in its file."""
        cal.details.update(details)
        cal.setting += 1
        client, report = cal.client, self._report(what)

        def written(result, error: GLib.Error | None) -> None:
            cal.setting -= 1
            report(result, error)
            if self._read_details(cal):  # another program changed the file too, or it can't be written
                self._share_one(cal)
                self.emit("calendars-changed")
                self._queue_changed()

        self.run(lambda: client.set_details(**details), written)
        self._share_one(cal)

    def rename_calendar(self, cal: Calendar, name: str) -> None:
        if isinstance(cal, LocalCalendar):
            self._set_details(cal, "rename a calendar", name=name)
        else:
            self._set_source(cal, display_name=name)
        self.emit("calendars-changed")

    def add_local_calendar(self, name: str, color: str, kind: str = "events", holidays_of: str = "") -> str:
        """A new calendar or task list stored on this computer, as one of Din's own files."""
        calendar_id = str(uuid.uuid4())
        placeholder = LocalCalendar(
            kind=kind,
            path=self.local.path_for(calendar_id),
            details={"name": name, "color": color, "visible": True, "holidays": holidays_of},
        )
        known = self._known(placeholder)
        known[calendar_id] = placeholder

        def create() -> LocalCalendar:
            path = self.local.create(calendar_id, name, color, kind=kind)
            if holidays_of:
                self.local.open(path).set_mark(HOLIDAYS_PROPERTY, holidays_of)
            return self._open_local(path)

        def created(cal: LocalCalendar | None, error: GLib.Error | None) -> None:
            if error is not None:
                placeholder.error = error.message
            elif known.get(calendar_id) is placeholder:
                self._add_local(cal)
            self.notify("busy")
            self.emit("calendars-changed")

        self.run(create, created)
        self.emit("calendars-changed")
        return calendar_id

    def ensure_calendar(self, name: str, color: str = DEFAULT_COLOR) -> bool:
        """Once it's known which calendars open, the first time: make a calendar if there is none to
        add events to (a new computer without Evolution, or its calendar can't be read).
        Only ever once, so removing the last calendar is respected. False: ask again later."""
        if self.local.state["has-calendar"]:
            return True
        # Subscriptions can't be added to, and one can take long to answer.
        unknown = [
            c for c in self.calendars.values() if not (c.client or c.error or c.backend_name == "webcal")
        ]
        if self.starting or unknown:
            return False
        self.local.state["has-calendar"] = True
        if not self.writable_calendars():
            self.add_local_calendar(name, color)
        self.run(self.local.save_state, self._report("remember the first calendar"))
        return True

    def ensure_task_list(self, name: str) -> bool:
        """The same for tasks: a list to add them to, once."""
        if self.local.state["has-task-list"]:
            return True
        if self.starting or any(not (t.client or t.error) for t in self.task_lists.values()):
            return False
        self.local.state["has-task-list"] = True
        if not self.writable_task_lists():
            self.add_local_calendar(name, DEFAULT_COLOR, "tasks")
        self.run(self.local.save_state, self._report("remember the first task list"))
        return True

    def add_eds_calendar(self, name: str, color: str, kind: str = "events") -> str:
        """A calendar or task list kept by Evolution on this computer."""
        source = E.Source.new(None, None)
        source.set_parent("local-stub")
        source.set_display_name(name)
        ext = source.get_extension(EXTENSIONS[kind])
        ext.set_backend_name("local")
        ext.set_color(color)
        self._commit(source)
        return source.get_uid()

    @property
    def can_subscribe(self) -> bool:
        """GNOME's calendar service keeps the calendars from a link. KDE often has none."""
        return self.registry is not None or not self._registry_settled

    def subscribe(self, url: str, name: str, color: str) -> str:
        """Add a read-only calendar from a link (webcal:// or https://…ics)."""
        source = E.Source.new(None, None)
        source.set_parent("webcal-stub")
        source.set_display_name(name)
        ext = source.get_extension(E.SOURCE_EXTENSION_CALENDAR)
        ext.set_backend_name("webcal")
        ext.set_color(color)
        # Keep the link percent-encoded: EDS rebuilds it as-is ("%23" must not become "#").
        uri = GLib.Uri.parse(url.replace("webcal://", "https://", 1), GLib.UriFlags.ENCODED)
        if uri.get_port() == -1:  # EDS would otherwise assume port 80, even for https
            uri = GLib.Uri.build(
                GLib.UriFlags.ENCODED,
                uri.get_scheme(),
                uri.get_userinfo(),
                uri.get_host(),
                443 if uri.get_scheme() == "https" else 80,
                uri.get_path(),
                uri.get_query(),
                uri.get_fragment(),
            )
        source.get_extension(E.SOURCE_EXTENSION_WEBDAV_BACKEND).set_uri(uri)
        source.get_extension(E.SOURCE_EXTENSION_REFRESH).set_interval_minutes(SUBSCRIPTION_REFRESH_MINUTES)
        self._commit(source)
        return source.get_uid()

    def _commit(self, source: E.Source, then: Callable[[], None] | None = None) -> None:
        """Save a new Evolution source without waiting for the service. then: called
        once it answered."""
        if self.registry is None:
            if not self._registry_settled:
                self._waiting_sources.append(source)  # saved once the registry is there
            return

        def done(registry, result):
            try:
                registry.commit_source_finish(result)
            except GLib.Error as e:
                print(f"Din: couldn't add {source.get_display_name()}: {e.message}", file=sys.stderr)
            if then:
                then()

        self.registry.commit_source(source, None, done)

    def remove_calendar(self, cal: Calendar) -> None:
        """Din's own calendars go to backups/removed (never deleted); Evolution's are
        removed from Evolution."""
        if isinstance(cal, LocalCalendar):
            self._known(cal).pop(cal.uid, None)
            self._unshare(cal.uid)
            path = cal.path
            self.run(lambda: self.local.remove(path), self._report("remove a calendar"))
            self.emit("calendars-changed")
            self._queue_changed()
            return

        def done(source, result):
            try:
                source.remove_finish(result)
            except GLib.Error as e:
                print(f"Din: couldn't remove {cal.name}: {e.message}", file=sys.stderr)

        cal.source.remove(None, done)

    @staticmethod
    def _report(what: str):
        def done(_result, error):
            if error is not None:
                print(f"Din: couldn't {what}: {error.message}", file=sys.stderr)

        return done

    def connect_calendar_sync(self, uid: str, timeout_s: int = 10) -> Calendar | None:
        """Wait until a calendar (e.g. one we just created) is connected and loaded.

        None if it isn't ready in time (it may still exist, just not be usable yet).
        """
        deadline = GLib.get_monotonic_time() + timeout_s * 1_000_000
        context = GLib.MainContext.default()
        wake = GLib.timeout_add(50, lambda: True)  # iteration() must not wait for an event forever
        try:
            while True:
                cal = self.calendar(uid)
                if cal and cal.client and cal.loaded:
                    return cal
                if GLib.get_monotonic_time() >= deadline:
                    return None
                context.iteration(True)
        finally:
            GLib.source_remove(wake)

    # -- reading ------------------------------------------------------------------

    def occurrences(
        self, start: datetime, end: datetime, calendars: list[Calendar] | None = None
    ) -> list[Occurrence]:
        self._check_expansion_zone()
        out: list[Occurrence] = []
        for cal in calendars if calendars is not None else self.calendars.values():
            if calendars is None and not cal.visible:
                continue
            index = cal.time_index()
            color = cal.color
            out.extend(
                Occurrence(ev, ev.start, ev.end, color=ev.color or color)
                for ev in index.events_in(start, end)
            )
            for group in index.groups:
                out.extend(self._group_occurrences(cal, group, start, end))
        return sort_occurrences(out)

    def busy_days(self, year: int) -> dict:
        """Which days of a year have events, and in which colors: {date: [colors]}, for
        the Year view and the sidebar month. Worked out once per calendar and year (not
        sorted, no Occurrence kept), and kept until that calendar changes."""
        self._check_expansion_zone()
        out: dict = defaultdict(list)
        for cal in self.calendars.values():
            if not cal.visible:
                continue
            color, days = cal.busy.get(year, (None, None))
            if color != cal.color:
                days = self._busy_of(cal, year)
                cal.busy[year] = (cal.color, days)
            for d, colors in days.items():
                out[d].extend(colors)
        return out

    def _busy_of(self, cal: Calendar, year: int) -> dict:
        start, end = datetime(year, 1, 1), datetime(year + 1, 1, 1)
        index, own = cal.time_index(), cal.color
        days: dict = defaultdict(list)
        for ev in index.events_in(start, end):
            for d in days_covered(ev.start, ev.end):
                if d.year == year:
                    days[d].append(ev.color or own)
        for group in index.groups:
            for color, dates in self._days_of(cal, group, year):
                for d in dates:
                    days[d].append(color or own)
        return dict(days)

    def _days_of(self, cal: Calendar, group: dict, year: int) -> list[tuple[str | None, list[date]]]:
        """The days in a year of an event that repeats or has edited occurrences, with
        their color (None: the calendar's). Kept until that event changes, so changing
        one event doesn't work out all the others again."""
        _comp, any_ev = next(iter(group.values()))
        years = cal.event_days.setdefault(any_ev.uid, {})
        if (known := years.get(year)) is not None:
            return known
        start, end = datetime(year, 1, 1), datetime(year + 1, 1, 1)
        out: list[tuple[str | None, list[date]]] = []

        def add(times, color: str | None) -> None:
            dates = [d for s, e in times for d in days_covered(s, e) if d.year == year]
            if dates:
                out.append((color, dates))

        master = group.get(None)  # like _group_occurrences, without making Occurrences
        detached = {k: v for k, v in group.items() if k is not None}
        if master and master[1].repeats:
            instances = self._instances(cal, any_ev.uid, master[0], start, end)
            add([(s, e) for s, e, _rid, key in instances if key not in detached], master[1].color)
        elif master and overlaps(master[1].start, master[1].end, start, end):
            add([(master[1].start, master[1].end)], master[1].color)
        for _comp, ev in detached.values():
            if overlaps(ev.start, ev.end, start, end):
                add([(ev.start, ev.end)], ev.color)
        years[year] = out
        while len(years) > EXPANDED_YEARS:
            del years[next(iter(years))]
        return out

    def prefetch(self, years: list[int], busy_days: bool = False) -> None:
        """Work out repeating events for these years while Din is idle, a little at a
        time, so moving into a new year (or opening the Year view) doesn't wait for
        it; with busy_days, the Year view's days too. A new call replaces one still
        running."""
        if self._prefetching:
            GLib.source_remove(self._prefetching)

        def work():
            """Small steps, a year at a time in the order given (nearest first): its
            repeating events one by one, then (for the Year view) its busy days."""
            for year in years:
                for cal in list(self.calendars.values()):
                    for group in list(cal.time_index().groups):  # not the thousands of one-off ones
                        master = group.get(None)
                        if master and master[1].repeats:
                            yield cal, master[1].uid, master[0], year
                if busy_days:
                    yield None, None, None, year

        todo = work()

        def step() -> bool:
            deadline = GLib.get_monotonic_time() + PREFETCH_SLICE_US
            for cal, uid, comp, year in todo:
                if cal is None:  # that year's busy days (its events are worked out by now)
                    self.busy_days(year)
                    return GLib.SOURCE_CONTINUE  # a bigger step: give the main loop a turn
                if cal.items.get(uid, {}).get(None, (None,))[0] is not comp:
                    continue  # changed since: its new version is expanded when it's needed
                cal.time_index()  # dropped by a change: build it while idle too
                years = cal.expansions.setdefault(uid, {})
                if year not in years:
                    first = datetime(year, 1, 1)
                    self._instances(cal, uid, comp, first, first + timedelta(days=1))
                if GLib.get_monotonic_time() > deadline:
                    return GLib.SOURCE_CONTINUE  # the rest next time the main loop is idle
            self._prefetching = 0
            return GLib.SOURCE_REMOVE

        self._check_expansion_zone()
        self._prefetching = GLib.idle_add(step, priority=GLib.PRIORITY_LOW)

    def _group_occurrences(self, cal: Calendar, group: dict, start, end):
        master = group.get(None)
        detached = {k: v for k, v in group.items() if k is not None} if len(group) > 1 or not master else {}
        if master and master[1].repeats:
            comp, ev = master
            color = ev.color or cal.color
            for s, e, rid, key in self._instances(cal, ev.uid, comp, start, end):
                if not detached or key not in detached:
                    yield Occurrence(ev, s, e, rid=rid, color=color)
        elif master:
            if overlaps(master[1].start, master[1].end, start, end):
                yield _once(cal, master[1])
        for comp, ev in detached.values():
            if overlaps(ev.start, ev.end, start, end):
                rid, _tzid = ical.prop_time(comp, I.PropertyKind.RECURRENCEID_PROPERTY, cal.resolve_zone)
                yield Occurrence(ev, ev.start, ev.end, rid=rid, color=ev.color or cal.color)

    def _instances(self, cal: Calendar, uid: str, comp: I.Component, start: datetime, end: datetime):
        """A repeating event's instances overlapping [start, end): (start, end, rid, rid's key).

        Expanding is slow (it steps through every instance since the first), so
        instances are expanded a year at a time and kept until the event changes.
        """
        years = cal.expansions.setdefault(uid, {})
        out: list = []
        for year in range(start.year, (end - timedelta(microseconds=1)).year + 1):
            # Taken out and put back, so the dict's order is least recently used first.
            expansion = years.pop(year, None)
            if expansion is None:
                expansion = Expansion.of_year(comp, year, cal.resolve_zone, cal.work[year])
                cal.work[year] += expansion.work
            years[year] = expansion
            if found := expansion.overlapping(start, end):
                known = {inst[0] for inst in out}  # neighboring years share their edges
                out += [inst for inst in found if inst[0] not in known] if known else found
        while len(years) > EXPANDED_YEARS:
            cal.forget_year(years, next(iter(years)))
        return out

    def _check_expansion_zone(self) -> None:
        """Events are in local time: when the zone changed (the computer's, or the
        display zone chosen in Preferences), read every event again in the new one,
        and expand repeating ones again."""
        zone = ical.local_tzid()
        if zone != self._expansion_zone:
            self._expansion_zone = zone
            for cal in (*self.calendars.values(), *self.task_lists.values()):
                comps = cal.components()
                cal.clear()
                self._store(cal, comps, clone=False)

    def series(self, occ: Occurrence) -> Event:
        """The master event of occ's series (occ.event may be an edited instance)."""
        cal = self.calendars[occ.event.calendar]
        master = cal.items.get(occ.event.uid, {}).get(None)
        return master[1] if master else occ.event

    def next_time(self, calendar_uid: str, uid: str, now: datetime) -> Occurrence | None:
        """When an event is next (or on right now), up to five years ahead. None if it's
        over, deleted, or its calendar is hidden or not loaded."""
        cal = self.calendars.get(calendar_uid)
        group = cal.items.get(uid) if cal and cal.visible else None
        if not group:
            return None
        self._check_expansion_zone()
        start = now
        for year in range(now.year + 1, min(now.year + 6, 9999)):  # most are in the first
            end = datetime(year, 12, 31)
            later = [o for o in self._group_occurrences(cal, group, start, end) if o.end > now]
            if later:
                return min(later, key=lambda o: o.start)
            start = end
        return None

    def search(self, text: str, around: datetime, limit: int = 100) -> list[Occurrence]:
        """Events in visible calendars whose title, location or notes contain text.

        Each event appears once, as its next occurrence after around (or its
        most recent one, if it's over): upcoming first, then past, newest first.
        """
        words = text.casefold().split()
        if not words:
            return []
        self._check_expansion_zone()
        start, end = around - timedelta(days=365), around + timedelta(days=730)
        upcoming, past = [], []  # (start, calendar, what's there then)
        for cal in self.calendars.values():
            if not cal.visible:
                continue
            found = dict.fromkeys(uid for text, uid in cal.searchable() if all(w in text for w in words))
            for uid in found:
                it = self._nearest(cal, cal.items[uid], around, start, end)
                if it is not None:
                    (upcoming if it.end > around else past).append((it.start, cal, it))
        upcoming.sort(key=lambda found: found[0])
        past.sort(key=lambda found: found[0], reverse=True)
        return [_once(cal, it) if isinstance(it, Event) else it for _s, cal, it in (upcoming + past)[:limit]]

    def _nearest(self, cal: Calendar, group: dict, around: datetime, start, end) -> Event | Occurrence | None:
        """Of what overlaps [start, end), the next after around, or else the last. An event
        that doesn't repeat is given as it is: a search can find thousands, and shows a few."""
        master = group.get(None)
        if master and len(group) == 1 and not master[1].repeats:
            ev = master[1]
            return ev if overlaps(ev.start, ev.end, start, end) else None
        since = around
        for days in (35, 370, 730):  # most repeat soon: then there's no need to look further
            until = min(around + timedelta(days=days), end)
            later = [o for o in self._group_occurrences(cal, group, since, until) if o.end > around]
            if later:
                return min(later, key=lambda o: o.start)
            since = until
        return max(self._group_occurrences(cal, group, start, end), key=lambda o: o.start, default=None)

    def used_before(self, typed: str, limit: int = 3) -> list[Event]:
        """The latest events, in calendars you can add to, whose title begins like what's
        typed: one for each title, newest first."""
        starts = as_starts(typed)
        latest: dict[str, Event] = {}
        for cal in self.writable_calendars():
            if not cal.visible:
                continue
            for title, (words, ev) in cal.by_title().items():
                if all(start in words for start in starts):
                    known = latest.get(title)
                    if known is None or ev.start > known.start:
                        latest[title] = ev
        return sorted(latest.values(), key=lambda ev: ev.start, reverse=True)[:limit]

    def suggest(self, text: str) -> str | None:
        """For a search that found nothing: the same words spelled like ones in the
        titles of visible events, or None."""
        known = {
            word.strip(".,:;!?()“”\"'")
            for cal in self.calendars.values()
            if cal.visible
            for group in cal.items.values()
            for _comp, ev in group.values()
            for word in ev.title.casefold().split()
        }
        words = text.casefold().split()
        better = [
            w if w in known else next(iter(difflib.get_close_matches(w, known, 1, 0.75)), w) for w in words
        ]
        return " ".join(better) if better != words else None

    # -- writing --------------------------------------------------------------------
    #
    # Each change is planned on the UI thread (reading the live cache) and returns
    # an operation that only talks to the calendar service. Operations run on a
    # background worker (see run) so slow online calendars never block the UI.
    # The plain methods (create, save, …) run them immediately, for tests and scripts.

    def run(self, op: Callable[[], object], on_done: Callable[[object, GLib.Error | None], None]):
        """Run op on the worker; call on_done(result, error) on the UI thread."""
        self._pending += 1
        self.notify("busy")

        def finish(future):
            error = future.exception()
            result = None if error else future.result()
            GLib.idle_add(self._finish, on_done, result, error)

        self._worker.submit(op).add_done_callback(finish)

    def _finish(self, on_done, result, error) -> bool:
        self._pending -= 1
        self.notify("busy")
        if isinstance(error, OSError):  # Din's own files: disk full, permissions…
            error = GLib.Error.new_literal(Gio.io_error_quark(), str(error), int(Gio.IOErrorEnum.FAILED))
        elif error is not None and not isinstance(error, GLib.Error):
            # A bug: let it show, and tell the caller too, or it would wait forever.
            traceback.print_exception(error)
            error = GLib.Error.new_literal(
                Gio.io_error_quark(), str(error) or type(error).__name__, int(Gio.IOErrorEnum.FAILED)
            )
        on_done(result, error)
        if self._changed_timer and self._file_changed and not self._pending:
            GLib.source_remove(self._changed_timer)
            self._emit_changed()  # after on_done, which knows what the change was
        return GLib.SOURCE_REMOVE

    @property
    def starting(self) -> bool:
        """Still reading Din's own calendars, or copying Evolution's the first time."""
        return self.asking or not self._local_ready or not self._registry_settled or bool(self._migrating)

    @property
    def settled(self) -> bool:
        """It's known whether there are calendars of Evolution."""
        return self._registry_settled

    @property
    def writing(self) -> bool:
        """Changes (or files to read) are still waiting for the worker."""
        return self._pending > 0

    @GObject.Property(type=bool, default=False)
    def busy(self) -> bool:
        """Writing, or still loading a calendar."""
        return (
            self._pending > 0
            or not self._local_ready
            or not self._registry_settled
            or any(
                not c.loaded and not c.error for c in (*self.calendars.values(), *self.task_lists.values())
            )
        )

    @staticmethod
    def _add_zones(client: ECal.Client, zones: Iterable[I.Timezone | None]) -> None:
        for zone in zones:
            if zone is not None and zone.get_tzid() != "UTC":
                try:
                    client.add_timezone_sync(zone, None)
                except GLib.Error:
                    pass

    def batch(self, calendar_uids: list[str]):
        """For the worker, once: "with batch:" around several operations on these calendars.
        Each of Din's own files is written once, at the end, or not at all if one of
        them fails. The calendar given last is written first, so when moving an event,
        name the one it leaves first: the event is saved in its new place before it's
        taken out of the old one. What leaves an Evolution calendar for one of the files
        (_take_out) is only taken out once they are written."""
        cals = [self.calendar(uid) for uid in dict.fromkeys(calendar_uids)]
        return self._batch([cal.client for cal in cals if cal is not None and cal.client is not None])

    @contextmanager
    def _batch(self, clients: list):
        outermost = self._leaving is None
        if outermost:
            self._leaving = []
        try:
            with ExitStack() as stack:
                for client in clients:
                    stack.enter_context(getattr(client, "batch", nullcontext)())
                yield
            if outermost:
                leaving, self._leaving = self._leaving, None
                self._finish_leaving(leaving)
        finally:
            if outermost:
                self._leaving = None

    def _take_out(self, client, uid: str, put_back: Callable[[], None]) -> None:
        """On the worker, in a batch: an event that's stored elsewhere now. put_back: takes it
        out there again, if it can't be taken out here."""
        if self._leaving is None or hasattr(client, "batch"):  # a file changes with the others
            client.remove_object_sync(uid, None, ECal.ObjModType.ALL, FLAGS, None)
        else:
            self._leaving.append((client, uid, put_back))

    def _finish_leaving(self, leaving: list) -> None:
        """The files are written. Whatever goes wrong now, every event is still stored: in
        doubt in both places, rather than in none. It's only certain that an event wasn't
        taken out in a calendar on this computer: a server may have done it without its
        answer arriving, and Evolution's copy still has it until the next sync."""
        for n, (client, uid, _put_back) in enumerate(leaving):
            try:
                client.remove_object_sync(uid, None, ECal.ObjModType.ALL, FLAGS, None)
            except GLib.Error as e:
                if not self._stored(client, uid):
                    continue  # it's gone all the same
                # A task stays with its steps: once one has left, they're all in the new place.
                if n == 0 and _on_this_computer(client):
                    for _client, _uid, put_back in leaving:
                        put_back()
                    raise
                raise InBothError(e.message, e.domain, e.code) from e

    def plan_create(self, calendar_uid: str, ev: Event) -> Callable[[], str]:
        client = self.calendars[calendar_uid].client
        comp = ical.component_from_event(ev, me=self.calendars[calendar_uid].email or None)
        zones = [ical.zone_of(ev)] if not ev.all_day else []

        def op() -> str:
            self._add_zones(client, zones)
            return client.create_object_sync(comp, FLAGS, None)[1]

        return op

    def plan_save(self, occ: Occurrence, edited: Event, scope: str) -> Callable[[], str | None]:
        """Store edited, which describes occ with new values. The operation returns the
        UID of the event it adds (when the following occurrences become their own), which
        undoing the change has to remove."""
        cal = self.calendars[occ.event.calendar]
        if scope == Scope.FUTURE and occ.is_instance and self.is_first(occ):
            scope = Scope.ALL  # from the first on: that's all of them
        if edited.calendar and edited.calendar != cal.uid and scope == Scope.ALL:
            return self._plan_move_to_calendar(occ, edited, cal)
        client, me = cal.client, cal.email or None
        alone = None  # occ, if it was changed on its own before: it stays different from the others
        if scope != Scope.THIS and self._changed_alone(occ):
            alone = self._alone(occ, edited, me)
            occ, edited = self._for_the_others(occ, edited)
        zones = [ical.zone_of(edited)] if not edited.all_day else []
        if not occ.is_instance:
            comp, mod = ical.component_from_event(edited, occ.event.raw, me=me), ECal.ObjModType.ALL
        elif scope == Scope.ALL:
            # Shift the whole series by however far this occurrence was moved.
            master = self.series(occ)
            self._move_series(occ, edited, whole=True)
            comp = ical.component_from_event(edited, master.raw, me=me)
            _keep_exdates(master.raw, comp, cal.resolve_zone)
            mod = ECal.ObjModType.ALL
        else:
            base = (
                occ.event.raw
                if occ.event.raw.get_first_property(I.PropertyKind.RECURRENCEID_PROPERTY)
                else self.series(occ).raw
            )
            if scope == Scope.FUTURE:
                self._move_series(occ, edited, whole=False)
            comp = ical.component_from_event(edited, base, me=me)
            if scope == Scope.THIS:
                ical.strip_recurrence(comp)
            ical.set_recurrence_id(comp, ical.rid_time(occ.rid))
            mod = MOD_TYPES[scope]
        if scope == Scope.FUTURE and occ.is_instance:
            return self._plan_split(occ, comp, cal, zones, alone)
        if occ.is_instance and scope == Scope.ALL and ical.is_recurring(comp):
            return self._plan_whole(occ, comp, cal, zones, alone)

        def op() -> None:
            self._add_zones(client, zones)
            client.modify_object_sync(comp, mod, FLAGS, None)

        return op

    def _plan_whole(
        self, occ: Occurrence, comp: I.Component, cal: Calendar, zones: list, alone: I.Component | None
    ) -> Callable[[], None]:
        """The series becomes comp, and occ, if it's different from the others, alone. Others
        that were changed on their own keep taking the place of theirs: Din's own files see to
        that (see localstore.py), Evolution doesn't."""
        batch, uid, was = self.batch([cal.uid]), occ.event.uid, self.series(occ).raw.clone()
        client = cal.client

        def op() -> None:
            with batch:
                self._add_zones(client, zones)
                changed = self._changed_ones(cal, was, comp, alone)
                there = [c for c in self._stored(client, uid) if not c.get_recurrenceid().is_null_time()]
                stay = {self._rid_key(cal, c) for c in there} == {self._rid_key(cal, c) for c in changed}
                if alone is None and (stay or hasattr(client, "batch")):
                    client.modify_object_sync(comp, ECal.ObjModType.ALL, FLAGS, None)
                else:
                    self._replace(client, {uid: [comp, *changed]})

        return op

    def _changed_ones(
        self, cal: Calendar, was: I.Component, comp: I.Component, alone: I.Component | None
    ) -> list[I.Component]:
        """On the worker: the occurrences that were changed on their own, for the series comp,
        which was was when this was planned. alone: one of them, changed as well. They're read
        as they're stored now: they, or the whole series, may have changed since."""
        stored, resolve = [c.clone() for c in self._stored(cal.client, was.get_uid())], cal.resolve_zone
        found = [c for c in stored if not c.get_recurrenceid().is_null_time()]
        now = next((c for c in stored if c.get_recurrenceid().is_null_time()), was)
        mine = []
        if alone is not None:
            there, moved = alone.clone(), alone.clone()
            ical.move_recurrence_ids([there], was, now, resolve)  # which one it is by now
            ical.move_recurrence_ids([moved], was, comp, resolve)
            key, mine = self._rid_key(cal, there), [moved]
            found = [c for c in found if self._rid_key(cal, c) != key]
        ical.move_recurrence_ids(found, now, comp, resolve)
        return [*found, *mine]

    def _changed_alone(self, occ: Occurrence) -> bool:
        """Is occ one of a series, and different from the others?"""
        return (
            occ.is_instance
            and self.series(occ) is not occ.event
            and occ.event.raw.get_first_property(I.PropertyKind.RECURRENCEID_PROPERTY) is not None
        )

    @staticmethod
    def _alone(occ: Occurrence, edited: Event, me: str | None) -> I.Component:
        """occ as edited, for itself."""
        comp = ical.component_from_event(edited, occ.event.raw, me=me)
        ical.strip_recurrence(comp)
        ical.set_recurrence_id(comp, ical.rid_time(occ.rid))
        return comp

    def _for_the_others(self, occ: Occurrence, edited: Event) -> tuple[Occurrence, Event]:
        """occ was changed on its own before, and is changed again, now with others of its
        series. Those get only what was changed now, not what made occ different. Returns occ
        as the series has it, and that with the changes."""
        series, was = self.series(occ).load_people(), occ.event.load_people()
        start = ical.to_local(ical.rid_time(occ.rid))
        plain = Occurrence(series, start, start + series.duration, occ.rid, occ.color)
        out = replace(edited)
        for names in TOGETHER:
            if all(_same(getattr(edited, name), getattr(was, name)) for name in names):
                for name in names:
                    setattr(out, name, getattr(series, name))
        if edited.all_day != was.all_day:
            days = edited.start.date() - occ.start.date()
            out.start = datetime.combine(start.date() + days, edited.start.time())
            out.end = out.start + edited.duration
            return plain, out
        out.all_day = series.all_day
        if (edited.tzid or ical.local_tzid()) == (was.tzid or ical.local_tzid()) or series.all_day:
            out.tzid, out.zone = series.tzid, series.zone
        if series.all_day:  # the others have no time, so only another day moves them
            out.start = start + (edited.start.date() - occ.start.date())
        else:
            out.start = start + (edited.start - occ.start)
        longer = edited.duration != occ.end - occ.start and was.all_day == series.all_day
        out.end = out.start + (edited.duration if longer else series.duration)
        return plain, out

    def still_there(self, occ: Occurrence, scope: str) -> bool:
        """After other changes: can this one still be made? Moving a series, or the rest of
        it, goes by where occ was: once that has moved, it would move twice."""
        cal = self.calendar(occ.event.calendar)
        if cal is None or occ.event.uid not in cal.items:
            return False
        if scope == Scope.THIS or not occ.is_instance:
            return True
        there = self.occurrences(occ.start, occ.start + timedelta(minutes=1), [cal])
        return any(o.key == occ.key for o in there)

    def _move_series(self, occ: Occurrence, edited: Event, whole: bool) -> None:
        """edited is occ with new values: make it stand for the whole series, or for the one
        that begins at occ. On another day, the rule goes along (every Wednesday becomes
        every Thursday), unless it was changed too."""
        master, duration = self.series(occ), edited.duration
        # By the clock where the event is: here, daylight saving can start on another day.
        old, new = _own_time(occ.start, master), _own_time(edited.start, edited)
        start = new
        if whole:
            began = _own_time(master.start, master)
            start = began + (new - old)
        if old.date() != new.date() and edited.same_rule(master):
            edited.move_rule((new.date() - old.date()).days, new.date())
            if whole:
                start = _first_after_move(edited, began, old, new) or start
        edited.start = start if edited.all_day else ical.from_zone(start, edited.tzid, edited.zone)
        edited.end = edited.start + duration

    def is_first(self, occ: Occurrence) -> bool:
        """Does its series begin with occ?"""
        cal, kind = self.calendars[occ.event.calendar], I.PropertyKind.DTSTART_PROPERTY
        start, _tzid = ical.prop_time(self.series(occ).raw, kind, cal.resolve_zone)
        return start is not None and ical.time_key(start) == ical.time_key(ical.rid_time(occ.rid))

    def _plan_split(
        self, occ: Occurrence, comp: I.Component, cal: Calendar, zones: list, alone: I.Component | None
    ):
        """This and the following occurrences become an event of their own. Done in two
        steps here, not by the calendar, so that its UID is known. alone: the first one, if
        it's different from the others."""
        master, client, uid = self.series(occ).raw.clone(), cal.client, occ.event.uid
        rid = ical.rid_in_series(ical.rid_time(occ.rid), master, cal.resolve_zone)
        batch, changed = self.batch([cal.uid]), self._changed_from(occ)
        ical.set_recurrence_id(comp, rid)

        def op() -> str:
            now = datetime.now()
            if ical.too_many(master, now, now + timedelta(days=366)):
                raise GLib.Error("This event repeats too often to split")
            future = ical.split_series(comp, rid, master, cal.resolve_zone)
            with batch:
                self._add_zones(client, zones)
                if alone is not None and ical.is_recurring(future):
                    start, _tzid = ical.prop_time(future, I.PropertyKind.DTSTART_PROPERTY, cal.resolve_zone)
                    new = future.get_uid()
                    alone.set_uid(new)
                    ical.set_recurrence_id(alone, start)
                    self._replace(client, {new: [future, alone]})
                else:
                    new = client.create_object_sync(future, FLAGS, None)[1]
                try:
                    self._cut_series(cal, uid, ical.rid_string(rid), changed)
                except GLib.Error:
                    client.remove_object_sync(new, None, ECal.ObjModType.ALL, FLAGS, None)
                    raise
            return new

        return op

    def _plan_move_to_calendar(self, occ: Occurrence, edited: Event, old: Calendar):
        new = self.calendars[edited.calendar]
        master, me = self.series(occ), new.email or None
        alone = self._alone(occ, edited, me) if self._changed_alone(occ) else None
        if alone is not None:
            occ, edited = self._for_the_others(occ, edited)
        if occ.is_instance:
            self._move_series(occ, edited, whole=True)
        comp = ical.component_from_event(edited, master.raw, me=me)
        _keep_exdates(master.raw, comp, old.resolve_zone)
        uid, series = occ.event.uid, master.raw.clone()
        own = [] if edited.all_day else [ical.zone_of(edited)]  # it may have been given another
        batch = self.batch([old.uid, new.uid])

        def op() -> None:
            with batch:
                extras = self._changed_ones(old, series, comp, alone)
                zones = [old.resolve_zone(tzid) for c in (comp, *extras) for tzid in tzids_of(c)]
                self._add_zones(new.client, [*zones, *own])
                put_back = self._replace(new.client, {uid: [comp, *extras]})  # there may be a copy
                self._take_out(old.client, uid, partial(put_back, uid))

        return op

    def _removed_scope(self, occ: Occurrence, scope: str) -> str:
        """From the first occurrence on, or for an event that doesn't repeat: all of it."""
        if not occ.is_instance or (scope == Scope.FUTURE and self.is_first(occ)):
            return Scope.ALL
        return scope

    def plan_remove(self, occ: Occurrence, scope: str) -> Callable[[], None]:
        cal = self.calendars[occ.event.calendar]
        client, uid = cal.client, occ.event.uid
        scope = self._removed_scope(occ, scope)
        changed = self._changed_from(occ) if scope == Scope.FUTURE else []
        if scope == Scope.ALL:
            rid, mod = None, ECal.ObjModType.ALL
        else:
            rid, mod = ical.rid_string(ical.rid_time(occ.rid)), MOD_TYPES[scope]
        if scope == Scope.FUTURE:
            return lambda: self._cut_series(cal, uid, rid, changed)
        return lambda: client.remove_object_sync(uid, rid, mod, FLAGS, None)

    def _changed_from(self, occ: Occurrence) -> list[str]:
        """The occurrences changed on their own from occ on, by recurrence id."""
        cal, key, found = self.calendars[occ.event.calendar], ical.time_key(ical.rid_time(occ.rid)), []
        for comp in cal.components(occ.event.uid):
            rid, _tzid = ical.prop_time(comp, I.PropertyKind.RECURRENCEID_PROPERTY, cal.resolve_zone)
            if rid is not None and not rid.is_null_time() and ical.time_key(rid) >= key:
                found.append(ical.rid_string(comp.get_recurrenceid()))
        return found

    def _cut_series(self, cal: Calendar, uid: str, rid: str, changed: list[str]) -> None:
        """On the worker: the series ends before rid. Evolution also removes the later
        occurrences that were changed on their own, but doesn't tell: they'd stay on screen."""
        cal.client.remove_object_sync(uid, rid, ECal.ObjModType.THIS_AND_FUTURE, FLAGS, None)
        GLib.idle_add(self._forget, cal, [ECal.ComponentId.new(uid, one) for one in changed])

    # -- recently deleted ---------------------------------------------------------

    def plan_keep(self, occ: Occurrence, scope: str) -> Callable[[], Deleted]:
        """What plan_remove(occ, scope) takes away, to be restored later (trash.py)."""
        cal, scope = self.calendars[occ.event.calendar], self._removed_scope(occ, scope)
        stored = [c.clone() for c in cal.components(occ.event.uid)]
        if scope == Scope.ALL:
            return lambda: self._deleted(cal, stored, occ.event.uid)
        master = self.series(occ)
        if scope == Scope.THIS:
            changed = bool(occ.event.raw.get_first_property(I.PropertyKind.RECURRENCEID_PROPERTY))
            if changed:
                one = occ.event.raw.clone()
            else:
                shown = occ.event.clone(start=occ.start, end=occ.end)
                one = ical.component_from_event(shown, master.raw, me=cal.email or None)
                ical.strip_recurrence(one)
                ical.set_recurrence_id(one, ical.rid_time(occ.rid))
            return lambda: self._deleted(cal, [one], occ.event.uid, one=True, changed=changed)
        # This and following: a series of its own, that begins here as the rule has it
        # (not as this occurrence was changed), with the later changed occurrences.
        at = ical.rid_in_series(ical.rid_time(occ.rid), master.raw, cal.resolve_zone)
        start = ical.to_local(at)
        first = Occurrence(master, start, start + master.duration, at)
        rest = master.clone(start=first.start, end=first.end)
        self._move_series(first, rest, whole=False)
        comp = ical.component_from_event(rest, master.raw, me=cal.email or None)
        ical.set_recurrence_id(comp, at)
        raw, key = master.raw.clone(), ical.time_key(at)

        def keep() -> Deleted:
            now = datetime.now()
            if ical.too_many(raw, now, now + timedelta(days=366)):
                raise GLib.Error("This event repeats too often to split")
            future = ical.split_series(comp, at, raw, cal.resolve_zone)
            comps = [future]
            for other in stored:
                rid, _tzid = ical.prop_time(other, I.PropertyKind.RECURRENCEID_PROPERTY, cal.resolve_zone)
                if rid is not None and not rid.is_null_time() and ical.time_key(rid) >= key:
                    other.set_uid(future.get_uid())
                    comps.append(other)
            return self._deleted(cal, comps, future.get_uid())

        return keep

    def plan_keep_task(self, task: Task) -> Callable[[], Deleted]:
        cal = self.task_lists[task.list]
        stored = [c.clone() for uid in self.task_uids(task) for c in cal.components(uid)]
        return lambda: self._deleted(cal, stored, task.uid)

    @staticmethod
    def _deleted(cal: Calendar, comps: list[I.Component], uid: str, **what: bool) -> Deleted:
        # Zones every computer knows are left out: only their names are needed.
        tzids = {tzid for comp in comps for tzid in tzids_of(comp)}
        zones = [cal.resolve_zone(tzid) for tzid in tzids if ical.builtin_zone(tzid) is None]
        text = ical.calendar_text(comps, [zone for zone in zones if zone])
        kind = trash.TASK if cal.kind == "tasks" else trash.EVENT
        return Deleted(text, kind, cal.uid, cal.name, cal.color, uid, **what)

    def plan_undelete(self, entry: Deleted, calendar_uid: str) -> tuple[Callable[[], None], list]:
        """Bring entry back, in a calendar that may be another one, with what undoing that
        needs. An occurrence goes back into its series if that still has a place for it;
        nothing changed since is lost. Raises FileExistsError if the event is there
        already, and ValueError if entry can't be read."""
        cal = self.calendar(calendar_uid)
        client = cal.client
        comps, zones, resolve = ical.read_kept(entry.text)
        snapshot = (calendar_uid, entry.uid, [])
        if entry.one:
            rid, _tzid = ical.prop_time(comps[0], I.PropertyKind.RECURRENCEID_PROPERTY, resolve)
            stored = cal.components(entry.uid) if calendar_uid == entry.calendar else []
            series = None
            if rid is not None and stored and stored[0].get_recurrenceid().is_null_time():
                series = ical.with_occurrence(stored[0], rid, cal.resolve_zone)
            if series is not None:
                snapshot = self.snapshot(calendar_uid, entry.uid)

                def back() -> None:
                    with self.batch([calendar_uid]):
                        client.modify_object_sync(series, ECal.ObjModType.ALL, FLAGS, None)
                        if entry.changed:
                            client.modify_object_sync(comps[0], ECal.ObjModType.THIS, FLAGS, None)

                return back, [snapshot]
            uid = str(uuid.uuid4())  # on its own
            comps[0].set_uid(uid)
            ical.remove_all(comps[0], I.PropertyKind.RECURRENCEID_PROPERTY)
            snapshot = (calendar_uid, uid, [])
        elif cal.components(entry.uid):
            raise FileExistsError(entry.uid)

        def op() -> None:
            with self.batch([calendar_uid]):
                for zone in zones:
                    try:
                        client.add_timezone_sync(zone, None)
                    except GLib.Error:
                        pass
                self._put(client, comps)

        steps = {comp.get_uid() for comp in comps} - {snapshot[1]}
        return op, [snapshot, *((calendar_uid, uid, []) for uid in steps)]

    @staticmethod
    def _put(client, comps: list[I.Component]) -> None:
        """Store an event with its changed occurrences, the series first (or a task and its steps)."""
        for comp in comps:
            if comp.get_recurrenceid().is_null_time():
                client.create_object_sync(comp, FLAGS, None)
            else:
                client.modify_object_sync(comp, ECal.ObjModType.THIS, FLAGS, None)

    def create(self, calendar_uid: str, ev: Event) -> str:
        return self.plan_create(calendar_uid, ev)()

    def save(self, occ: Occurrence, edited: Event, scope: str) -> str | None:
        return self.plan_save(occ, edited, scope)()

    def remove(self, occ: Occurrence, scope: str) -> None:
        self.plan_remove(occ, scope)()

    # -- tasks ----------------------------------------------------------------------

    def tasks(self) -> list[Task]:
        """Tasks from visible task lists: open ones by due date, then finished ones."""
        out = [task for tl in self.task_lists.values() if tl.visible for task in tl.with_steps()]
        far = datetime.max

        def due_key(t: Task):
            if t.due is None:
                return far
            return t.due if isinstance(t.due, datetime) else datetime.combine(t.due, datetime.min.time())

        out.sort(key=lambda t: (t.done, due_key(t), t.priority or 10, t.title.casefold()))
        return out

    def writable_task_lists(self) -> list[Calendar]:
        return sorted(
            (t for t in self.task_lists.values() if t.client and not t.readonly),
            key=lambda t: (t.account, t.name.lower()),
        )

    def plan_create_task(self, list_uid: str, task: Task) -> Callable[[], str]:
        client = self.task_lists[list_uid].client
        comp = ical.component_from_task(task)
        uid = comp.get_uid()
        steps = [ical.component_from_task(step) for step in numbered(task.steps, uid)]

        def op() -> str:
            with self.batch([list_uid]):
                stored = client.create_object_sync(comp, FLAGS, None)[1]
                for step in steps:
                    client.create_object_sync(step, FLAGS, None)
            return stored or uid

        return op

    def plan_save_task(self, task: Task) -> Callable[[], None]:
        old = self.task_lists[task.list]
        target = self.task_lists.get(task.new_list or task.list, old)
        there = {uid for uid in self.task_uids(task) if uid in old.items}
        # A new step without a title is left out. Other apps' tasks may have none: those stay.
        comps = [
            ical.component_from_task(t, t.raw)
            for t in (task, *numbered(task.steps, task.uid))
            if t.title or t.uid in there
        ]
        batch = self.batch([old.uid, target.uid])

        def op() -> None:
            with batch:
                kept = {comp.get_uid() for comp in comps}
                if target is not old:
                    new = {comp.get_uid(): [comp] for comp in comps} | {uid: [] for uid in there - kept}
                    put_back = self._replace(target.client, new)
                    for uid in there:
                        self._take_out(old.client, uid, partial(put_back, uid))
                    return
                for comp in comps:
                    if comp.get_uid() not in there:
                        old.client.create_object_sync(comp, FLAGS, None)
                    elif comp.get_uid() == task.uid or comp.as_ical_string() != before[comp.get_uid()]:
                        old.client.modify_object_sync(comp, ECal.ObjModType.ALL, FLAGS, None)
                for uid in there - kept:
                    old.client.remove_object_sync(uid, None, ECal.ObjModType.ALL, FLAGS, None)

        before = {uid: old.items[uid][None][0].as_ical_string() for uid in there if None in old.items[uid]}
        return op

    def task_uids(self, task: Task) -> list[str]:
        """The stored task and its steps, as they are now, and the steps task has."""
        now = next((t for t in self.task_lists[task.list].with_steps() if t.uid == task.uid), task)
        return list(dict.fromkeys([task.uid, *(s.uid for s in (*now.steps, *task.steps))]))

    def task_snapshots(self, task: Task) -> list[tuple[str, str, list[str]]]:
        """What undoing a change to a task and its steps needs."""
        uids = self.task_uids(task)
        snaps = [self.snapshot(task.list, uid) for uid in uids]
        if task.new_list:
            snaps += [self.snapshot(task.new_list, uid) for uid in uids]
        return snaps

    def plan_remove_task(self, task: Task) -> Callable[[], None]:
        old = self.task_lists[task.list]
        uids = [uid for uid in self.task_uids(task) if uid in old.items]
        batch = self.batch([old.uid])

        def op() -> None:
            with batch:
                for uid in uids:
                    old.client.remove_object_sync(uid, None, ECal.ObjModType.ALL, FLAGS, None)

        return op

    # -- undo snapshots ----------------------------------------------------------

    def snapshot(self, calendar_uid: str, uid: str) -> tuple[str, str, list[str]]:
        """Everything stored for one event (series plus edited instances): nothing in a
        calendar that's gone."""
        cal = self.calendar(calendar_uid)
        comps = cal.components(uid) if cal is not None else []
        return (calendar_uid, uid, [comp.as_ical_string() for comp in comps])

    def plan_restore(self, snap: tuple[str, str, list[str]]) -> Callable[[], None]:
        calendar_uid, uid, texts = snap
        cal = self.calendar(calendar_uid)
        if cal is None or cal.client is None:
            return lambda *_args: None  # its calendar is gone
        client = cal.client

        def op(put_back: Callable[[], None] = lambda: None) -> None:
            if not texts:
                if self._stored(client, uid):
                    self._take_out(client, uid, put_back)
                return
            comps = [I.Component.new_from_string(text) for text in texts]
            self._replace(client, {uid: comps})

        return op

    def _replace(self, client, new: dict[str, list[I.Component]]) -> Callable[[str], None]:
        """On the worker: a calendar has these parts of each event (none: not the event) in
        place of what it had. If that fails, it has what it had. Returns what puts one of
        them back later."""
        there = {uid: [comp.clone() for comp in self._stored(client, uid)] for uid in new}

        def put_back(uid: str) -> None:
            self._write(client, uid, there[uid])

        try:
            # New ones first: a full server then refuses before anything there has changed.
            for uid, comps in sorted(new.items(), key=lambda item: (bool(there[item[0]]), not item[1])):
                self._write(client, uid, comps)
        except GLib.Error:
            for uid in [] if hasattr(client, "batch") else new:  # a file: all or nothing anyway
                try:
                    put_back(uid)
                except GLib.Error as e:
                    print(f"Din: couldn't put an event back: {e.message}", file=sys.stderr)
            raise
        return put_back

    def _write(self, client, uid: str, comps: list[I.Component]) -> None:
        """On the worker: one event as in comps, the series (or a single event) first. On a
        server it's changed in place: one that stops answering never leaves it without either.
        On this computer it's put in anew, as Evolution doesn't report every change in place."""
        there = self._stored(client, uid)
        on_a_server = not hasattr(client, "batch") and not _on_this_computer(client)
        # What's stored for a server is Evolution's copy: when an answer was lost, the server
        # may have something else, so it's sent anyway.
        same = [c.as_ical_string() for c in there] == [c.as_ical_string() for c in comps]
        if same and not (on_a_server and comps):
            return
        if not (on_a_server and _is_whole(there) and _is_whole(comps)):
            if there:
                client.remove_object_sync(uid, None, ECal.ObjModType.ALL, FLAGS, None)
            self._put(client, comps)
            return
        series, *changed = comps
        client.modify_object_sync(series, ECal.ObjModType.ALL, FLAGS, None)
        for comp in changed:
            client.modify_object_sync(comp, ECal.ObjModType.THIS, FLAGS, None)
        kept = {ical.rid_string(comp.get_recurrenceid()) for comp in changed}
        extra = [rid for comp in there[1:] if (rid := ical.rid_string(comp.get_recurrenceid())) not in kept]
        for rid in extra:
            client.remove_object_sync(uid, rid, ECal.ObjModType.ONLY_THIS, FLAGS, None)
        if extra:  # which also took those days out of the series
            client.modify_object_sync(series, ECal.ObjModType.ALL, FLAGS, None)

    @staticmethod
    def _stored(client, uid: str) -> list[I.Component]:
        """On the worker: an event as its calendar has it now. What's on screen can lag
        behind an online calendar."""
        try:
            comps = client.get_objects_for_uid_sync(uid, None)[1]
        except GLib.Error as e:
            if (e.domain, e.code) == NOT_FOUND:
                return []
            raise
        comps = [c.get_icalcomponent() if isinstance(c, ECal.Component) else c for c in comps]
        return sorted(comps, key=lambda comp: not comp.get_recurrenceid().is_null_time())

    def note(self, snaps: list, left: dict[str, str]) -> None:
        """On the worker: write down how these events are now that Din has changed them."""
        for calendar, uid in {snap[:2] for snap in snaps}:
            cal = self.calendar(calendar)
            if cal is not None and cal.client is not None:
                try:
                    left[name_of(calendar, uid)] = ical.gist(self._stored(cal.client, uid), cal.resolve_zone)
                except (GLib.Error, ValueError, TypeError):  # not known, then
                    left.pop(name_of(calendar, uid), None)

    def plan_restore_all(
        self, snaps: list, left: dict[str, str] | None = None, anyway: bool = True
    ) -> Callable[[], list]:
        """Restore several snapshots; Din's own files are written once per calendar. The
        operation returns how things were just before, as snapshots: to redo it. Unless
        anyway, it raises ChangedError when one isn't as Din left it (see note)."""
        left = {} if left is None else left
        ops = [self.plan_restore(snap) for snap in snaps]
        batch = self.batch([snap[0] for snap in snaps])
        there = [(cal, *snap[:2]) for snap in snaps if (cal := self.calendar(snap[0])) and cal.client]

        def op() -> list:
            with batch:
                before = [
                    (calendar, uid, [c.as_ical_string() for c in self._stored(cal.client, uid)])
                    for cal, calendar, uid in there
                ]
                if not anyway:
                    for cal, calendar, uid in there:
                        known = left.get(name_of(calendar, uid))
                        if known and known != ical.gist(self._stored(cal.client, uid), cal.resolve_zone):
                            raise ChangedError("It has changed since")
                for restore, (_calendar, uid, _texts) in zip(ops, snaps, strict=True):
                    restore(partial(self._undo_elsewhere, before, uid))
            self.note(snaps, left)
            return before

        return op

    def _undo_elsewhere(self, before: list, uid: str) -> None:
        """An event couldn't be taken out of its calendar: the others have it as before."""
        for snap in before:
            if snap[1] == uid and isinstance(self.calendar(snap[0]), LocalCalendar):
                self.restore(snap)

    def restore(self, snap: tuple[str, str, list[str]]) -> None:
        self.plan_restore(snap)()

    # -- import / export ---------------------------------------------------------

    def export_text(self, calendars: list[Calendar]) -> str:
        comps, zones = [], []
        for cal in calendars:
            for comp in cal.components():
                comps.append(comp)
                _t, tzid = ical.prop_time(comp, I.PropertyKind.DTSTART_PROPERTY, cal.resolve_zone)
                if tzid and tzid != "UTC":
                    zones.append(cal.resolve_zone(tzid))
        return ical.calendar_text(comps, zones)

    def plan_import(self, calendar_uid: str, text: str) -> ImportPlan:
        """Raises ValueError (on the UI thread) if text isn't an iCalendar file.

        Events the calendar already has (restoring a backup, say) are replaced, so
        the plan keeps their current version: undoing the import brings them back,
        and removes the events it added."""
        cal = self.calendars[calendar_uid]
        client = cal.client
        events, vtimezones = ical.parse_calendar(text)
        # Events first, then individually edited instances of them. Events the
        # calendar already has (say, restoring a backup) are updated instead.
        masters = [c for c in events if c.get_recurrenceid().is_null_time()]
        instances = [c for c in events if not c.get_recurrenceid().is_null_time()]
        stored = {c.get_uid() for c in cal.components()}
        known = [c for c in masters if c.get_uid() in stored]
        new = [c for c in masters if c.get_uid() not in stored]
        every, this = ECal.ObjModType.ALL, ECal.ObjModType.THIS
        touched = sorted({c.get_uid() for c in events})
        snapshots = [
            self.snapshot(calendar_uid, uid) if uid in stored else (calendar_uid, uid, []) for uid in touched
        ]
        replaced = len({c.get_uid() for c in events if c.get_uid() in stored})

        def op(plan: ImportPlan) -> int:
            with getattr(client, "batch", nullcontext)():
                return send(plan)

        def send(plan: ImportPlan) -> int:
            done = [0, 0]  # components sent, of them events (not edited occurrences)
            for vtz in vtimezones:
                zone = I.Timezone.new()
                if zone.set_component(vtz):
                    try:
                        client.add_timezone_sync(zone, None)
                    except GLib.Error:
                        pass

            # In batches: one at a time is slow, as a calendar may save after each.
            # If a batch fails, its events go one by one.
            def in_batches(comps, send_batch, send_one, whole_events=True):
                for i in range(0, len(comps), IMPORT_BATCH):
                    if plan.stop.is_set():
                        return
                    batch = comps[i : i + IMPORT_BATCH]
                    try:
                        send_batch(batch)
                    except GLib.Error:
                        for comp in batch:
                            send_one(comp)
                    done[0] += len(batch)
                    done[1] += len(batch) if whole_events else 0
                    if plan.progress:
                        plan.progress(done[0], len(events))

            def create(comp):
                try:
                    client.create_object_sync(comp, FLAGS, None)
                except GLib.Error:  # already there
                    client.modify_object_sync(comp, every, FLAGS, None)

            def update(comp):
                try:
                    client.modify_object_sync(comp, every, FLAGS, None)
                except GLib.Error:  # not there after all
                    client.create_object_sync(comp, FLAGS, None)

            in_batches(new, lambda batch: client.create_objects_sync(batch, FLAGS, None), create)
            in_batches(known, lambda batch: client.modify_objects_sync(batch, every, FLAGS, None), update)
            in_batches(
                instances,
                lambda batch: client.modify_objects_sync(batch, this, FLAGS, None),
                lambda comp: client.modify_object_sync(comp, this, FLAGS, None),
                whole_events=False,
            )
            return done[1]

        return ImportPlan(op, snapshots, replaced, total=len(events))

    def import_text(self, calendar_uid: str, text: str) -> int:
        return self.plan_import(calendar_uid, text)()


def _report_bad(comp: I.Component, error: Exception) -> None:
    print(f"Din: skipped an event it can't read ({comp.get_uid()}): {error!r}", file=sys.stderr)


def _report_source(what: str, finish: str):
    """A callback for an Evolution source's write or remove, saying if it failed."""

    def done(source, result) -> None:
        try:
            getattr(source, finish)(result)
        except GLib.Error as e:
            print(f"Din: couldn't {what} {source.get_display_name()} in GNOME: {e.message}", file=sys.stderr)

    return done


def _once(cal: Calendar, ev: Event) -> Occurrence:
    """An event that doesn't repeat, when it is."""
    return Occurrence(ev, ev.start, ev.end, color=ev.color or cal.color)


def _items_of(kind: str, comps) -> list[I.Component]:
    """Only the events (or tasks): a calendar file can hold other apps' tasks and notes too."""
    wanted = I.ComponentKind.VTODO_COMPONENT if kind == "tasks" else I.ComponentKind.VEVENT_COMPONENT
    return [c for c in comps if c.isa() == wanted]


def _is_local_source(source: E.Source) -> bool:
    """One of Evolution's calendars kept on this computer."""
    return (
        source.has_extension(E.SOURCE_EXTENSION_CALENDAR)
        and source.get_extension(E.SOURCE_EXTENSION_CALENDAR).get_backend_name() == "local"
    )


def _first_after_move(ev: Event, began: datetime, old: datetime, new: datetime) -> datetime | None:
    """The start of a series that began at began, whose occurrence at old was moved to new,
    when ev's rule names a day of the month or year: a start on another day would be an
    occurrence too many. None: it moves by as many days as the occurrence."""
    if ev.goes_by_start():
        for year in range(began.year + new.year - old.year, new.year + 1):
            if new.month != 2 or new.day != 29 or isleap(year):
                return new.replace(year=year)
    month = began.month + 12 * (new.year - old.year) + new.month - old.month
    for later in range(48):  # February doesn't have a 30th: from the first month that has
        if day := ev.day_in(began.year, month + later):
            return datetime.combine(day, new.time())
    return None


# What an event says, besides when it is. What's in one group belongs together.
TOGETHER = (
    *(("title",), ("location", "geo", "place"), ("notes",), ("color",), ("url",), ("travel_minutes",)),
    *(("reminders",), ("attachments",), ("organizer", "attendees")),
    *(("busy",), ("tentative",), ("private",)),
)


def _same(a, b) -> bool:
    """Not changed, even if the editor left out a space at the end or sorted it."""
    if isinstance(a, str) and isinstance(b, str):
        return a.strip() == b.strip()
    if isinstance(a, list) and isinstance(b, list) and all(isinstance(n, int) for n in (*a, *b)):
        return sorted(set(a)) == sorted(set(b))
    return a == b


def _own_time(start: datetime, ev: Event) -> datetime:
    """A (local) start in ev's own time zone, which its repeat rule goes by."""
    return start if ev.all_day else ical.to_zone(start, ev.tzid, ev.zone)


class ChangedError(GLib.Error):
    """What would be undone was changed somewhere else since: on a phone, say."""


class InBothError(GLib.Error):
    """An event is stored in its new calendar, and maybe still in the one it left."""


def _is_whole(comps: list[I.Component]) -> bool:
    """A single event, or a series with any changed occurrences after it."""
    return bool(comps) and comps[0].get_recurrenceid().is_null_time()


def _on_this_computer(client) -> bool:
    """An Evolution calendar without a server: its answers are certain."""
    source = client.get_source()
    for kind in (E.SOURCE_EXTENSION_CALENDAR, E.SOURCE_EXTENSION_TASK_LIST):
        if source.has_extension(kind):
            return source.get_extension(kind).get_backend_name() == "local"
    return False


def _keep_exdates(source: I.Component | None, target: I.Component, resolve: ical.Resolver) -> None:
    """Carry EXDATEs over when a series is rewritten (they are not editable), moved
    along if it starts at another time."""
    if source is None or not target.get_first_property(I.PropertyKind.RRULE_PROPERTY):
        return
    if not target.get_first_property(I.PropertyKind.EXDATE_PROPERTY):
        for prop in ical.properties(source, I.PropertyKind.EXDATE_PROPERTY):
            target.add_property(prop.clone())
    start, _tzid = ical.prop_time(source, I.PropertyKind.DTSTART_PROPERTY, resolve)
    if start is not None:
        ical.move_exdates(target, start, resolve)
