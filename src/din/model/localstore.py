# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Din's own calendars: one plain iCalendar (.ics) file per calendar, in Din's
data folder, so they can be backed up, synced by other tools and opened by
other calendar apps.

Safety rules, all enforced here:

- Only the calendar that changed is rewritten.
- Writes go to a temporary file that replaces the calendar in one step, so a
  crash or a full disk never leaves half a file.
- The previous version of each file is kept in backups/.
- Everything Din doesn't understand (other apps' properties, components and
  calendar-level fields) is written back unchanged.
- A file changed by another program since Din read it is read again before
  Din writes, so those changes are never overwritten.
- A file Din can't read is never written to.

FileClient offers the few ECal.Client methods the backend uses, with the same
meaning for "this event", "this and following" and "all events" as Evolution
Data Server's own file backend. It is used from one worker thread at a time.
No GTK here.
"""

from __future__ import annotations

import json
import os
import uuid
from collections.abc import Callable
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path

import gi

gi.require_version("ICalGLib", "3.0")
gi.require_version("ECal", "2.0")
from gi.repository import ECal, Gio, GLib
from gi.repository import ICalGLib as I

from . import ical
from .files import CALENDARS_DIR, atomic_write, data_dir, fsync_dir

PRODID = ical.PRODID
NAME_PROPERTY = "X-WR-CALNAME"  # the name most calendar apps read and write
COLOR_PROPERTY = "X-APPLE-CALENDAR-COLOR"  # a hex color, understood widely
MIRROR_PROPERTY = "X-DIN-MIRROR"  # which state file belongs to a server's copy (sync.py)
KIND_PROPERTY = "X-DIN-KIND"  # TASKS for a task list; not there for a calendar
HOLIDAYS_PROPERTY = "X-DIN-HOLIDAYS"  # the place they are of, and when they were made (holidays.py)
BACKUPS_DIR = "backups"
REMOVED_DIR = "removed"
STATE_FILE = "state.json"

# (added or changed components, removed (uid, rid string or None), reset: everything changed)
Listener = Callable[[list[I.Component], list[tuple[str, str | None]], bool], None]
ITEM_KINDS = (I.ComponentKind.VEVENT_COMPONENT, I.ComponentKind.VTODO_COMPONENT)


def _error(code: Gio.IOErrorEnum, message: str) -> GLib.Error:
    return GLib.Error.new_literal(Gio.io_error_quark(), message, int(code))


def _stat(path: Path) -> tuple[int, int] | None:
    try:
        st = path.stat()
    except FileNotFoundError:
        return None
    return (st.st_mtime_ns, st.st_size)


# -- components ------------------------------------------------------------------


def _items(root: I.Component) -> list[I.Component]:
    return [c for c in ical.children(root) if c.isa() in ITEM_KINDS]


def plain_tzids(comp: I.Component) -> None:
    """Write time zones as plain IANA names ("America/Toronto"), not libical's
    "/freeassociation.sourceforge.net/America/Toronto", which other apps don't know."""
    prop = comp.get_first_property(I.PropertyKind.ANY_PROPERTY)
    while prop:
        param = prop.get_first_parameter(I.ParameterKind.TZID_PARAMETER)
        if param is not None and param.get_tzid() != ical.plain_tzid(param.get_tzid()):
            param.set_tzid(ical.plain_tzid(param.get_tzid()))
        prop = comp.get_next_property(I.PropertyKind.ANY_PROPERTY)
    # Looked up by its kind: asking each property for its own fails on one newer than PyGObject
    # knows (CONFERENCE, before 3.52: Debian 13).
    prop = comp.get_first_property(I.PropertyKind.TZID_PROPERTY)
    while prop:
        prop.set_tzid(ical.plain_tzid(prop.get_tzid()))
        prop = comp.get_next_property(I.PropertyKind.TZID_PROPERTY)
    for child in ical.children(comp):
        plain_tzids(child)


def tzids_of(comp: I.Component) -> set[str]:
    """The time zones a component's times use (as written, before plain_tzids)."""
    out = set()
    prop = comp.get_first_property(I.PropertyKind.ANY_PROPERTY)
    while prop:
        param = prop.get_first_parameter(I.ParameterKind.TZID_PARAMETER)
        if param is not None and param.get_tzid():
            out.add(param.get_tzid())
        prop = comp.get_next_property(I.PropertyKind.ANY_PROPERTY)
    for child in ical.children(comp):
        out |= tzids_of(child)
    return out


