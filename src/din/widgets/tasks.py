# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Tasks: the task editor dialog and task rows (with a check box) for lists."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import replace
from datetime import date, datetime, time, timedelta

from gi.repository import Adw, GLib, GObject, Gtk, Pango

from ..i18n import N_, _
from ..model.models import Task
from ..resources import RESOURCE_BASE
from .dialogs import add_row
from .draw import fmt_time, relative_day
from .editor import CalendarChoice, confirm_discard, reminder_label
from .pickers import DateButton, TimeButton, fmt_date
from .taskdrag import drag_source

_MIDNIGHT = datetime(2026, 1, 1)
REPEATS = [  # what a task can be set to; other rules are kept as they are
    (N_("Never"), ""),
    (N_("Every day"), "FREQ=DAILY"),
    (N_("Every weekday"), "FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR"),
    (N_("Every week"), "FREQ=WEEKLY"),
    (N_("Every 2 weeks"), "FREQ=WEEKLY;INTERVAL=2"),
    (N_("Every month"), "FREQ=MONTHLY"),
    (N_("Every year"), "FREQ=YEARLY"),
]
PRIORITIES = [(N_("None"), 0), (N_("High"), 1), (N_("Medium"), 5), (N_("Low"), 9)]
TIMED_REMINDERS = [None, 0, 5, 10, 15, 30, 60, 120, 1440]
DAY_REMINDERS = [None, -9 * 60, 15 * 60, 6 * 60, 7 * 1440 - 9 * 60]  # from midnight of the day it's due


def _rule_parts(rule: str) -> set[str]:
    """To compare rules: the order and an interval of 1 say nothing."""
    return {part for part in rule.upper().split(";") if part and part not in ("INTERVAL=1", "WKST=MO")}


def repeat_text(rule: str) -> str:
    for label, value in REPEATS:
        if _rule_parts(value) == _rule_parts(rule):
            return _(label)
    return _("Repeats")


def _priority_level(priority: int) -> int:
    """The choice that says it best: apps store 1 to 9."""
    return 0 if not priority else 1 if priority < 5 else 5 if priority == 5 else 9


def due_reminder_text(minutes: int | None, timed: bool) -> str:
    if minutes is None:
        return _("When it’s due")
    if timed:
        return _("At the time it’s due") if minutes == 0 else reminder_label(minutes)
    if minutes <= 0:
        return _("On the day, {time}").format(time=fmt_time(_MIDNIGHT + timedelta(minutes=-minutes)))
    return reminder_label(minutes, _MIDNIGHT)


def row_text(task: Task) -> str:
    """Under a task's title: when it's due, that it repeats, and its steps."""
    parts = [due_text(task)]
    if task.rrule and not task.done:
        parts.append(repeat_text(task.rrule))
    if task.steps:
        done = sum(step.done for step in task.steps)
        parts.append(_("{done} of {n} steps").format(done=done, n=len(task.steps)))
    return " · ".join(filter(None, parts))


def due_text(task: Task, today: date | None = None) -> str:
    """ "Due today", "Overdue · Mon, Sep 21", "Due Fri, Sep 25 at 3:00 PM"…"""
    if task.due is None:
        return ""
    today = today or date.today()
    d = task.due_date
    time_text = fmt_time(task.due) if isinstance(task.due, datetime) else None
    if d == today:
        text = _("Due today at {time}") if time_text else _("Due today")
    elif d == today + timedelta(days=1):
        text = _("Due tomorrow at {time}") if time_text else _("Due tomorrow")
    elif not task.done and d < today:
        text = _("Overdue · {day} at {time}") if time_text else _("Overdue · {day}")
    else:
        text = _("Due {day} at {time}") if time_text else _("Due {day}")
    return text.format(day=fmt_date(d), time=time_text)


def due_label(task: Task) -> str:
    """What a task being typed will be: "Due: Tomorrow, 5:00 PM"."""
    if isinstance(task.due, datetime):
        return _("Due: {day}, {time}").format(day=relative_day(task.due.date()), time=fmt_time(task.due))
    if task.due:
        return _("Due: {day}").format(day=relative_day(task.due))
    return _("No due date")


