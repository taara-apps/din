# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Din's own calendar files: safe writes, backups, other apps' data kept, and the
same "this event / this and following / all events" meaning as Evolution's
file backend (checked against EDS 3.62 by hand: see the cases below)."""

from datetime import datetime, timedelta
from pathlib import Path

import gi
import pytest

gi.require_version("ECal", "2.0")
from gi.repository import ECal, GLib
from gi.repository import ICalGLib as I

from din.model import ical
from din.model.localstore import CalendarFile, LocalStore, atomic_write, read_calendar
from din.model.models import Event, Freq

DATA = Path(__file__).parent / "data"
ALL, THIS, FUTURE = ECal.ObjModType.ALL, ECal.ObjModType.THIS, ECal.ObjModType.THIS_AND_FUTURE


class Recorder:
    def __init__(self):
        self.calls = []

    def __call__(self, added, removed, reset):
        self.calls.append(([c.get_uid() for c in added], removed, reset))


@pytest.fixture
def store(tmp_path):
    return LocalStore(tmp_path / "din")


def new_client(store, name="Personal", listener=None):
    path = store.create("personal", name, "#3584e4")
    return store.open(path, listener)


def weekly(count=6, tzid="America/Toronto") -> I.Component:
    ev = Event(
        "S", datetime(2026, 9, 21, 9), datetime(2026, 9, 21, 9, 30), freq=Freq.WEEKLY, count=count, tzid=tzid
    )
    return ical.component_from_event(ev)


def comps(client, uid=None):
    return [c for c in client.file.items() if uid is None or c.get_uid() == uid]


def prop_text(comp, kind) -> str:
    prop = comp.get_first_property(kind)
    return prop.as_ical_string().strip() if prop else ""


def starts(client, uid=None) -> list[str]:
    """Each occurrence's local start, after edits, like the backend shows them."""
    out = []
    resolve = client._resolve
    for comp in comps(client, uid):
        if comp.get_recurrenceid().is_null_time() and ical.is_recurring(comp):
            detached = {
                client._key(c)
                for c in comps(client, comp.get_uid())
                if not c.get_recurrenceid().is_null_time()
            }
            for s, _e, _rid, key in ical.expand(comp, datetime(2026, 9, 1), datetime(2027, 1, 1), resolve):
                if key not in detached:
                    out.append(f"{comp.get_summary()} {s:%m-%d %H:%M}")
        else:
            ev = ical.event_from_component(comp, resolve)
            out.append(f"{ev.title} {ev.start:%m-%d %H:%M}")
    return sorted(out, key=lambda s: s.split()[-2:])


# -- files on disk -----------------------------------------------------------------


def test_atomic_write_keeps_the_previous_version(tmp_path):
    path, backup = tmp_path / "cal.ics", tmp_path / "backups" / "cal.ics"
    atomic_write(path, "one", backup)
    assert path.read_text() == "one" and not backup.exists()  # nothing to keep yet
    atomic_write(path, "two", backup)
    atomic_write(path, "three", backup)
    assert path.read_text() == "three" and backup.read_text() == "two"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["backups", "cal.ics"]  # no temp files left


def test_each_save_backs_up_only_its_own_file(store):
    a = new_client(store)
    b = store.open(store.create("work", "Work", "#e62d42"))
    a.create_object_sync(weekly())
    assert sorted(p.name for p in store.backups.iterdir()) == ["personal.ics"]
    assert b.file.changed_on_disk() is False and b.file.path.stat().st_nlink == 1


def test_create_never_replaces_a_calendar(store):
    store.create("personal", "Personal", "#3584e4")
    with pytest.raises(FileExistsError):
        store.create("personal", "Other", "#e62d42")


def test_removing_a_calendar_keeps_its_file(store):
    client = new_client(store)
    client.create_object_sync(weekly())
    kept = store.remove(client.file.path)
    assert not client.file.path.exists()
    assert kept.parent == store.backups / "removed" and "BEGIN:VEVENT" in kept.read_text()


def test_unreadable_file_is_never_written(store):
    store.calendars.mkdir(parents=True)
    path = store.calendars / "broken.ics"
    original = "BEGIN:VCALENDAR\r\nSUMMARY:caf\xe9\r\nEND:VCALENDAR\r\n".encode("latin-1")
    path.write_bytes(original)
    client = store.open(path)
    assert client.is_readonly() and "UTF-8" in client.error
    with pytest.raises(GLib.Error):
        client.create_object_sync(weekly())
    assert path.read_bytes() == original


