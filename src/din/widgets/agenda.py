# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Agenda view: the coming days as lists of events."""

from __future__ import annotations

import time as clock
from collections.abc import Iterator
from datetime import date, datetime, time, timedelta

from gi.repository import Adw, Gdk, GLib, Gtk, Pango

from ..i18n import N_, _
from ..model.dates import date_format
from ..model.models import Occurrence, days_covered
from .draw import fmt_time_range, uses_12h_clock
from .emptypage import EmptyPage
from .style import color_css_class
from .tasks import task_row

DAYS = 30
KEEP_SECONDS = 60  # its rows, once another view is shown
BUILD_SECONDS = 0.012  # time spent building rows before letting the window draw
BATCH = 100  # rows built at a time: the next ones once you scroll near the end
AHEAD = 3  # screens: how near that is


def day_names(d: date) -> tuple[str, str]:
    """A day's two lines beside its events: "Today" and "December 23"."""
    today = date.today()
    if d == today:
        name = _("Today")
    elif d == today + timedelta(days=1):
        name = _("Tomorrow")
    else:
        name = d.strftime("%A")
    form = date_format(N_("%B %-d")) if d.year == today.year else date_format(N_("%B %-d, %Y"))
    return name, d.strftime(form)


def day_heading(d: date) -> str:
    today = date.today()
    if d == today:
        return _("Today, {date}").format(date=d.strftime(date_format(N_("%B %-d"))))
    if d == today + timedelta(days=1):
        return _("Tomorrow, {date}").format(date=d.strftime(date_format(N_("%B %-d"))))
    return d.strftime(
        date_format(N_("%A, %B %-d")) if d.year == today.year else date_format(N_("%A, %B %-d, %Y"))
    )


def when_text(occ: Occurrence, d: date) -> str:
    if occ.is_banner:
        days = list(days_covered(occ.start, occ.end))
        if len(days) > 1:
            return _("All day, {n} of {total}").format(n=days.index(d) + 1, total=len(days))
        return _("All day")
    return fmt_time_range(occ.start, occ.end)