def task_row(
    task: Task,
    on_toggle: Callable[[Task, bool], None],
    on_open: Callable[[Task], None],
    show_due: bool = True,
) -> Adw.ActionRow:
    """A row with a check box. Finished tasks are struck through and dimmed, so
    their state doesn't rely on color."""
    title = GLib.markup_escape_text(task.title)
    row = Adw.ActionRow(
        title=f"<s>{title}</s>" if task.done else title,
        use_markup=True,
        subtitle=row_text(task) if show_due else "",
        activatable=True,
    )
    if task.done:
        row.add_css_class("dimmed")
    elif task.due_date and task.due_date < date.today():
        row.add_css_class("overdue")
    check = Gtk.CheckButton(
        active=task.done, valign=Gtk.Align.CENTER, sensitive=not task.readonly, tooltip_text=_("Mark as Done")
    )
    check.update_property([Gtk.AccessibleProperty.LABEL], [task.title])
    check.connect("toggled", lambda b: on_toggle(task, b.get_active()))
    row.add_prefix(check)
    if _priority_level(task.priority) == 1 and not task.done:
        flag = Gtk.Image(icon_name="emoji-flags-symbolic", tooltip_text=_("High priority"))
        flag.update_property([Gtk.AccessibleProperty.LABEL], [_("High priority")])
        row.add_suffix(flag)
    row.connect("activated", lambda _r: on_open(task))
    row.task = task
    if not task.readonly:  # onto the calendar, to set time aside for it or move it
        row.add_controller(drag_source(lambda _x, _y: task))
    return row


class StepRow(Gtk.ListBoxRow):
    """A step in the dialog: its check, its text and a button to remove it."""

    def __init__(self, step: Task, readonly: bool, on_enter: Callable, on_remove: Callable):
        super().__init__(activatable=False, focusable=False)
        self.step = step
        self.untitled = step.raw is not None and not step.title  # another app's: it stays so
        self.check = Gtk.CheckButton(
            active=step.done, valign=Gtk.Align.CENTER, tooltip_text=_("Mark as Done")
        )
        self.check.set_sensitive(not readonly)
        self.text = Gtk.Text(
            text=step.title, hexpand=True, editable=not readonly, placeholder_text=_("New Step")
        )
        self.text.update_property([Gtk.AccessibleProperty.LABEL], [_("Step")])
        self.text.connect("activate", lambda _t: on_enter(self))
        self.check.connect("toggled", lambda _c: self._strike())
        box = Gtk.Box(spacing=12, css_classes=["step-row"])
        box.append(self.check)
        box.append(self.text)
        if not readonly:
            remove = Gtk.Button(
                icon_name="edit-clear-symbolic",
                valign=Gtk.Align.CENTER,
                tooltip_text=_("Remove Step"),
                css_classes=["flat", "circular"],
            )
            remove.connect("clicked", lambda _b: on_remove(self))
            box.append(remove)
        self.set_child(box)
        self._strike()

    def _strike(self) -> None:
        attributes = Pango.AttrList()
        if self.check.get_active():
            attributes.insert(Pango.attr_strikethrough_new(True))
        self.text.set_attributes(attributes)
        (self.text.add_css_class if self.check.get_active() else self.text.remove_css_class)("dimmed")

    def result(self) -> Task:
        return replace(self.step, title=self.text.get_text().strip(), done=self.check.get_active())