def test_changes_by_other_programs_are_kept(store):
    recorder = Recorder()
    client = new_client(store, listener=recorder)
    client.create_object_sync(weekly())
    # Another program (a sync tool, another calendar app) adds an event to the file.
    root = read_calendar(client.file.path)
    other = ical.component_from_event(Event("From phone", datetime(2026, 10, 1, 8), datetime(2026, 10, 1, 9)))
    root.add_component(other)
    client.file.path.write_text(root.as_ical_string())
    client.create_object_sync(
        ical.component_from_event(Event("Din's", datetime(2026, 10, 2, 8), datetime(2026, 10, 2, 9)))
    )
    on_disk = CalendarFile.load(client.file.path, None)
    assert sorted(c.get_summary() for c in on_disk.items()) == ["Din's", "From phone", "S"]
    assert any(reset for _a, _r, reset in recorder.calls)  # the backend was told to read it all again


def test_time_zones_are_written_by_their_plain_name(store):
    client = new_client(store)
    client.add_timezone_sync(ical.builtin_zone("America/Toronto"))
    client.create_object_sync(weekly())
    text = client.file.path.read_text()
    assert "freeassociation" not in text
    assert "DTSTART;TZID=America/Toronto:20260921T090000" in text
    assert "TZID:America/Toronto" in text  # the VTIMEZONE, so other apps know the zone


def test_an_event_with_newer_properties_is_added(store):
    """Python on Debian 13 doesn't know their kinds."""
    client = new_client(store)
    newer = "CONFERENCE;VALUE=URI:https://meet.example.org/a\r\nIMAGE;VALUE=URI:https://example.org/a.png\r\n"
    text = weekly().as_ical_string().replace("END:VEVENT", newer + "END:VEVENT")
    client.create_object_sync(I.Component.new_from_string(text))
    assert "https://meet.example.org/a" in client.file.path.read_text()


def test_name_and_color_live_in_the_file(store):
    client = new_client(store, name="Family")
    assert (client.file.name, client.file.color) == ("Family", "#3584e4")
    client.set_details(name="Home", color="#e62d42")
    again = CalendarFile.load(client.file.path, None)
    assert (again.name, again.color) == ("Home", "#e62d42")


def test_a_batch_is_written_once(store):
    recorder = Recorder()
    client = new_client(store, listener=recorder)
    with client.batch():
        for n in range(5):
            client.create_object_sync(
                ical.component_from_event(
                    Event(f"E{n}", datetime(2026, 10, n + 1, 8), datetime(2026, 10, n + 1, 9))
                )
            )
        assert "BEGIN:VEVENT" not in client.file.path.read_text()  # nothing written yet
    assert client.file.path.read_text().count("BEGIN:VEVENT") == 5
    assert len(recorder.calls) == 1 and len(recorder.calls[0][0]) == 5


def test_a_refused_change_changes_nothing(store):
    client = new_client(store)
    _ok, uid = client.create_object_sync(weekly())
    before = client.file.path.read_bytes()
    fresh = ical.component_from_event(Event("New", datetime(2026, 10, 1, 8), datetime(2026, 10, 1, 9)))
    with pytest.raises(GLib.Error):
        client.create_objects_sync([fresh, comps(client, uid)[0]])  # the second one exists
    with pytest.raises(GLib.Error):
        client.modify_objects_sync([comps(client, uid)[0], fresh], ALL)  # the second one doesn't
    assert client.file.path.read_bytes() == before
    assert [c.get_summary() for c in comps(client)] == ["S"]


def test_a_failed_batch_forgets_its_changes(store):
    client = new_client(store)
    with pytest.raises(RuntimeError), client.batch():
        client.create_object_sync(weekly())
        raise RuntimeError("something unexpected")
    assert comps(client) == [] and "BEGIN:VEVENT" not in client.file.path.read_text()


# -- the same meaning as Evolution's file backend -----------------------------------


def test_create_twice_is_refused(store):
    client = new_client(store)
    comp = weekly()
    client.create_object_sync(comp)
    with pytest.raises(GLib.Error):
        client.create_object_sync(comp)


