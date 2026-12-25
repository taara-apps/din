# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Templates: their list, the form to make one, and quick add's suggestions."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from datetime import datetime, time, timedelta

from gi.repository import Adw, Gio, GLib, Gtk, Pango

from ..i18n import N_, _, ngettext
from ..model.models import DEFAULT_COLOR, Event
from ..model.templates import Template, Templates
from .dialogs import FormDialog, add_row, menu_item, menu_style
from .draw import fmt_length, fmt_time, fmt_time_range
from .editor import REMINDER_CHOICES, CalendarChoice, reminder_label
from .pickers import TimeButton, fmt_date
from .style import event_dot

LENGTHS = [15, 30, 45, 60, 90, 120, 180, 240, 480]
ALL_DAY = 0  # in the list of lengths
DAY = datetime(2026, 1, 1)  # any, to write times of the day


def _starts(template: Template) -> datetime:
    return DAY + timedelta(minutes=template.at or 0)


def length_text(template: Template) -> str:
    """ "1 hour", "6:00 AM – 2:00 PM" or "All day"."""
    length = timedelta(minutes=template.minutes)
    if template.all_day:
        return _("All day")
    if template.at is not None:
        return fmt_time_range(_starts(template), _starts(template) + length)
    return _length(template.minutes)


def _length(minutes: int) -> str:
    if minutes % 60:
        return fmt_length(timedelta(minutes=minutes))
    return ngettext("{n} hour", "{n} hours", minutes // 60).format(n=minutes // 60)


def describe(template: Template, calendar: str) -> str:
    """ "1 hour · Fitness · 30 minutes before"."""
    parts = [length_text(template), calendar]
    if template.reminders:
        parts.append(reminder_label(template.reminders[0], _starts(template) if template.all_day else None))
    return " · ".join(part for part in parts if part)


class TemplateForm(FormDialog):
    """Make or change a template. What it has no row for (notes, links, color and more
    reminders) stays as it was: Save as Template… in an event sets those."""

    def __init__(
        self,
        template: Template | None,
        calendars: list[CalendarChoice],
        taken: Callable[[str], Template | None],
        on_save: Callable[[Template], None],
        heading: str,
    ):
        self._template = template or Template(name="")
        self._taken, self._on_save = taken, on_save
        old = self._template
        self._name = Adw.EntryRow(title=_("_Name"), use_underline=True, text=old.name)

        own = old.minutes if not old.all_day else ALL_DAY
        self._lengths = sorted({*LENGTHS, own} - {ALL_DAY}) + [ALL_DAY]
        labels = [_length(m) if m else _("All Day") for m in self._lengths]
        self._length = Adw.ComboRow(title=_("_Length"), use_underline=True, model=Gtk.StringList.new(labels))
        self._length.set_selected(self._lengths.index(own))

        self._fixed = Adw.SwitchRow(
            title=_("Always at the _Same Time"), use_underline=True, active=old.at is not None
        )
        at = 9 * 60 if old.at is None else old.at
        self._time = TimeButton(time(at // 60, at % 60), lambda: None)
        self._starts_row = Adw.ActionRow(title=_("_Starts"), use_underline=True)
        self._starts_row.add_suffix(self._time)
        self._starts_row.set_activatable_widget(self._time)

        self._uids = [c.uid for c in calendars]
        self._calendar = Adw.ComboRow(
            title=_("Ca_lendar"), use_underline=True, model=Gtk.StringList.new([c.name for c in calendars])
        )
        if old.calendar in self._uids:
            self._calendar.set_selected(self._uids.index(old.calendar))
        self._where = Adw.EntryRow(title=_("L_ocation"), use_underline=True, text=old.location)

        first = old.reminders[0] if old.reminders else None
        self._reminders: list[int | None] = [None, *(value for _label, value in REMINDER_CHOICES)]
        if first not in self._reminders:
            self._reminders.append(first)
        self._reminder = Adw.ComboRow(
            title=_("_Reminder"),
            use_underline=True,
            model=Gtk.StringList.new(
                [_("None") if m is None else reminder_label(m, DAY) for m in self._reminders]
            ),
        )
        self._reminder.set_selected(self._reminders.index(first))

        super().__init__(
            heading,
            "",
            [
                self._name,
                self._length,
                self._fixed,
                self._starts_row,
                self._calendar,
                self._where,
                self._reminder,
            ],
            _("_Save"),
            self._save,
        )
        self._name.connect("changed", lambda _r: self._update())
        self._length.connect("notify::selected", lambda *_args: self._update())
        self._fixed.connect("notify::active", lambda *_args: self._update())
        self._update()

    def _update(self) -> None:
        all_day = self._lengths[self._length.get_selected()] == ALL_DAY
        self._fixed.set_visible(not all_day)
        self._starts_row.set_visible(not all_day and self._fixed.get_active())
        self.set_ready(bool(self._name.get_text().strip()))

    def _save(self) -> str | None:
        old, name = self._template, " ".join(self._name.get_text().split())
        other = self._taken(name)
        if other is not None and other.id != old.id:
            return _("There’s already a template called “{name}”.").format(name=other.name)
        minutes = self._lengths[self._length.get_selected()]
        all_day = minutes == ALL_DAY
        at = self._time.get_time()
        reminder = self._reminders[self._reminder.get_selected()]
        self._on_save(
            replace(
                old,
                name=name,
                minutes=(old.minutes if old.all_day else 1440) if all_day else minutes,
                all_day=all_day,
                at=at.hour * 60 + at.minute if self._fixed.get_active() and not all_day else None,
                calendar=self._uids[self._calendar.get_selected()] if self._uids else "",
                location=self._where.get_text().strip(),
                reminders=(() if reminder is None else (reminder, *old.reminders[1:])),
            )
        )
        return None


class TemplatesDialog(Adw.Dialog):
    def __init__(
        self,
        templates: Templates,
        calendars: list[CalendarChoice],
        on_change: Callable[[], None],
        on_use: Callable[[Template], None],
    ):
        super().__init__(title=_("Templates"), content_width=520)
        self._templates, self._on_change, self._on_use = templates, on_change, on_use
        self._calendars = {c.uid: c for c in calendars}
        self._list = Gtk.ListBox(css_classes=["boxed-list"], selection_mode=Gtk.SelectionMode.NONE)
        self._list.connect("row-activated", self._activated)
        note = Gtk.Box(spacing=12, margin_start=4)
        note.append(
            Gtk.Image(
                icon_name="help-about-symbolic",
                valign=Gtk.Align.START,
                css_classes=["dimmed"],
                accessible_role=Gtk.AccessibleRole.PRESENTATION,
            )
        )
        note.append(
            Gtk.Label(
                label=_("Pick one when you add an event, or type its name: “gym session friday 6pm”."),
                xalign=0,
                wrap=True,
                css_classes=["caption", "dimmed"],
            )
        )
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=20, css_classes=["form"])
        box.append(self._list)
        box.append(note)
        view = Adw.ToolbarView(
            content=Gtk.ScrolledWindow(
                child=box, hscrollbar_policy=Gtk.PolicyType.NEVER, propagate_natural_height=True
            )
        )
        view.add_top_bar(Adw.HeaderBar())
        self._toasts = Adw.ToastOverlay(child=view)
        self.set_child(self._toasts)
        actions = Gio.SimpleActionGroup()
        for name, run in (("use", self._use), ("edit", self._edit), ("delete", self._delete)):
            action = Gio.SimpleAction.new(name, GLib.VariantType.new("s"))
            action.connect("activate", lambda _a, value, run=run: run(self._get(value.get_string())))
            actions.add_action(action)
        self.insert_action_group("template", actions)
        self._fill()

    def let_go(self) -> None:
        """Closed: the actions keep this dialog (see letgo.py)."""
        self.insert_action_group("template", None)

    def _get(self, id_: str) -> Template:
        return next(t for t in self._templates.all if t.id == id_)

    def _fill(self) -> None:
        self._list.remove_all()
        for template in self._templates.all:
            self._list.append(self._row(template))
        self._list.append(add_row(_("_New Template…"), "list-add-symbolic", self._new))

    def _row(self, template: Template) -> Adw.ActionRow:
        calendar = self._calendars.get(template.calendar)
        row = Adw.ActionRow(
            title=template.name,
            subtitle=describe(template, calendar.name if calendar else ""),
            use_markup=False,
            title_lines=1,
            activatable=True,
            css_classes=["template"],
        )
        if color := template.color or (calendar and calendar.color):
            row.add_prefix(event_dot(color))
        menu = Gio.Menu()
        menu.append_item(menu_item(_("_Add Event…"), "template.use", "list-add-symbolic", template.id))
        menu.append_item(menu_item(_("_Edit…"), "template.edit", "document-edit-symbolic", template.id))
        menu.append_item(menu_item(_("_Delete"), "template.delete", "user-trash-symbolic", template.id))
        popover = Gtk.PopoverMenu.new_from_model(menu)
        menu_style(popover)
        more = Gtk.MenuButton(
            icon_name="view-more-symbolic",
            popover=popover,
            valign=Gtk.Align.CENTER,
            tooltip_text=_("More Options"),
            css_classes=["flat", "circular"],
        )
        row.add_suffix(more)
        row.template = template
        return row

    def _activated(self, _list, row) -> None:
        if hasattr(row, "template"):
            self._edit(row.template)

    def _changed(self) -> None:
        self._fill()
        self._on_change()

    def _form(self, template: Template | None, heading: str) -> None:
        def save(new: Template) -> None:
            self._templates.put(new)
            self._changed()

        calendars = list(self._calendars.values())
        TemplateForm(template, calendars, self._templates.named, save, heading).present(self)

    def _new(self) -> None:
        self._form(None, _("New Template"))

    def _edit(self, template: Template) -> None:
        self._form(template, _("Edit Template"))

    def _use(self, template: Template) -> None:
        self.close()
        self._on_use(template)

    def _delete(self, template: Template) -> None:
        place = self._templates.remove(template)
        self._changed()
        toast = Adw.Toast(
            title=_("Template “{name}” deleted").format(name=template.name),
            button_label=_("_Undo"),
            use_markup=False,
        )

        def undo(_toast) -> None:
            self._templates.put(template, place)
            self._changed()

        toast.connect("button-clicked", undo)
        self._toasts.add_toast(toast)


class Suggestions(Gtk.Box):
    """Under quick add's text: templates and events used before whose title begins like
    what's typed. Down or Tab goes to them; picking one puts its name in the text."""

    __gtype_name__ = "DinSuggestions"

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.set_orientation(Gtk.Orientation.VERTICAL)  # not above: a template ignores those
        self.set_spacing(8)
        self.set_visible(False)
        self._shown: list = []
        self.on_pick: Callable[[Template], None] = lambda _template: None

    def show_these(
        self, templates: list[Template], before: list[Event], calendar: Callable[[str], CalendarChoice | None]
    ) -> None:
        shown = [templates, [(ev.calendar, ev.uid, ev.start) for ev in before]]
        if shown == self._shown:
            return
        self._shown = shown
        while child := self.get_first_child():
            self.remove(child)
        rows = []
        for t in templates:
            cal = calendar(t.calendar)
            rows.append((t, describe(replace(t, reminders=()), cal.name if cal else "")))
        self._section(N_("Templates"), rows, calendar)
        rows = []
        for ev in before:
            when = [fmt_date(ev.start.date())] + ([] if ev.all_day else [fmt_time(ev.start)])
            cal = calendar(ev.calendar)
            rows.append((Template.of(ev), " · ".join([*when, *([cal.name] if cal else [])])))
        self._section(N_("Used Before"), rows, calendar)
        self.set_visible(bool(templates or before))

    def _section(self, title: str, rows: list, calendar) -> None:
        if not rows:
            return
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        box.append(Gtk.Label(label=_(title), xalign=0, css_classes=["suggestions-title"]))
        listbox = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, css_classes=["suggestions"])
        listbox.update_property([Gtk.AccessibleProperty.LABEL], [_(title)])
        listbox.connect("row-activated", lambda _l, row: self.on_pick(row.template))
        for template, detail in rows:
            line = Gtk.Box(spacing=12)
            cal = calendar(template.calendar)
            dot = event_dot(template.color or (cal.color if cal else DEFAULT_COLOR))
            dot.set_valign(Gtk.Align.CENTER)
            line.append(dot)
            text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
            for label, classes in ((template.name, ["strong"]), (detail, ["caption", "dimmed"])):
                text.append(
                    Gtk.Label(
                        label=label,
                        xalign=0,
                        ellipsize=Pango.EllipsizeMode.END,
                        max_width_chars=36,
                        css_classes=classes,
                    )
                )
            line.append(text)
            row = Gtk.ListBoxRow(child=line)
            row.update_property([Gtk.AccessibleProperty.LABEL], [f"{template.name}, {detail}"])
            row.template = template
            listbox.append(row)
        box.append(listbox)
        self.append(box)
