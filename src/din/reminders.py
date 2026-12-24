# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Desktop notifications for event reminders, while Din is open.

Reminders come from the events' VALARMs, so reminders set in other apps
(Google Calendar on a phone, Evolution, …) work too. Reminders that came due
while Din wasn't running are shown on the next start, and every
notification has a Snooze button.

Where the desktop shows calendar reminders itself (GNOME), Din leaves them to it, and
sends only what the desktop doesn't know about, such as when to leave. While Din is
closed, a small helper does that (waiting.py), from the list made in hand_over().
"""

from __future__ import annotations

import math
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from gi.repository import Gio, GLib

from . import notify, waiting
from .config import Config
from .i18n import _, ngettext
from .model.dates import fmt_day
from .model.eds import Backend, LocalCalendar
from .model.meetings import find_meeting
from .model.models import Occurrence, Task
from .widgets.draw import fmt_time

CHECK_INTERVAL_S = 20
MAX_CATCH_UP = timedelta(days=2)  # don't replay reminders older than this
MAX_REMINDER = timedelta(weeks=5)  # how far ahead to look for reminders
SAVE_INTERVAL = timedelta(minutes=5)  # how often to remember the last check when nothing fired
SUMMARY_HOUR = 8  # the morning summary
SUMMARY_LINES = 5
TASK_HOUR = 9  # tasks due on a day, without a time
AHEAD = timedelta(weeks=5)  # how much of what's to come the helper gets
READY_S = 60  # started only to look: give up on a calendar that doesn't load by then
# Who shows calendar reminders: in newer versions of GNOME the Shell's own calendar
# service, in older ones (and on other desktops that start it) Evolution's.
SHELL_CALENDAR = "org.gnome.Shell.CalendarServer"
EVOLUTION_ALARMS = "org.gnome.Evolution-alarm-notify"


def describe(occ: Occurrence, now: datetime) -> str:
    ev = occ.event
    if ev.all_day:
        when = _("Today") if occ.start.date() == now.date() else fmt_day(occ.start)
    else:
        mins = math.ceil((occ.start - now).total_seconds() / 60)
        if mins < -1:
            if occ.start.date() == now.date():
                when = _("Started at {time}").format(time=fmt_time(occ.start))
            else:
                when = _("Started at {time} on {day}").format(
                    time=fmt_time(occ.start), day=fmt_day(occ.start)
                )
        elif mins <= 0:
            when = _("Now, {time}").format(time=fmt_time(occ.start))
        elif mins < 60:
            when = ngettext("In {n} minute, at {time}", "In {n} minutes, at {time}", mins).format(
                n=mins, time=fmt_time(occ.start)
            )
        else:
            when = _("{day} at {time}").format(day=fmt_day(occ.start), time=fmt_time(occ.start))
    return f"{when} · {ev.location}" if ev.location else when


def _day_words(day: date, seen_on: date) -> str:
    if day == seen_on:
        return _("today")
    if day == seen_on + timedelta(days=1):
        return _("tomorrow")
    return fmt_day(datetime.combine(day, time()))


class DesktopReminders:
    """Does the desktop show the reminders of the calendars it knows? Kept up to date as
    its services come and go."""

    def __init__(self):
        self._shell = self._evolution = False
        for name, appeared, vanished in (
            (SHELL_CALENDAR, self._ask_shell, lambda *_args: setattr(self, "_shell", False)),
            (
                EVOLUTION_ALARMS,
                lambda *_args: setattr(self, "_evolution", True),
                lambda *_args: setattr(self, "_evolution", False),
            ),
        ):
            Gio.bus_watch_name(Gio.BusType.SESSION, name, Gio.BusNameWatcherFlags.NONE, appeared, vanished)

    @property
    def evolution(self) -> bool:
        return self._evolution

    @property
    def active(self) -> bool:
        return self._shell or self._evolution

    def _ask_shell(self, bus: Gio.DBusConnection, name: str, _owner: str) -> None:
        """Older versions of the Shell's service only list events for the top bar: one
        that also reminds has an action to snooze."""

        def answered(_bus, result) -> None:
            try:
                self._shell = "snooze-reminder" in bus.call_finish(result).unpack()[0]
            except GLib.Error:
                self._shell = False

        path = "/" + name.replace(".", "/")
        bus.call(
            name, path, "org.gtk.Actions", "List", None, None, Gio.DBusCallFlags.NONE, -1, None, answered
        )


@dataclass
class Notice:
    """Something of a day, not of an event: a task that's due, or the morning summary."""

    at: datetime
    kind: str  # "task" or "summary"
    title: str
    body: str
    uid: str = ""  # the task's list and uid

    def item(self, _now: datetime, missed: bool = False) -> dict:
        day = self.at.date().isoformat()
        ident = f"{self.kind}-{self.uid or day}"
        return {"title": self.title, "body": self.body, "day": day, "id": ident, "join": "", "task": self.uid}