def test_edit_this_then_all_keeps_the_edited_one(store):
    client = new_client(store)
    _ok, uid = client.create_object_sync(weekly())
    client.modify_object_sync(edited_occurrence(client, uid, 1, THIS, title="S moved", hours=1), THIS)
    master = next(c for c in comps(client) if c.get_recurrenceid().is_null_time()).clone()
    master.set_summary("S renamed")
    client.modify_object_sync(master, ALL)
    assert starts(client) == [
        "S renamed 09-21 09:00",
        "S moved 09-28 10:00",
        "S renamed 10-05 09:00",
        "S renamed 10-12 09:00",
        "S renamed 10-19 09:00",
        "S renamed 10-26 09:00",
    ]


def test_edit_this_and_following_splits_the_series(store):
    client = new_client(store)
    _ok, uid = client.create_object_sync(weekly())
    client.modify_object_sync(edited_occurrence(client, uid, 3, FUTURE, title="S v2"), FUTURE)
    assert starts(client) == [
        "S 09-21 09:00",
        "S 09-28 09:00",
        "S 10-05 09:00",
        "S v2 10-12 09:00",
        "S v2 10-19 09:00",
        "S v2 10-26 09:00",
    ]
    assert len({c.get_uid() for c in comps(client)}) == 2  # the new part is its own series


def test_edit_this_and_following_moved_later(store):
    client = new_client(store)
    _ok, uid = client.create_object_sync(weekly())
    client.modify_object_sync(edited_occurrence(client, uid, 4, FUTURE, hours=2), FUTURE)
    assert starts(client) == [
        "S 09-21 09:00",
        "S 09-28 09:00",
        "S 10-05 09:00",
        "S 10-12 09:00",
        "S 10-19 11:00",
        "S 10-26 11:00",
    ]


def test_remove_this_adds_an_exception(store):
    client = new_client(store)
    _ok, uid = client.create_object_sync(weekly())
    client.remove_object_sync(uid, ical.rid_string(weekly_rid(client, uid, 1)), THIS)
    assert "EXDATE" in prop_text(comps(client)[0], I.PropertyKind.EXDATE_PROPERTY)
    assert starts(client) == [
        "S 09-21 09:00",
        "S 10-05 09:00",
        "S 10-12 09:00",
        "S 10-19 09:00",
        "S 10-26 09:00",
    ]


def test_remove_this_and_following_ends_the_series(store):
    client = new_client(store)
    _ok, uid = client.create_object_sync(weekly())
    client.remove_object_sync(uid, ical.rid_string(weekly_rid(client, uid, 3)), FUTURE)
    assert starts(client) == ["S 09-21 09:00", "S 09-28 09:00", "S 10-05 09:00"]


def test_remove_an_edited_occurrence(store):
    client = new_client(store)
    _ok, uid = client.create_object_sync(weekly())
    client.modify_object_sync(edited_occurrence(client, uid, 2, THIS, title="S d"), THIS)
    client.remove_object_sync(uid, ical.rid_string(weekly_rid(client, uid, 2)), THIS)
    assert len(comps(client)) == 1
    assert starts(client) == [
        "S 09-21 09:00",
        "S 09-28 09:00",
        "S 10-12 09:00",
        "S 10-19 09:00",
        "S 10-26 09:00",
    ]


def test_remove_all_and_missing(store):
    client = new_client(store)
    _ok, uid = client.create_object_sync(weekly())
    client.remove_object_sync(uid, None, ALL)
    assert comps(client) == []
    with pytest.raises(GLib.Error):
        client.remove_object_sync(uid, None, ALL)
    with pytest.raises(GLib.Error):
        client.modify_object_sync(weekly(), ALL)  # not there: the import falls back to creating it


def weekly_rid(client, uid, n) -> I.Time:
    master = next(c for c in comps(client, uid) if c.get_recurrenceid().is_null_time())
    _s, _e, rid, _key = list(
        ical.expand(master, datetime(2026, 9, 1), datetime(2027, 1, 1), client._resolve)
    )[n]
    return rid