def _x_value(root: I.Component, name: str) -> str | None:
    prop = ical.x_property(root, name)
    return prop.get_value_as_string() if prop else None


def _set_x_value(root: I.Component, name: str, value: str) -> None:
    if old := ical.x_property(root, name):
        root.remove_property(old)
    new = I.Property.new_x(value)
    new.set_x_name(name)
    root.add_property(new)


class CalendarFile:
    """One calendar's .ics file. root is the whole VCALENDAR, kept as read."""

    def __init__(self, path: Path, root: I.Component, backups: Path | None):
        self.path = path
        self.root = root
        self.backups = backups
        self.stamp = _stat(path)

    @property
    def id(self) -> str:
        return self.path.stem

    @classmethod
    def create(cls, path: Path, name: str, color: str, backups: Path | None) -> CalendarFile:
        root = I.Component.new_vcalendar()
        root.add_property(I.Property.new_version("2.0"))
        root.add_property(I.Property.new_prodid(PRODID))
        cal = cls(path, root, backups)
        cal.name, cal.color = name, color
        return cal

    @classmethod
    def load(cls, path: Path, backups: Path | None) -> CalendarFile:
        """Raises ValueError if the file isn't a readable iCalendar file."""
        return cls(path, read_calendar(path), backups)

    def reload(self) -> None:
        self.root = read_calendar(self.path)
        self.stamp = _stat(self.path)

    def changed_on_disk(self) -> bool:
        return _stat(self.path) != self.stamp

    def save(self) -> None:
        backup = self.backups / self.path.name if self.backups else None
        atomic_write(self.path, self.root.as_ical_string(), backup)
        self.stamp = _stat(self.path)

    @property
    def name(self) -> str:
        return _x_value(self.root, NAME_PROPERTY) or self.id

    @name.setter
    def name(self, value: str) -> None:
        _set_x_value(self.root, NAME_PROPERTY, value)

    @property
    def color(self) -> str | None:
        value = _x_value(self.root, COLOR_PROPERTY)
        return value[:7] if value and value.startswith("#") else None  # Apple adds alpha: #rrggbbaa

    @color.setter
    def color(self, value: str) -> None:
        _set_x_value(self.root, COLOR_PROPERTY, value)

    @property
    def kind(self) -> str:
        return "tasks" if (_x_value(self.root, KIND_PROPERTY) or "").upper() == "TASKS" else "events"

    @property
    def holidays(self) -> str:
        return _x_value(self.root, HOLIDAYS_PROPERTY) or ""

    def items(self) -> list[I.Component]:
        return _items(self.root)


def read_calendar(path: Path) -> I.Component:
    try:
        text = path.read_bytes().decode("utf-8")
    except UnicodeDecodeError as e:
        raise ValueError(f"{path.name} is not UTF-8 text") from e
    if max(map(len, text.split("\n"))) > ical.MAX_LINE:
        raise ValueError(f"{path.name} has a line that is too long")
    try:
        root = I.Component.new_from_string(text) if text.strip() else None
    except TypeError:  # libical couldn't parse it (PyGObject: "constructor returned NULL")
        root = None
    if root is None or root.isa() != I.ComponentKind.VCALENDAR_COMPONENT:
        raise ValueError(f"{path.name} is not an iCalendar file")
    ical.unique_uids(root)
    # A server's copy stays as it was read, or all its events would look changed here.
    if ical.x_property(root, MIRROR_PROPERTY) is None:
        ical.drop_empty_errors(root)
    return root


# -- the client ------------------------------------------------------------------