@Gtk.Template(resource_path=f"{RESOURCE_BASE}/ui/task-dialog.ui")
class TaskDialog(Adw.Dialog):
    __gtype_name__ = "DinTaskDialog"

    header: Adw.HeaderBar = Gtk.Template.Child()
    cancel_button: Gtk.Button = Gtk.Template.Child()
    save_button: Gtk.Button = Gtk.Template.Child()
    readonly_banner: Adw.Banner = Gtk.Template.Child()
    title_row: Adw.EntryRow = Gtk.Template.Child()
    done_row: Adw.SwitchRow = Gtk.Template.Child()
    due_row: Adw.ExpanderRow = Gtk.Template.Child()
    date_row: Adw.ActionRow = Gtk.Template.Child()
    timed_row: Adw.SwitchRow = Gtk.Template.Child()
    time_row: Adw.ActionRow = Gtk.Template.Child()
    repeat_row: Adw.ComboRow = Gtk.Template.Child()
    reminder_row: Adw.ComboRow = Gtk.Template.Child()
    steps_group: Adw.PreferencesGroup = Gtk.Template.Child()
    list_row: Adw.ComboRow = Gtk.Template.Child()
    priority_row: Adw.ComboRow = Gtk.Template.Child()
    notes_view: Gtk.TextView = Gtk.Template.Child()
    aside_group: Adw.PreferencesGroup = Gtk.Template.Child()
    aside_row: Adw.ButtonRow = Gtk.Template.Child()
    delete_group: Adw.PreferencesGroup = Gtk.Template.Child()
    delete_row: Adw.ButtonRow = Gtk.Template.Child()

    def __init__(
        self,
        task: Task,
        *,
        lists: list[CalendarChoice],
        on_save: Callable[[Task], None],
        on_delete: Callable[[], None] | None = None,
        on_set_aside: Callable[[Task], None] | None = None,
        new: bool = False,
    ):
        super().__init__(title=_("New Task") if new else _("Edit Task"))
        self._task, self._on_save, self._on_delete = task, on_save, on_delete
        self.cancel_button.connect("clicked", lambda _b: self.close())
        self.save_button.connect("clicked", lambda _b: self._save())
        if new:
            self.save_button.set_label(_("_Add"))

        self.title_row.set_text(task.title)
        self.title_row.connect("changed", lambda *_args: self._validate())
        self.done_row.set_active(task.done)
        due = task.due or datetime.combine(date.today(), time(9))
        self._date = DateButton(task.due_date or date.today(), lambda: None)
        self._time = TimeButton(due.time() if isinstance(due, datetime) else time(9), lambda: None)
        self.date_row.add_suffix(self._date)
        self.date_row.set_activatable_widget(self._date)
        self.time_row.add_suffix(self._time)
        self.time_row.set_activatable_widget(self._time)
        self.due_row.set_enable_expansion(task.due is not None)
        self.due_row.set_expanded(task.due is not None)
        self.timed_row.set_active(isinstance(task.due, datetime))
        self.timed_row.bind_property("active", self.time_row, "visible", GObject.BindingFlags.SYNC_CREATE)

        self._rules = [(_(label), rule) for label, rule in REPEATS]
        at = next(
            (i for i, (_l, r) in enumerate(self._rules) if _rule_parts(r) == _rule_parts(task.rrule)), None
        )
        if at is None:  # from another app: kept unless another is chosen
            at = len(self._rules)
            self._rules.append((_("Custom rule from another app"), task.rrule))
        self._rules[at] = (self._rules[at][0], task.rrule)  # as it's written there
        self.repeat_row.set_model(Gtk.StringList.new([label for label, _rule in self._rules]))
        self.repeat_row.set_selected(at)
        self._reminders: list[int | None] = []
        self._fill_reminders(task.reminder)
        self.timed_row.connect("notify::active", lambda *_args: self._fill_reminders(None))

        self._steps = Gtk.ListBox(css_classes=["boxed-list"], selection_mode=Gtk.SelectionMode.NONE)
        self.steps_group.add(self._steps)
        for step in task.steps:
            self._add_step(step)
        self._add_row = add_row(_("Add _Step"), "list-add-symbolic", lambda *_args: self._new_step())
        self._steps.append(self._add_row)
        self._add_row.set_visible(not task.readonly)
        self.steps_group.set_visible(bool(task.steps) or not task.readonly)

        self.priority_row.set_model(Gtk.StringList.new([_(label) for label, _n in PRIORITIES]))
        level = _priority_level(task.priority)
        self.priority_row.set_selected([n for _l, n in PRIORITIES].index(level))

        if task.list and task.list not in [c.uid for c in lists]:
            lists = lists + [CalendarChoice(task.list, _("Read-only list"), "")]
        self._lists = lists
        self.list_row.set_model(Gtk.StringList.new([c.name for c in lists]))
        uids = [c.uid for c in lists]
        self.list_row.set_selected(uids.index(task.list) if task.list in uids else 0)
        self.notes_view.get_buffer().set_text(task.notes)
        self.delete_group.set_visible(on_delete is not None and not task.readonly)
        self.aside_group.set_visible(on_set_aside is not None)
        self.aside_row.connect("activated", lambda _r: self._leave(on_set_aside))
        self.delete_row.connect("activated", lambda _r: self._delete())

        if task.readonly:
            self.cancel_button.set_visible(False)
            self.save_button.set_visible(False)
            self.header.set_show_end_title_buttons(True)
            self.readonly_banner.set_revealed(True)
            for row in (self.done_row, self.due_row, self.list_row, self.priority_row):
                row.set_sensitive(False)
            self.title_row.set_editable(False)
            self.notes_view.set_editable(False)
        else:
            self.set_default_widget(self.save_button)
            self.set_focus(self.title_row)
        self._validate()
        if not task.readonly:
            confirm_discard(
                self,
                self.result,
                _("Discard Task?") if new else _("Discard Changes?"),
                _("The new task won’t be added.") if new else _("Your changes to this task won’t be saved."),
            )

    def _fill_reminders(self, chosen: int | None) -> None:
        """Before the time it's due, or at a time of the day it's due or one before."""
        timed = self.timed_row.get_active()
        self._reminders = list(TIMED_REMINDERS if timed else DAY_REMINDERS)
        if chosen not in self._reminders:
            self._reminders.append(chosen)
        labels = [due_reminder_text(minutes, timed) for minutes in self._reminders]
        self.reminder_row.set_model(Gtk.StringList.new(labels))
        self.reminder_row.set_selected(self._reminders.index(chosen))

    def _step_rows(self) -> list[StepRow]:
        rows, row = [], self._steps.get_first_child()
        while row is not None:
            if isinstance(row, StepRow):
                rows.append(row)
            row = row.get_next_sibling()
        return rows

    def _add_step(self, step: Task, at: int = -1) -> StepRow:
        row = StepRow(step, self._task.readonly, lambda r: self._new_step(r), self._remove_step)
        self._steps.insert(row, at)
        return row

    def _new_step(self, after: StepRow | None = None) -> None:
        """Enter in one step goes on to the next, as in a list on paper."""
        rows = self._step_rows()
        at = after.get_index() + 1 if after else len(rows)
        empty = rows[at] if after and at < len(rows) and not rows[at].text.get_text() else None
        if after and not after.text.get_text().strip():
            return
        row = empty or self._add_step(Task("", uid=str(uuid.uuid4())), at)
        row.text.grab_focus()

    def _remove_step(self, row: StepRow) -> None:
        at = row.get_index()
        self._steps.remove(row)
        rows = self._step_rows()
        (rows[min(at, len(rows) - 1)].text if rows else self._add_row).grab_focus()

    def _validate(self) -> None:
        self.save_button.set_sensitive(bool(self.title_row.get_text().strip()))

    def result(self) -> Task:
        buffer = self.notes_view.get_buffer()
        due = None
        if self.due_row.get_enable_expansion():
            due = self._date.get_date()
            if self.timed_row.get_active():
                due = datetime.combine(due, self._time.get_time())
        chosen = self._lists[self.list_row.get_selected()].uid
        t = self._task
        chosen_priority = PRIORITIES[self.priority_row.get_selected()][1]
        return Task(
            title=self.title_row.get_text().strip(),
            due=due,
            done=self.done_row.get_active(),
            notes=buffer.get_text(buffer.get_start_iter(), buffer.get_end_iter(), False).strip(),
            list=t.list or chosen,
            new_list=chosen if chosen != t.list else None,
            uid=t.uid,
            raw=t.raw,
            priority=t.priority if chosen_priority == _priority_level(t.priority) else chosen_priority,
            rrule=self._rules[self.repeat_row.get_selected()][1] if due else "",
            reminder=self._reminders[self.reminder_row.get_selected()] if due else None,
            parent=t.parent,
            order=t.order,
            steps=[step for row in self._step_rows() if (step := row.result()).title or row.untitled],
        )

    def _save(self) -> None:
        if self.save_button.get_sensitive():
            self._leave()

    def _leave(self, then: Callable[[Task], None] | None = None) -> None:
        """Save it if it was changed, and go on to something else."""
        task, changed = self.result(), self.save_button.get_sensitive()
        self.force_close()
        if changed and not self._task.readonly and not (then and self._unchanged(task)):
            self._on_save(task)
        if then:
            then(task)

    def _unchanged(self, task: Task) -> bool:
        t = self._task
        return replace(task, raw=t.raw) == t

    def _delete(self) -> None:
        self.force_close()
        self._on_delete()