def edited_occurrence(client, uid, n, mod, title=None, hours=0) -> I.Component:
    """The nth occurrence, edited, as the backend's plan_save sends it."""
    master = next(c for c in comps(client, uid) if c.get_recurrenceid().is_null_time())
    series = ical.event_from_component(master, client._resolve)
    start, end, rid, _key = list(
        ical.expand(master, datetime(2026, 9, 1), datetime(2027, 1, 1), client._resolve)
    )[n]
    move = timedelta(hours=hours)
    edited = series.clone(title=title or series.title, start=start + move, end=end + move)
    comp = ical.component_from_event(edited, master)
    if mod == THIS:
        ical.strip_recurrence(comp)
    ical.set_recurrence_id(comp, rid)
    return comp


# -- files from other calendar apps -------------------------------------------------


X_NAMES = {
    "google.ics": ["X-GOOGLE-CONFERENCE", "X-NUM-GUESTS", "X-WR-TIMEZONE"],
    "outlook.ics": ["X-MICROSOFT-CDO-BUSYSTATUS", "X-MS-OLK-CONFTYPE", "Eastern Standard Time"],
    "apple.ics": [
        "X-APPLE-STRUCTURED-LOCATION",
        "X-APPLE-TRAVEL-ADVISORY-BEHAVIOR",
        "ACKNOWLEDGED",
        "X-WR-ALARMUID",
    ],
    "thunderbird.ics": ["X-MOZ-GENERATION", "X-MOZ-LASTACK", "BEGIN:VTODO", "CATEGORIES:Business"],
}


@pytest.mark.parametrize("name", sorted(X_NAMES))
def test_other_apps_files_survive_import_and_edit(store, name):
    events, zones = ical.parse_calendar((DATA / name).read_text())
    path = store.create(name.removesuffix(".ics"), "Imported", "#3584e4", events, zones)
    client = store.open(path)
    # Edit every event's title the way the editor does, from a clone of the original.
    for comp in [
        c
        for c in comps(client)
        if c.isa() == I.ComponentKind.VEVENT_COMPONENT and c.get_recurrenceid().is_null_time()
    ]:
        ev = ical.event_from_component(comp, client._resolve)
        edited = ical.component_from_event(ev.clone(title=ev.title + " (edited)"), comp)
        for kind in (I.PropertyKind.DTSTART_PROPERTY, I.PropertyKind.DTEND_PROPERTY):
            assert prop_text(edited, kind) == prop_text(comp, kind)
        client.modify_object_sync(edited, ALL)
    text = client.file.path.read_text()
    for x_name in X_NAMES[name]:
        if x_name in ("X-WR-TIMEZONE", "BEGIN:VTODO"):
            continue  # calendar-level fields and tasks are only kept when the whole file is
        assert x_name in text, f"{x_name} lost"
    assert text.count("(edited)") >= 1


def test_whole_files_from_other_apps_keep_everything(store, tmp_path):
    for name, x_names in X_NAMES.items():
        path = store.calendars / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes((DATA / name).read_bytes())
        client = store.open(path)
        assert not client.is_readonly()
        client.create_object_sync(
            ical.component_from_event(Event("New", datetime(2026, 11, 2, 8), datetime(2026, 11, 2, 9)))
        )
        text = path.read_text()
        for x_name in x_names:
            assert x_name in text, f"{name}: {x_name} lost"
        assert (store.backups / name).read_bytes() == (DATA / name).read_bytes()


def test_google_series_with_exception_and_moved_occurrence(store):
    events, zones = ical.parse_calendar((DATA / "google.ics").read_text())
    client = store.open(store.create("google", "Work", "#3584e4", events, zones))
    shown = [s for s in starts(client) if s.split()[-2] in ("09-21", "09-23", "09-25", "09-28")]
    # Times are shown in the computer's zone; New York and the test zone are compared by offset.
    ny = ical.builtin_zone("America/New_York")
    local = ical.to_local(ical.make_time(datetime(2026, 9, 21, 9), ny))
    assert len(shown) == 3  # 09-23 was cancelled
    assert shown[0].endswith(f"09-21 {local:%H:%M}")
    late = ical.to_local(ical.make_time(datetime(2026, 9, 28, 10), ny))
    assert shown[-1] == f"Standup (late) 09-28 {late:%H:%M}"