class FileClient:
    """A calendar file, used like an ECal.Client by the backend's write operations.

    Every change checks first and changes second, so a refused change leaves
    nothing half done. Changes inside batch() are written once, at the end."""

    def __init__(self, file: CalendarFile, listener: Listener | None = None, error: str | None = None):
        self.file = file
        self.listener = listener
        self.error = error  # set when the file couldn't be read: never write to it then
        self.locked = False  # holidays, or a server's calendar that only others may change
        self._zones: dict[str, I.Timezone] = {}
        self._depth = 0  # nested batch() calls
        self._added: list[I.Component] = []
        self._removed: list[tuple[str, str | None]] = []
        self._changed = False  # something to write when the batch ends
        # The file's events and tasks by UID, so finding one doesn't read the whole file.
        # Always change them through _add_item and _remove_item.
        self._by_uid: dict[str, list[I.Component]] = {}
        self._index_items()
        self._read_zones()

    # What the backend asks of every client.

    def is_readonly(self) -> bool:
        return self.error is not None or self.locked

    def check_refresh_supported(self) -> bool:
        return False

    def get_timezone_sync(self, tzid: str, _cancellable=None):
        zone = self._zones.get(ical.plain_tzid(tzid) or "")
        if zone is None:
            raise _error(Gio.IOErrorEnum.NOT_FOUND, f"No time zone {tzid}")
        return True, zone

    def add_timezone_sync(self, zone: I.Timezone, _cancellable=None) -> None:
        with self.batch():
            tzid = ical.plain_tzid(zone.get_tzid())
            vtz = zone.get_component()
            if not tzid or tzid == "UTC" or tzid in self._zones or vtz is None:
                return
            vtz = vtz.clone()
            plain_tzids(vtz)
            self.file.root.add_component(vtz)
            self._read_zones()
            self._changed = True

    def get_objects_for_uid_sync(self, uid: str, _cancellable=None):
        """An event or task as it's stored now, with its changed occurrences."""
        with self.batch():
            return True, [comp.clone() for comp in self._group(uid)]

    def create_object_sync(self, comp: I.Component, _flags=None, _cancellable=None):
        return True, self._create([comp])[0]

    def create_objects_sync(self, comps: list[I.Component], _flags=None, _cancellable=None):
        return True, self._create(comps)

    def modify_object_sync(
        self, comp: I.Component, mod: ECal.ObjModType, _flags=None, _cancellable=None
    ) -> None:
        self.modify_objects_sync([comp], mod)

    def modify_objects_sync(
        self, comps: list[I.Component], mod: ECal.ObjModType, _flags=None, _cancellable=None
    ) -> None:
        with self.batch():
            comps = [c.clone() for c in comps]
            for comp in comps:  # all or nothing: check before changing anything
                if (
                    comp.get_recurrenceid().is_null_time()
                    and self._master(self._group(comp.get_uid())) is None
                ):
                    raise _error(Gio.IOErrorEnum.NOT_FOUND, f"No event {comp.get_uid()}")
            for comp in comps:
                self._note(*self._modify(comp, mod))

    def remove_object_sync(
        self, uid: str, rid: str | None, mod: ECal.ObjModType, _flags=None, _cancellable=None
    ) -> None:
        with self.batch():
            group = self._group(uid)
            if not group:
                raise _error(Gio.IOErrorEnum.NOT_FOUND, f"No event {uid}")
            master = self._master(group)
            if not rid or mod == ECal.ObjModType.ALL:
                for comp in group:
                    self._remove_item(comp)
                self._note([], [(uid, None)])
                return
            if mod == ECal.ObjModType.THIS_AND_FUTURE:
                self._check_rule(master)
            when = self._rid_time(rid, master)
            removed = []
            for comp in list(self._detached(group, when, mod == ECal.ObjModType.THIS_AND_FUTURE)):
                self._remove_item(comp)
                removed.append((uid, ical.rid_string(comp.get_recurrenceid())))
            changed = []
            if master is not None and ical.is_recurring(master):
                ECal.util_remove_instances_ex(master, when, mod, self._tz_cb, None)
                changed.append(master)
            self._note(changed, removed)

    def sync_from_disk(self) -> None:
        """Another program may have changed the file: if so, read it again and tell
        the backend (nothing happens if it's as Din last wrote it)."""
        if self.error is None and self._depth == 0:
            self._begin()

    # For the copy of a calendar on a server (sync.py).

    def uids(self) -> list[str]:
        return list(self._by_uid)

    def zone(self, tzid: str) -> I.Timezone | None:
        return self._resolve(tzid)

    def set_mark(self, name: str, value: str) -> None:
        with self.batch():
            _set_x_value(self.file.root, name, value)
            self._changed = True

    def replace(self, uid: str, comps: list[I.Component], zones: list[I.Component] = ()) -> None:
        """Put these in place of everything stored for an event (nothing: remove it)."""
        with self.batch():
            for vtz in zones:
                zone = I.Timezone.new()
                if zone.set_component(vtz.clone()):
                    self.add_timezone_sync(zone)
            old = self._group(uid)
            for comp in old:
                self._remove_item(comp)
            for comp in comps:
                self._add_item(comp)
            self._note(comps, [(uid, None)] if old else [])

    # Calendar details, stored in the file itself.

    def set_details(self, name: str | None = None, color: str | None = None) -> None:
        with self.batch():
            if name is not None:
                self.file.name = name
            if color is not None:
                self.file.color = color
            self._changed = True

    @contextmanager
    def batch(self):
        """Changes made inside are written to the file once, at the end."""
        if self._depth == 0:
            self._begin()
        self._depth += 1
        done = False
        try:
            yield self
            done = True
        finally:
            self._depth -= 1
            if self._depth == 0:
                added, removed = self._added, self._removed
                self._added, self._removed = [], []
                changed, self._changed = self._changed, False
                if not done:
                    self._discard()  # failed halfway: the exception goes on
                else:
                    self._finish_batch(changed, added, removed)

    def _finish_batch(self, changed: bool, added, removed) -> None:
        if changed:  # nothing to write if nothing changed (a time zone it already had)
            try:
                self.file.save()
            except BaseException:
                self._discard()  # not written: forget it, or the next save would write it too
                raise
        if self.listener and (added or removed):
            self.listener([c.clone() for c in added], removed, False)

    # -- inside -----------------------------------------------------------------

    def _begin(self) -> None:
        """Before changing anything: if another program changed the file since
        Din read it, read it again (and tell the backend), so its changes stay."""
        if self.error is not None:
            raise _error(Gio.IOErrorEnum.READ_ONLY, self.error)
        if self.file.changed_on_disk():
            self._keep_known_version()
            self._reread()
            if self.listener:
                self.listener([c.clone() for c in self.file.items()], [], True)

    def _keep_known_version(self) -> None:
        """Another program (GNOME Calendar, a sync tool) replaced the file: keep the
        version Din knew as the backup, as Din's own saves do."""
        if self.file.backups is None:
            return
        try:
            atomic_write(self.file.backups / self.file.path.name, self.file.root.as_ical_string())
        except OSError:
            pass  # a backup is a convenience; reading the new version matters more

    def _reread(self) -> None:
        try:
            self.file.reload()
        except (OSError, ValueError) as e:
            self.error = str(e)
            raise _error(Gio.IOErrorEnum.READ_ONLY, self.error) from e
        self._index_items()
        self._read_zones()

    def _discard(self) -> None:
        """Something failed halfway: forget unsaved changes by reading the file again."""
        try:
            self._reread()
        except GLib.Error:
            pass  # now read-only, with the reason in self.error

    def _note(self, added: list[I.Component], removed: list[tuple[str, str | None]]) -> None:
        self._added += added
        self._removed += removed
        self._changed = True

    def _read_zones(self) -> None:
        zones = {}
        for vtz in ical.children(self.file.root, I.ComponentKind.VTIMEZONE_COMPONENT):
            zone = I.Timezone.new()
            if zone.set_component(vtz.clone()):
                tzid = ical.plain_tzid(zone.get_tzid())
                if tzid:
                    zones[tzid] = zone
        self._zones = zones  # replaced whole, so readers on other threads see one or the other

    def _resolve(self, tzid: str | None) -> I.Timezone | None:
        if not tzid:
            return None
        return self._zones.get(ical.plain_tzid(tzid)) or ical.builtin_zone(ical.plain_tzid(tzid))

    def _tz_cb(self, tzid, *_rest):
        return self._resolve(tzid)

    def _group(self, uid: str) -> list[I.Component]:
        return list(self._by_uid.get(uid, ()))

    def _index_items(self) -> None:
        self._by_uid = {}
        for comp in self.file.items():
            self._by_uid.setdefault(comp.get_uid(), []).append(comp)

    def _add_item(self, comp: I.Component) -> None:
        self.file.root.add_component(comp)
        self._by_uid.setdefault(comp.get_uid(), []).append(comp)

    def _remove_item(self, comp: I.Component) -> None:
        """comp: one from _group."""
        uid = comp.get_uid()
        self.file.root.remove_component(comp)
        group = [c for c in self._by_uid[uid] if c is not comp]
        if group:
            self._by_uid[uid] = group
        else:
            del self._by_uid[uid]

    @staticmethod
    def _master(group: list[I.Component]) -> I.Component | None:
        return next((c for c in group if c.get_recurrenceid().is_null_time()), None)

    def _key(self, comp: I.Component) -> int:
        return ical.time_key(self._rid_of(comp))

    def _rid_of(self, comp: I.Component) -> I.Time:
        """An edited occurrence's recurrence id, with its time zone."""
        t, _tzid = ical.prop_time(comp, I.PropertyKind.RECURRENCEID_PROPERTY, self._resolve)
        return t

    def _rid_time(self, rid: str, master: I.Component | None) -> I.Time:
        """A recurrence id from its text, in the series' time zone."""
        t = I.Time.new_from_string(rid)
        if not t.is_date() and not t.is_utc() and master is not None:
            _start, tzid = ical.prop_time(master, I.PropertyKind.DTSTART_PROPERTY, self._resolve)
            zone = self._resolve(tzid) if tzid and tzid != "UTC" else None
            if zone is not None:
                t.set_timezone(zone)
        return t

    @staticmethod
    def _check_rule(master: I.Component | None) -> None:
        """Splitting a series steps through it: refuse one that would take forever."""
        now = datetime.now()
        if master is not None and ical.too_many(master, now, now + timedelta(days=366)):
            raise _error(Gio.IOErrorEnum.NOT_SUPPORTED, "This event repeats too often to split")

    def _detached(self, group: list[I.Component], when: I.Time, and_future: bool):
        key = ical.time_key(when)
        for comp in group:
            if comp.get_recurrenceid().is_null_time():
                continue
            k = self._key(comp)
            if k == key or (and_future and k >= key):
                yield comp

    def _create(self, comps: list[I.Component]) -> list[str]:
        with self.batch():
            new, seen = [], set()
            for comp in comps:  # all or nothing: check before changing anything
                comp = comp.clone()
                if not comp.get_uid():
                    comp.set_uid(str(uuid.uuid4()))
                rid = comp.get_recurrenceid()
                key = (comp.get_uid(), None if rid.is_null_time() else self._key(comp))
                group = self._group(comp.get_uid())
                exists = (
                    self._master(group) is not None
                    if rid.is_null_time()
                    else any(True for _c in self._detached(group, self._rid_of(comp), False))
                )
                if exists or key in seen:
                    raise _error(Gio.IOErrorEnum.EXISTS, f"Event {comp.get_uid()} already exists")
                seen.add(key)
                new.append(comp)
            for comp in new:
                plain_tzids(comp)
                self._add_item(comp)
            self._note(new, [])
            return [c.get_uid() for c in new]

    def _move_detached(self, group: list[I.Component], old: I.Component, new: I.Component):
        """The series starts at another time now: the occurrences edited on their own keep
        taking the place of theirs, or both would show."""
        edited = [comp for comp in group if not comp.get_recurrenceid().is_null_time()]
        removed = [(comp.get_uid(), ical.rid_string(comp.get_recurrenceid())) for comp in edited]
        if not ical.move_recurrence_ids(edited, old, new, self._resolve):
            return [], []
        return edited, removed

    def _modify(self, comp: I.Component, mod: ECal.ObjModType):
        uid = comp.get_uid()
        group = self._group(uid)
        master = self._master(group)
        rid = comp.get_recurrenceid()
        if mod == ECal.ObjModType.THIS_AND_FUTURE:
            self._check_rule(master)
        plain_tzids(comp)
        if rid.is_null_time():  # the whole series (or a one-off event)
            self._remove_item(master)
            self._add_item(comp)
            changed, removed = self._move_detached(group, master, comp)
            return [comp, *changed], removed
        when = self._rid_of(comp)
        if mod == ECal.ObjModType.THIS_AND_FUTURE and master is not None and ical.is_recurring(master):
            # Split the series: it ends before this occurrence, and a new one starts here.
            removed = []
            for old in list(self._detached(group, when, True)):
                self._remove_item(old)
                removed.append((uid, ical.rid_string(old.get_recurrenceid())))
            future = ical.split_series(comp, when, master, self._resolve)
            ECal.util_remove_instances_ex(master, when, ECal.ObjModType.THIS_AND_FUTURE, self._tz_cb, None)
            self._add_item(future)
            return [master, future], removed
        # One occurrence: replace its edited copy, or add one.
        for old in list(self._detached(group, when, False)):
            self._remove_item(old)
        self._add_item(comp)
        return [comp], []