class AgendaView(Gtk.ScrolledWindow):
    def __init__(self, host):
        super().__init__(hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True)
        self.host = host
        self._stacked = False  # narrow windows: the day above its events, not beside them
        self.anchor = date.today()
        self._rows: list[Gtk.ListBoxRow] = []
        # date -> (what the day shows, its section widget, its event rows)
        self._days: dict[date, tuple[tuple, Gtk.Widget, list[Gtk.ListBoxRow]]] = {}
        self._occs: list[Occurrence] = []
        self._letting_go = 0  # the timer that drops the rows of a view no longer shown
        self._generation = 0  # of set_occurrences calls, to stop building for older ones
        self._at_once = True  # the rows being built are shown one by one, not together
        self._waiting: Iterator[bool] | None = None  # the days still to build, until you scroll
        self._built_for: date | None = None  # the anchor that _days belongs to
        self._box = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL,
            spacing=20,
            margin_top=8,
            margin_bottom=24,
            margin_start=24,
            margin_end=24,
        )
        self._empty = EmptyPage(
            "x-office-calendar-symbolic",
            _("No Upcoming Events"),
            _("Nothing in the next 30 days."),
            [
                _("Type an event the way you’d say it, such as “Lunch with Sam tomorrow 1pm”"),
                _("Or drop an .ics file here to add its events"),
                _("Check that your calendars are ticked in the sidebar"),
            ],
        )
        self._empty.set_button(_("_New Event"), host.new_event, "list-add-symbolic")
        stack = Gtk.Stack()
        stack.add_named(Adw.Clamp(child=self._box, maximum_size=908, tightening_threshold=720), "list")
        stack.add_named(self._empty, "empty")
        self._stack = stack
        self.set_child(stack)
        for signal in ("changed", "value-changed"):
            self.get_vadjustment().connect(signal, lambda _a: self._go_on())

    # -- interface shared with the other views --------------------------------

    def set_anchor(self, d: date) -> None:
        self.anchor = d

    def set_target(self, target) -> None:
        pass

    def set_selected(self, keys) -> None:
        pass  # the focused row is the selection; its focus ring shows it

    def left(self, away: bool) -> None:
        """Another view is shown (or this one is again). Rows take a lot of memory,
        so they aren't kept for long; coming back builds them again."""
        if self._letting_go:
            GLib.source_remove(self._letting_go)
            self._letting_go = 0
        if away and self._days:
            self._letting_go = GLib.timeout_add_seconds(KEEP_SECONDS, self._drop_rows)

    def _drop_rows(self) -> bool:
        self._letting_go = 0
        self._generation += 1  # stops building the rest
        self._occs, self._days, self._rows, self._waiting = [], {}, [], None
        self._remove_sections(set())
        self.host.trimmer.soon()
        return GLib.SOURCE_REMOVE

    def _remove_sections(self, kept: set[Gtk.Widget]) -> None:
        child = self._box.get_first_child()
        while child:
            following = child.get_next_sibling()
            if child not in kept:
                self._box.remove(child)
            child = following

    def set_occurrences(self, occs: list[Occurrence]) -> None:
        self._occs = occs
        by_day: dict[date, list[Occurrence]] = {}
        start, end = self.visible_range()
        for occ in occs:
            for d in days_covered(occ.start, occ.end):
                if start.date() <= d < end.date():
                    by_day.setdefault(d, []).append(occ)
        tasks_by_day: dict[date, list] = {}
        for task in self.host.backend.tasks():
            if task.due_date and start.date() <= task.due_date < end.date():
                tasks_by_day.setdefault(task.due_date, []).append(task)
        # Building rows is slow, so a day is only built again when what it shows
        # changed. Changed events and tasks are new objects, so identity tells.
        self._stacked = self.host.narrow
        old, self._days, self._rows = self._days, {}, []
        todo = []
        for d in sorted(set(by_day) | set(tasks_by_day)):
            events, tasks = by_day.get(d, []), tasks_by_day.get(d, [])
            day = old.get(d)
            todo.append((d, day if day and day[0] == self._shows(events, tasks) else None, events, tasks))
        self._remove_sections({day[1] for _d, day, _o, _t in todo if day})
        self._stack.set_visible_child_name("list" if todo else "empty")
        # The same period again: as far down as it was, so that nothing jumps.
        reached = max(old, default=None) if self._built_for == self.anchor else None
        self._built_for = self.anchor
        self._generation += 1
        self._at_once, self._waiting = True, None
        self._build(self._generation, self._steps(todo, reached or start.date()))

    def _shows(self, occs: list[Occurrence], tasks: list) -> tuple:
        """All that a day's rows depend on."""
        backend, now = self.host.backend, datetime.now()
        return (
            now.date(),
            uses_12h_clock(),
            self._stacked,
            tuple(id(t) for t in tasks),
            tuple(
                (
                    id(o.event),
                    o.start,
                    o.end,
                    o.color,
                    getattr(backend.calendar(o.event.calendar), "name", ""),
                    self.host.place_warning(o),
                    o.end <= now,
                )
                for o in occs
            ),
        )

    def _build(self, generation: int, steps: Iterator[bool]) -> bool:
        """Put the days in place, building the new ones a little at a time, so that the
        window keeps drawing: the first rows appear at once, the others are built between
        frames and shown together (adding them one by one would lay out the growing list
        each time)."""
        if generation != self._generation:
            return GLib.SOURCE_REMOVE  # the agenda changed again meanwhile
        stop = clock.perf_counter() + BUILD_SECONDS
        for enough in steps:
            if enough:
                self._at_once, self._waiting = False, steps
                break
            if clock.perf_counter() > stop:
                self._at_once = False
                GLib.idle_add(self._build, generation, steps)
                break
        return GLib.SOURCE_REMOVE

    def _go_on(self) -> None:
        """Scrolled, or laid out: near the end of what's built, build more."""
        at = self.get_vadjustment()
        if self._waiting and at.get_value() + (1 + AHEAD) * at.get_page_size() >= at.get_upper():
            steps, self._waiting = self._waiting, None
            GLib.idle_add(self._build, self._generation, steps)

    def _steps(self, todo: list, reached: date) -> Iterator[bool]:
        """Builds a row with each step. True: enough for now (but not before the day reached)."""
        previous, ready, count = None, [], 0
        for n, (d, day, occs, tasks) in enumerate(todo, 1):
            if day is not None:
                section = day[1]
                self._rows.extend(day[2])
            else:
                section, listbox = self._section(d)
                rows, late = [], []
                shown = self._shows(occs, tasks)
                if in_place := self._at_once:
                    previous = self._place(section, previous)
                for it in (*occs, *tasks):
                    if isinstance(it, Occurrence):
                        row = self._row(it, d)
                        rows.append(row)
                        self._rows.append(row)
                    else:
                        row = self._task_row(it)
                    if self._at_once:
                        listbox.append(row)
                    else:
                        late.append(row)
                    yield False
                for row in late:
                    listbox.append(row)
                day = (shown, section, rows)
                if in_place:
                    section = None
            self._days[d] = day
            if section is not None and self._at_once:
                previous = self._place(section, previous)
            elif section is not None:
                ready.append(section)
            count += len(occs) + len(tasks)
            enough = count >= BATCH and d >= reached and n < len(todo)
            if enough or n == len(todo):
                for section in ready:
                    previous = self._place(section, previous)
                ready, count = [], 0
            if enough:
                # Kept days after this wait too, or the ones between would seem to be missing.
                for _d, later, _occs, _tasks in todo[n:]:
                    if later is not None and later[1].get_parent() is self._box:
                        self._box.remove(later[1])
                yield True

    def _place(self, section: Gtk.Widget, previous: Gtk.Widget | None) -> Gtk.Widget:
        if section.get_parent() is None:
            self._box.insert_child_after(section, previous)
        elif section.get_prev_sibling() is not previous:
            self._box.reorder_child_after(section, previous)
        return section

    def _section(self, d: date) -> tuple[Gtk.Widget, Gtk.ListBox]:
        """A day's heading, and the list for its events and tasks."""
        side = Gtk.Orientation.VERTICAL if self._stacked else Gtk.Orientation.HORIZONTAL
        section = Gtk.Box(orientation=side, spacing=8 if self._stacked else 16)
        name, day = day_names(d)
        heading = Gtk.Box(
            orientation=Gtk.Orientation.HORIZONTAL if self._stacked else Gtk.Orientation.VERTICAL,
            spacing=8 if self._stacked else 0,
            valign=Gtk.Align.START,
            margin_top=0 if self._stacked else 14,
            width_request=-1 if self._stacked else 128,
            accessible_role=Gtk.AccessibleRole.HEADING,
        )
        heading.update_property([Gtk.AccessibleProperty.LABEL], [day_heading(d)])
        heading.append(Gtk.Label(label=name, xalign=0, css_classes=["heading"]))
        heading.append(Gtk.Label(label=day, xalign=0, css_classes=["caption", "dimmed"]))
        section.append(heading)
        listbox = Gtk.ListBox(
            selection_mode=Gtk.SelectionMode.NONE,
            hexpand=True,
            valign=Gtk.Align.START,
            css_classes=["boxed-list", "agenda-list"],
        )
        listbox.connect("row-activated", self._on_row_activated)
        section.append(listbox)
        return section, listbox

    def _on_row_activated(self, _list, row) -> None:
        if hasattr(row, "occurrence"):
            self.host.show_event(row.occurrence, row, None, Gtk.PositionType.BOTTOM)

    def _task_row(self, task) -> Gtk.Widget:
        """A task: its check box where the events have their color, and its title."""
        row = task_row(task, self.host.toggle_task, self.host.edit_task, show_due=False)
        row.add_suffix(Gtk.Label(label=_("Task"), css_classes=["dimmed", "caption"]))
        return row

    def _row(self, occ: Occurrence, d: date) -> Gtk.ListBoxRow:
        """An event: its color, when, what and where, and its calendar."""
        ended = occ.end <= datetime.now()
        warning = self.host.place_warning(occ)  # its place won't be open then
        cal = self.host.backend.calendar(occ.event.calendar)
        when = Gtk.Label(label=when_text(occ, d), xalign=0, css_classes=["dimmed", "numeric"])
        title = Gtk.Label(
            label=occ.event.title, xalign=0, ellipsize=Pango.EllipsizeMode.END, css_classes=["agenda-title"]
        )
        texts = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True, valign=Gtk.Align.CENTER)
        texts.append(title)
        if self._stacked:
            when.add_css_class("caption")
            texts.append(when)
        details = " · ".join(part for part in (occ.event.location, warning) if part)
        if details:
            texts.append(
                Gtk.Label(
                    label=details,
                    xalign=0,
                    ellipsize=Pango.EllipsizeMode.END,
                    css_classes=["caption", "dimmed"],
                )
            )
        content = Gtk.Box(spacing=12, margin_top=8, margin_bottom=8)
        content.append(
            Gtk.Box(valign=Gtk.Align.CENTER, css_classes=["event-bar", color_css_class(occ.color)])
        )
        if not self._stacked:
            when.set_size_request(150, -1)
            content.append(when)
        content.append(texts)
        if warning:
            content.append(
                Gtk.Image(icon_name="dialog-warning-symbolic", tooltip_text=warning, css_classes=["warning"])
            )
        if ended or cal:
            content.append(
                Gtk.Label(
                    label=_("Ended") if ended else cal.name,
                    css_classes=["dimmed", "caption"],
                    ellipsize=Pango.EllipsizeMode.END,
                    max_width_chars=18,
                )
            )
        row = Gtk.ListBoxRow(child=content, activatable=True)
        if ended:
            row.add_css_class("ended")
        row.occurrence = occ
        # The handlers ask for the row instead of keeping it: a row that keeps itself is
        # never freed, and the Agenda makes new ones all the time.
        focus = Gtk.EventControllerFocus()
        focus.connect("enter", lambda *_args: self.host.select(occ, d))
        row.add_controller(focus)

        def menu(gesture: Gtk.Gesture, x: float, y: float) -> None:
            gesture.set_state(Gtk.EventSequenceState.CLAIMED)  # letting go doesn't open the event
            self.host.select(occ, d)
            self.host.show_context_menu(gesture.get_widget(), x, y)

        click = Gtk.GestureClick(button=Gdk.BUTTON_SECONDARY)
        click.connect("pressed", lambda g, _n, x, y: menu(g, x, y))
        row.add_controller(click)
        long_press = Gtk.GestureLongPress(touch_only=True)
        long_press.connect("pressed", menu)
        row.add_controller(long_press)
        # The best view for screen readers: each event is named in full, and its
        # menu opens from the keyboard too (Menu or Shift+F10).
        row.update_property([Gtk.AccessibleProperty.LABEL], [self.host.spoken_event(occ)])
        keys = Gtk.EventControllerKey()
        keys.connect(
            "key-pressed",
            lambda c, keyval, _code, state: self._on_row_key(c.get_widget(), occ, d, keyval, state),
        )
        row.add_controller(keys)
        return row

    def _on_row_key(self, row, occ: Occurrence, d: date, keyval: int, state: Gdk.ModifierType) -> bool:
        if keyval == Gdk.KEY_Menu or (keyval == Gdk.KEY_F10 and state & Gdk.ModifierType.SHIFT_MASK):
            self.host.select(occ, d)
            self.host.show_context_menu(row, row.get_width() / 2, row.get_height() / 2)
            return True
        return False

    def visible_range(self) -> tuple[datetime, datetime]:
        start = datetime.combine(self.anchor, time())
        return start, start + timedelta(days=DAYS)

    def next_anchor(self, direction: int) -> date:
        return self.anchor + timedelta(days=DAYS * direction)

    def period_title(self) -> str:
        a, b = self.anchor, self.anchor + timedelta(days=DAYS - 1)
        return f"{a.strftime(date_format(N_('%b %-d')))} – {b.strftime(date_format(N_('%b %-d')))}"

    def page_title(self) -> str:
        return _("Agenda")

    def tick(self) -> None:
        self.set_occurrences(self._occs)  # events end; only the days that changed are built again

    def grab_focus(self) -> bool:
        return self._rows[0].grab_focus() if self._rows else super().grab_focus()