def test_a_failed_write_is_forgotten_and_reported(store, monkeypatch):
    client = new_client(store)
    _ok, uid = client.create_object_sync(weekly())
    before = client.file.path.read_bytes()

    def full_disk(*_args, **_kwargs):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr("din.model.localstore.atomic_write", full_disk)
    with pytest.raises(OSError):
        client.remove_object_sync(uid, None, ALL)
    monkeypatch.undo()
    assert [c.get_uid() for c in comps(client)] == [uid]  # still there, as on disk
    client.create_object_sync(
        ical.component_from_event(Event("Next", datetime(2026, 10, 1, 8), datetime(2026, 10, 1, 9)))
    )
    on_disk = CalendarFile.load(client.file.path, None)
    assert sorted(c.get_summary() for c in on_disk.items()) == [
        "Next",
        "S",
    ]  # the failed delete never happened
    assert client.file.path.read_bytes() != before


def test_a_batch_that_changes_nothing_writes_nothing(store):
    client = new_client(store)
    client.add_timezone_sync(ical.builtin_zone("America/Toronto"))
    client.create_object_sync(weekly())
    stamp = client.file.path.stat().st_mtime_ns
    client.add_timezone_sync(ical.builtin_zone("America/Toronto"))  # already there
    client.add_timezone_sync(ical.builtin_zone("UTC"))
    assert client.file.path.stat().st_mtime_ns == stamp


def test_a_file_libical_cannot_parse_is_read_only(store):
    store.calendars.mkdir(parents=True)
    path = store.calendars / "garbage.ics"
    path.write_text("BEGIN:VCALENDAR\r\nBEGIN:VEVENT\r\nDTSTART:not a date\r\n")  # cut off mid-write
    client = store.open(path)
    assert client.is_readonly()


def test_a_change_by_another_program_keeps_the_version_din_knew(store):
    client = new_client(store)
    client.create_object_sync(weekly())
    known = client.file.path.read_text()
    root = read_calendar(client.file.path)
    root.add_component(
        ical.component_from_event(Event("From GNOME", datetime(2026, 10, 1, 8), datetime(2026, 10, 1, 9)))
    )
    client.file.path.write_text(root.as_ical_string())
    client.sync_from_disk()
    assert sorted(c.get_summary() for c in comps(client)) == ["From GNOME", "S"]
    assert (store.backups / client.file.path.name).read_text() == known


def test_finding_events_by_uid_matches_the_file(store):
    """The index by UID stays the same as the file through every kind of change."""
    client = new_client(store)

    def check():
        in_file = sorted((c.get_uid(), c.as_ical_string()) for c in client.file.items())
        indexed = sorted((uid, c.as_ical_string()) for uid, group in client._by_uid.items() for c in group)
        assert indexed == in_file and all(client._by_uid.values())

    _ok, uid = client.create_object_sync(weekly())
    _ok, other = client.create_object_sync(weekly())
    check()
    client.modify_object_sync(edited_occurrence(client, uid, 1, ECal.ObjModType.THIS, "One"), THIS)
    check()
    client.modify_object_sync(edited_occurrence(client, uid, 1, ECal.ObjModType.THIS, "Again"), THIS)
    check()
    client.modify_object_sync(edited_occurrence(client, uid, 3, FUTURE, "Later"), FUTURE)
    check()
    assert len(client._by_uid) == 3  # the series was split
    client.modify_object_sync(comps(client, other)[0], ECal.ObjModType.ALL)
    client.remove_object_sync(uid, None, ECal.ObjModType.ALL)
    check()
    with pytest.raises(GLib.Error), client.batch():
        client.create_object_sync(weekly())
        client.remove_object_sync("missing", None, ECal.ObjModType.ALL)
    check()
    path = client.file.path
    path.write_text(path.read_text().replace("SUMMARY:S", "SUMMARY:Changed elsewhere"))
    client.sync_from_disk()
    check()


def test_empty_fields_leave_no_errors_in_the_file(tmp_path):
    path = tmp_path / "a.ics"
    path.write_text(
        "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nBEGIN:VEVENT\r\nUID:1\r\nDTSTART:20261224T090000Z\r\n"
        "SUMMARY:Lunch\r\nLOCATION:\r\nDESCRIPTION:\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n"
    )
    file = CalendarFile.load(path, None)
    file.save()
    assert "X-LIC-ERROR" not in path.read_text() and "SUMMARY:Lunch" in path.read_text()