# -- the folder --------------------------------------------------------------------


class LocalStore:
    """Din's data folder: calendars/, backups/ and state.json (which calendars
    are hidden, which calendars were copied from Evolution, and whether that
    one-time copy is finished)."""

    def __init__(self, root: Path | None = None):
        self.root = root or data_dir()
        self.calendars = self.root / CALENDARS_DIR
        self.backups = self.root / BACKUPS_DIR
        self.state_path = self.root / STATE_FILE
        # turned-off: Evolution calendars Din copied and then turned off in Evolution, once.
        self.state: dict = {"hidden": [], "migrated": [], "turned-off": [], "migration-done": False}
        self.state["left-out"] = []  # Evolution calendars the person chose not to bring over
        self.state["has-calendar"] = False  # there was a calendar to add events to, once
        self.state["has-task-list"] = False  # and a task list

    def load_state(self) -> None:
        try:
            state = json.loads(self.state_path.read_text("utf-8"))
        except (OSError, RecursionError, ValueError):
            return
        if isinstance(state, dict):
            for key in ("hidden", "migrated", "turned-off", "left-out"):
                if isinstance(state.get(key), list):
                    self.state[key] = [str(v) for v in state[key]]
            for key in ("migration-done", "has-calendar", "has-task-list"):
                self.state[key] = state.get(key) is True

    def save_state(self) -> None:
        atomic_write(self.state_path, json.dumps(self.state, indent=2) + "\n")

    def paths(self) -> list[Path]:
        try:
            return sorted(
                p for p in self.calendars.iterdir() if p.suffix == ".ics" and not p.name.startswith(".")
            )
        except FileNotFoundError:
            return []

    def path_for(self, calendar_id: str) -> Path:
        if not calendar_id or "/" in calendar_id or "\0" in calendar_id or calendar_id.startswith("."):
            raise ValueError(f"Not a calendar's name: {calendar_id!r}")
        return self.calendars / f"{calendar_id}.ics"

    def open(self, path: Path, listener: Listener | None = None) -> FileClient:
        """A client for a calendar file; one that can't be read is shown read-only
        with the reason, and never written to."""
        try:
            file = CalendarFile.load(path, self.backups)
            return FileClient(file, listener)
        except (OSError, ValueError) as e:
            empty = CalendarFile.create(path, path.stem, "", self.backups)
            empty.stamp = _stat(path)
            return FileClient(empty, listener, error=str(e) or type(e).__name__)

    def create(
        self,
        calendar_id: str,
        name: str,
        color: str,
        comps: list[I.Component] = (),
        zones: list[I.Component] = (),
        kind: str = "events",
    ) -> Path:
        """A new calendar file, or a task list's. Never replaces an existing one."""
        return self.write_new(self.path_for(calendar_id), name, color, comps, zones, kind)

    def write_new(
        self,
        path: Path,
        name: str,
        color: str,
        comps: list[I.Component] = (),
        zones: list[I.Component] = (),
        kind: str = "events",
    ) -> Path:
        if path.exists():
            raise FileExistsError(path)
        file = CalendarFile.create(path, name, color, self.backups)
        if kind == "tasks":
            _set_x_value(file.root, KIND_PROPERTY, "TASKS")
        for vtz in zones:
            vtz = vtz.clone()
            plain_tzids(vtz)
            file.root.add_component(vtz)
        for comp in comps:
            comp = comp.clone()
            plain_tzids(comp)
            file.root.add_component(comp)
        file.save()
        return path

    def remove(self, path: Path) -> Path | None:
        """Removing a calendar keeps its file in backups/removed, never deletes it."""
        if not path.exists():
            return None
        target = self.backups / REMOVED_DIR / f"{path.stem}-{datetime.now():%Y%m%d-%H%M%S}.ics"
        target.parent.mkdir(parents=True, exist_ok=True)
        os.replace(path, target)
        fsync_dir(path.parent)
        return target
