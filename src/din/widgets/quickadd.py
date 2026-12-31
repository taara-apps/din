# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Quick add: type "Lunch with Sam tomorrow 1pm", see what it means, and press Enter."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime, timedelta
from typing import TYPE_CHECKING

from gi.repository import GLib, Gtk

from ..i18n import N_, _
from ..model import repeat
from ..model.dates import as_date, date_format, month_first
from ..model.models import Event, Freq
from ..model.quickadd import QuickEvent, parse
from ..model.templates import Template, starts_like, understand, with_name
from ..resources import RESOURCE_BASE
from .draw import describe_when
from .editor import overlap_text, reminder_label
from .quickentry import QuickEntry
from .quickwindow import QuickAddWindow
from .style import set_color_class
from .tasks import due_label, due_reminder_text
from .templates import Suggestions

if TYPE_CHECKING:
    from ..window import Window


def weekday_text(day: date, written: int) -> str:
    """ "January 5 is a Tuesday, not a Friday", for a date with another day's name. written:
    the weekday typed (Mon=0)."""
    return _("{date} is a {weekday}, not a {typed}").format(
        date=day.strftime(date_format(N_("%B %-d"))),
        weekday=day.strftime("%A"),
        typed=(day + timedelta(days=written - day.weekday())).strftime("%A"),
    )