@dataclass
class Due:
    """Something to notify of: a reminder, or that it's time to leave."""

    at: datetime
    occ: Occurrence
    leave: bool = False

    def item(self, now: datetime, missed: bool = False) -> dict:
        """The notification (see notify.py), as it reads at now."""
        ev, start = self.occ.event, self.occ.start
        join = ""
        if self.leave:
            body = _("Time to leave, starts at {time}").format(time=fmt_time(start))
            if ev.location:
                body += f" · {ev.location}"
        else:
            body = describe(self.occ, now)
            meeting = None if missed else find_meeting(ev)
            join = meeting.url if meeting else ""
        kind = "leave" if self.leave else "reminder"
        return {
            "title": ev.title,
            "body": body,
            "day": start.date().isoformat(),
            "id": f"{kind}-{ev.calendar}-{ev.uid}-{start.isoformat()}",
            "join": join,
            "task": "",
        }


class ReminderService:
    def __init__(self, app: Gio.Application, backend: Backend, config: Config):
        self.app = app
        self.backend = backend
        self.config = config
        last = config["reminders-checked"]
        now = datetime.now()
        self._last_check = max(datetime.fromisoformat(last), now - MAX_CATCH_UP) if last else now
        self._started = now
        self._saved_check = self._last_check
        self._ready = False
        self.desktop = DesktopReminders()  # asked well before the calendars are loaded
        # Wait for calendars to load before looking for missed reminders.
        backend.connect("calendars-changed", self._on_calendars)
        GLib.timeout_add_seconds(CHECK_INTERVAL_S, self._tick)

    def _on_calendars(self, *_args):
        if (
            not self._ready
            and self.backend.calendars
            and all(
                c.loaded or c.error
                for c in (*self.backend.calendars.values(), *self.backend.task_lists.values())
            )
        ):
            self._ready = True
            GLib.idle_add(lambda: self.check() and False)

    def _tick(self) -> bool:
        if self._ready:
            self.check()
        return GLib.SOURCE_CONTINUE

    def _due(self, since: datetime, until: datetime) -> Iterator[Due]:
        """What Din has to notify of after since, up to until."""
        shown = self.backend.occurrences(since - timedelta(days=1), until + MAX_REMINDER)
        for occ in shown:
            travel = occ.event.travel_minutes
            leave_at = occ.start - timedelta(minutes=travel)
            if travel and self.config["leave-reminders"] and not occ.event.all_day:
                if since < leave_at <= until:
                    yield Due(leave_at, occ, leave=True)
            if self._left_to_desktop(occ) or not self.config["event-reminders"]:
                continue
            for minutes in occ.event.reminders:
                fire_at = occ.start - timedelta(minutes=minutes)
                if since < fire_at <= until:
                    yield Due(fire_at, occ)

    def _notices(self, since: datetime, until: datetime) -> Iterator[Notice]:
        """Tasks due and morning summaries after since, up to until."""
        tasks = [task for task in self.backend.tasks() if task.due and not task.done]
        if self.config["task-reminders"]:
            for task in tasks:
                timed = isinstance(task.due, datetime)
                due = task.due if timed else datetime.combine(task.due, time())
                early = -TASK_HOUR * 60 if task.reminder is None and not timed else task.reminder or 0
                at = due - timedelta(minutes=early)
                if since < at <= until and not self._task_left_to_desktop(task):
                    body = _("Task due {day} at {time}") if timed else _("Task due {day}")
                    body = body.format(day=_day_words(task.due_date, at.date()), time=fmt_time(due))
                    yield Notice(at, "task", task.title, body, f"{task.list}\x1f{task.uid}")
        if self.config["morning-summary"]:
            day = since.date()
            while day <= until.date():
                at = datetime.combine(day, time(SUMMARY_HOUR))
                if since < at <= until and (summary := self._summary(day, tasks)):
                    yield Notice(at, "summary", *summary)
                day += timedelta(days=1)

    def _task_left_to_desktop(self, task: Task) -> bool:
        """Evolution's reminders include those set on the tasks of its own lists."""
        cal = self.backend.calendar(task.list)
        return task.reminder is not None and self.desktop.evolution and not isinstance(cal, LocalCalendar)

    def _summary(self, day: date, tasks: list[Task]) -> tuple[str, str] | None:
        """What's on that day. None if nothing is: no news is no notification."""
        midnight = datetime.combine(day, time())
        occs = self.backend.occurrences(midnight, midnight + timedelta(days=1))
        due = [task for task in tasks if task.due_date == day]
        if not occs and not due:
            return None
        counts = []
        if occs:
            counts.append(ngettext("{n} event today", "{n} events today", len(occs)).format(n=len(occs)))
        if due:
            counts.append(ngettext("{n} task due", "{n} tasks due", len(due)).format(n=len(due)))
        lines = [
            occ.event.title if occ.is_banner else f"{fmt_time(occ.start)} · {occ.event.title}" for occ in occs
        ]
        lines += [task.title for task in due]
        more = len(lines) - SUMMARY_LINES
        if more > 0:
            lines[SUMMARY_LINES:] = [ngettext("and {n} more", "and {n} more", more).format(n=more)]
        return ", ".join(counts), "\n".join(lines)

    def _left_to_desktop(self, occ: Occurrence) -> bool:
        """The desktop reminds of the calendars it sees: Evolution's, and Din's own when
        shared with GNOME (it knows nothing of travel time). Din reminds of the rest."""
        cal = self.backend.calendar(occ.event.calendar)
        return self.desktop.active and (not isinstance(cal, LocalCalendar) or self.backend.shared(cal))

    def check(self) -> list[Occurrence]:
        now = datetime.now()
        since = self._last_check
        self._last_check = now
        self._fire_snoozed(now)
        due: dict[str, Due] = {}  # one notification per occurrence and kind
        for one in self._due(since, now):
            due.setdefault(one.item(now)["id"], one)
        for one in due.values():
            missed = one.at < self._started
            if not missed or self.config["missed-reminders"]:
                self._send(one.item(now, missed=missed))
        for notice in self._notices(max(since, datetime.combine(now.date(), time())), now):  # not yesterday's
            if notice.at >= self._started or self.config["missed-reminders"]:
                self._send(notice.item(now))
        # Save at once after a notification, so a restart doesn't show it again.
        if due or now - self._saved_check >= SAVE_INTERVAL:
            self.save()
        return [one.occ for one in due.values()]

    # -- while Din is closed --------------------------------------------------------

    def hand_over(self) -> bool:
        """Quitting: write down what's still to come. True if the helper has to wait for
        it: not when the desktop shows all of it."""
        if not self.config["run-in-background"]:
            return False
        if not self._ready:  # quit before the calendars were read: the last list still holds
            return not self.desktop.active or bool(notify.read_list()[1] or self.config["snoozed"])
        now = datetime.now()
        items = {}
        until = now + AHEAD
        for due in (*self._due(now, until), *self._notices(now, until)):
            item = {**due.item(due.at), "at": due.at.timestamp()}
            items[item["id"], item["at"]] = item
        try:
            notify.save_list(list(items.values()))
        except OSError as e:
            print(f"Din: couldn’t save the coming reminders: {e}", file=sys.stderr)
            return False
        return not self.desktop.active or bool(items or self.config["snoozed"])

    def when_ready(self, then) -> None:
        """Call then once the calendars were read and what was missed is shown."""
        waited = 0

        def look() -> bool:
            nonlocal waited
            waited += 1
            if waited < READY_S and (not self._ready or self.backend.busy):
                return GLib.SOURCE_CONTINUE
            then()
            return GLib.SOURCE_REMOVE

        GLib.timeout_add_seconds(1, look)

    def zone_changed(self) -> None:
        """Times are now shown in another zone: the last check's time (a local
        clock time) would compare wrongly, so checking starts again from now,
        neither repeating nor skipping a reminder."""
        self._last_check = self._saved_check = datetime.now()
        self.save()

    def save(self) -> None:
        """Remember when reminders were last checked, for finding missed ones on the next start."""
        self._saved_check = self._last_check
        self.config["reminders-checked"] = self._last_check.isoformat(timespec="seconds")

    def _send(self, item: dict) -> None:
        notify.send(self.app, item, self.config["snooze-minutes"])

    def snooze(self, payload: str) -> None:
        waiting.snooze(self.app, self.config, payload)

    def _fire_snoozed(self, now: datetime) -> None:
        snoozed = self.config["snoozed"] or []
        due = [s for s in snoozed if datetime.fromisoformat(s["at"]) <= now]
        if due:
            self.config["snoozed"] = [s for s in snoozed if s not in due]
            for item in due:
                self._send(item)