@Gtk.Template(resource_path=f"{RESOURCE_BASE}/ui/quick-add.ui")
class QuickAdd(Gtk.Popover):
    """Opens under a New Event button. For a shortcut from any app, its form moves to a
    small window of its own (own_window), and back when that closes."""

    __gtype_name__ = "DinQuickAdd"

    entry: QuickEntry = Gtk.Template.Child()
    stack: Gtk.Stack = Gtk.Template.Child()
    hint: Gtk.Label = Gtk.Template.Child()
    result: Gtk.Box = Gtk.Template.Child()
    dot: Gtk.Box = Gtk.Template.Child()
    title: Gtk.Label = Gtk.Template.Child()
    when: Gtk.Label = Gtk.Template.Child()
    wrong_weekday: Gtk.Box = Gtk.Template.Child()
    weekday_text: Gtk.Label = Gtk.Template.Child()
    details: Gtk.Label = Gtk.Template.Child()
    overlap: Gtk.Box = Gtk.Template.Child()
    overlap_text: Gtk.Label = Gtk.Template.Child()
    suggestions: Suggestions = Gtk.Template.Child()
    edit_button: Gtk.Button = Gtk.Template.Child()
    add_button: Gtk.Button = Gtk.Template.Child()

    def __init__(self, host: Window):
        """host: the main window, which has the templates, adds what's made here and opens
        the full forms."""
        super().__init__()
        self._host, self._backend, self._config = host, host.backend, host.config
        self._picked: Template | None = None  # an event used before, picked from the suggestions
        self.own_window: QuickAddWindow | None = None
        self.set_default_widget(self.add_button)
        # Attached to whichever New Event button is showing, and let go when it closes.
        self.connect("closed", lambda _p: GLib.idle_add(self._leave_button))
        self.connect("show", lambda _p: self._reset())
        self.suggestions.on_pick = self._pick
        self.entry.connect("changed", lambda _e: self._update())
        self.entry.connect("activate", lambda _e: self._add())  # Enter
        self.add_button.connect("clicked", lambda _b: self._add())
        self.edit_button.connect("clicked", lambda _b: self._edit())
        # On its own, it can be open before there's a calendar to add to.
        self._backend.connect("calendars-changed", lambda _b: self.own_window and self._update())

    # -- where it shows --------------------------------------------------------------

    def open_under(self, button: Gtk.Widget) -> None:
        if self.get_parent() is not button:
            if self.get_parent() is not None:
                self.unparent()
            self.set_parent(button)
        self.popup()

    def _leave_button(self) -> bool:
        if self.get_parent() is not None and not self.get_visible():
            self.unparent()
        return GLib.SOURCE_REMOVE

    def open_alone(self, on_closed: Callable[[], None]) -> None:
        """In a small window, without the main one: for a shortcut from any app."""
        if self.own_window is not None:
            self.own_window.present()
            return
        self.popdown()
        form = self.get_child()
        self.set_child(None)

        def pick_kind(kind: str) -> None:
            self._config["quick-add-kind"] = kind
            self._update()
            self.entry.grab_focus()

        def closed(window: QuickAddWindow) -> bool:
            self.set_child(window.give_back())
            self.set_default_widget(self.add_button)
            self.own_window = None
            self._reset()
            on_closed()
            return False

        self.own_window = QuickAddWindow(
            self._host.get_application(),
            form,
            self.add_button,
            self._config["quick-add-kind"],
            pick_kind,
            lambda: self._add(more=True),
        )
        self.own_window.connect("close-request", closed)
        self._reset()
        self.own_window.present()

    def _close(self) -> None:
        if self.own_window is not None:
            self.own_window.close()
        else:
            self.popdown()

    # -- what the text means ---------------------------------------------------------

    @property
    def _is_task(self) -> bool:
        return (
            self.own_window is not None
            and self._config["quick-add-kind"] == "task"
            and bool(self._backend.writable_task_lists())
        )

    def _parse(self) -> tuple[QuickEvent, Template | None]:
        """What the text means, and the template (or event used before) it names."""
        target = self._host.target if self.own_window is None else date.today()

        def read(text: str, length: timedelta | None) -> QuickEvent:
            return parse(
                text,
                datetime.now(),
                default_duration=length or self._host.default_duration(),
                month_first=month_first(),
                default_day=as_date(target),
                default_time=target.time() if isinstance(target, datetime) else None,
            )

        known = [*self._host.templates.all, *([self._picked] if self._picked else [])]
        return understand(self.entry.get_text(), known, read)

    def _calendar(self, template: Template | None) -> str | None:
        cal = self._backend.calendar(template.calendar) if template else None
        return cal.uid if cal and not cal.readonly else self._host.default_calendar()

    def _event(self) -> Event | None:
        q, template = self._parse()
        calendar = self._calendar(template)
        if calendar is None:
            self._host.toast(_("There’s no calendar you can add events to"))
            return None
        ev = Event(
            title=q.title,
            start=q.start,
            end=q.end,
            all_day=q.all_day,
            location=q.location,
            freq=q.freq,
            interval=q.interval,
            byday=q.byday,
            until=q.until,
            count=q.count,
            calendar=calendar,
            reminders=self._host.default_reminders(q.all_day),
        )
        if template:
            ev = template.fill(ev)
        if q.reminder is not None:
            ev.reminders = [q.reminder]
        return ev

    def event_of(self, template: Template) -> Event | None:
        """A new event made from a template, on the day or time last clicked."""
        self._picked = None
        self.entry.set_text(template.name)
        return self._event()

    # -- while typing ----------------------------------------------------------------

    def _reset(self) -> None:
        self._picked = None
        self.hint.set_label(_("Type what, when and where"))
        self.entry.set_text("")
        self._update()
        self.entry.grab_focus()

    def _update(self) -> None:
        if self.own_window is not None:
            self.own_window.set_tasks_possible(bool(self._backend.writable_task_lists()))
        task = self._is_task
        self.entry.set_placeholder_text(_("Buy milk tomorrow") if task else _("Lunch with Sam tomorrow 1pm"))
        self.suggestions.set_visible(not task)
        if task:
            self._show_task()
        else:
            self._show_event()

    def _show_event(self) -> None:
        q, template = self._parse()
        self._suggest(q, template)
        self.entry.set_parts(q.parts)
        # On its own, it can be open before the calendars are read.
        self.add_button.set_sensitive(bool(q.title) and not self._backend.starting)
        self.stack.set_visible_child(self.result if q.title else self.hint)
        cal = self._backend.calendar(self._calendar(template) or "")
        self.title.set_label(q.title)
        self.when.set_label(describe_when(q.start, q.end, q.all_day) if q.title else "")
        self._show_weekday(q)
        where = q.location or (template.location if template else "")
        details = [where] if where else []
        if q.freq != Freq.NONE:
            rule = Event(
                q.title,
                q.start,
                q.end,
                freq=q.freq,
                interval=q.interval,
                byday=q.byday,
                until=q.until,
                count=q.count,
            )
            details.append(repeat.sentence(rule))
        if q.reminder is not None:
            details.append(reminder_label(q.reminder, q.start if q.all_day else None))
        if cal:
            details.append(cal.name)
            set_color_class(self.dot, (template and template.color) or cal.color)
        self.details.set_label(" · ".join(details) if q.title else "")
        busy = self._host.overlaps_for(None)(q.start, q.end) if q.title and not q.all_day else []
        self.overlap.set_visible(bool(busy))
        self.overlap_text.set_label(overlap_text(busy) if busy else "")

    def _show_weekday(self, q: QuickEvent) -> None:
        self.wrong_weekday.set_visible(q.wrong_weekday is not None)
        self.weekday_text.set_label(weekday_text(*q.wrong_weekday) if q.wrong_weekday else "")

    def _show_task(self) -> None:
        text = self.entry.get_text().strip()
        q = parse(self.entry.get_text(), datetime.now(), month_first=month_first())
        # Without a day there's no reminder, and its words stay in the title (Window.parse_task).
        only_title = q.reminder is not None and not (q.date_given or q.time_given)
        self.entry.set_parts([] if only_title else q.parts)
        self._show_weekday(q)
        self.add_button.set_sensitive(bool(text))
        self.stack.set_visible_child(self.result if text else self.hint)
        self.overlap.set_visible(False)
        if not text:
            return
        task = self._host.parse_task(text)
        tasks = self._backend.calendar(task.list)
        self.title.set_label(task.title)
        self.when.set_label(due_label(task))
        details = [] if task.reminder is None else [due_reminder_text(task.reminder, q.time_given)]
        self.details.set_label(" · ".join([*details, *([tasks.name] if tasks else [])]))
        if tasks:
            set_color_class(self.dot, tasks.color)

    def _suggest(self, quick: QuickEvent, template: Template | None) -> None:
        """Templates and events used before that begin like what's typed; with nothing
        typed yet, the first templates."""
        typed = "" if template else quick.title
        templates = [] if template else [t for t in self._host.templates.all if starts_like(t.name, typed)]
        before = self._backend.used_before(typed) if len(typed) >= 2 else []
        names = {t.name.casefold() for t in templates}
        self.suggestions.show_these(
            templates[:3],
            [ev for ev in before if ev.title.casefold() not in names],
            self._backend.calendar,
        )

    def _pick(self, template: Template) -> None:
        self._picked = None if self._host.templates.named(template.name) else template
        quick, _template = self._parse()
        self.entry.set_text(with_name(self.entry.get_text(), quick, template.name))
        self.entry.grab_focus_without_selecting()
        self.entry.set_position(-1)

    # -- adding it -------------------------------------------------------------------

    def _add(self, more: bool = False) -> None:
        """more: keep the window open, for the next one."""
        if not self.add_button.get_sensitive():
            return
        # First, so a window that's only here for quick add waits for it to be written.
        title = self._add_task() if self._is_task else self._add_event()
        if more:
            self._reset()
            if title:
                self.hint.set_label(_("Added “{title}”").format(title=title))
        else:
            self._close()

    def _add_task(self) -> str:
        task = self._host.parse_task(self.entry.get_text())
        self._host.create_task(task.list, task)
        return task.title

    def _add_event(self) -> str:
        ev = self._event()
        if ev is None:
            return ""
        title = ev.title
        self._host.add_events([ev], _("Add “{title}”").format(title=title), remember=False)
        return title

    def _edit(self) -> None:
        """Edit Details…: the full form, over the calendar."""
        task, text = self._is_task, self.entry.get_text().strip()
        ev = None if task else self._event()
        if self.own_window is not None:
            self._host.quick_only = False
            self._host.present()
        self._close()
        if task:
            self._host.new_task_details(text)
        elif ev:
            self._host.edit_new(ev)
