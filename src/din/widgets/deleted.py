# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Recently Deleted: what was deleted in the last 30 days, each with a Restore button."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime, timedelta
from typing import TYPE_CHECKING

from gi.repository import Adw, Gtk

from ..i18n import N_, _, ngettext
from ..model import ical, repeat
from ..model.dates import date_format
from ..model.trash import TASK, Deleted
from .draw import fmt_time, week_start
from .emptypage import EmptyPage
from .style import event_dot

if TYPE_CHECKING:
    from ..changes import Changes
    from ..model.eds import Backend
    from ..window import Window

PAGE = 100  # rows made at once: a big selection can be deleted in one go


def _describe(entry: Deleted) -> tuple[str, str, str | None]:
    """Its title, when it was (with its calendar), and a color of its own."""
    comps, _zones, resolve = ical.read_kept(entry.text)
    if entry.kind == TASK:
        title = ical.task_from_component(comps[0], resolve).title
        return title or _("Untitled"), _("Task · {list}").format(list=entry.calendar_name), None
    ev = ical.event_from_component(comps[0], resolve)
    title = ev.title or _("Untitled")
    if ev.repeats and not entry.one:
        when = repeat.sentence(ev)
        if not ev.all_day:
            when = _("{rule}, {time}").format(rule=when, time=fmt_time(ev.start))
    elif ev.all_day:
        when = _("Was {day}").format(day=ev.start.strftime(date_format(N_("%a, %b %-d"))))
    else:
        when = _("Was {day}, {time}").format(
            day=ev.start.strftime(date_format(N_("%a, %b %-d"))), time=fmt_time(ev.start)
        )
    return title, f"{when} · {entry.calendar_name}", ev.color


def _section(deleted: date, today: date) -> str:
    if deleted >= today:
        return _("Today")
    if deleted == today - timedelta(days=1):
        return _("Yesterday")
    this_week = week_start(today)
    if deleted >= this_week:
        return _("Earlier This Week")
    if deleted >= this_week - timedelta(days=7):
        return _("Last Week")
    return _("Earlier")


class DeletedDialog(Adw.Dialog):
    def __init__(
        self,
        entries: Callable[[], list[Deleted]],
        on_restore: Callable[[Deleted, str], None],
        on_delete_all: Callable[[], None],
    ):
        super().__init__(title=_("Recently Deleted"), content_width=560)
        self._entries, self._on_restore = entries, on_restore
        self._limit = PAGE
        self._buttons: list[Gtk.Button] = []
        self._list = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=20)
        note = Gtk.Box(spacing=12, margin_start=4)
        note.append(
            Gtk.Image(
                icon_name="din-recently-deleted-symbolic",
                css_classes=["dimmed"],
                accessible_role=Gtk.AccessibleRole.PRESENTATION,
            )
        )
        note.append(
            Gtk.Label(
                label=_("Kept for 30 days, then removed for good."),
                xalign=0,
                wrap=True,
                css_classes=["caption", "dimmed"],
            )
        )
        delete_all = Gtk.Button(
            label=_("Delete All for Good…"), halign=Gtk.Align.END, css_classes=["destructive"]
        )
        delete_all.connect("clicked", lambda _b: on_delete_all())
        full = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=20, css_classes=["form"])
        full.append(note)
        full.append(self._list)
        full.append(delete_all)
        self._stack = Gtk.Stack(vhomogeneous=False)
        self._stack.add_named(
            Gtk.ScrolledWindow(
                child=full, hscrollbar_policy=Gtk.PolicyType.NEVER, propagate_natural_height=True
            ),
            "full",
        )
        empty = EmptyPage(
            "din-recently-deleted-symbolic",
            _("Nothing Here"),
            _("Events and tasks you delete stay here for 30 days, so you can change your mind."),
        )
        empty.set_size_request(-1, 320)
        self._stack.add_named(empty, "empty")
        view = Adw.ToolbarView(content=self._stack)
        view.add_top_bar(Adw.HeaderBar())
        self.toasts = Adw.ToastOverlay(child=view)
        self.set_child(self.toasts)
        self.refresh()

    def refresh(self) -> None:
        """Show what's there now. The keyboard focus stays about where it was."""
        focused = next((i for i, b in enumerate(self._buttons) if b.has_focus()), None)
        while child := self._list.get_first_child():
            self._list.remove(child)
        self._buttons = []
        entries, today, section, rows = self._entries(), date.today(), None, None
        for entry in entries[: self._limit]:
            try:
                title, subtitle, color = _describe(entry)
            except ValueError:  # damaged: there's nothing to restore
                continue
            name = _section(datetime.fromtimestamp(entry.at).date(), today)
            if name != section:
                section = name
                group = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
                group.append(
                    Gtk.Label(
                        label=name,
                        xalign=0,
                        margin_start=4,
                        css_classes=["heading"],
                        accessible_role=Gtk.AccessibleRole.HEADING,
                    )
                )
                rows = Gtk.ListBox(css_classes=["boxed-list"], selection_mode=Gtk.SelectionMode.NONE)
                group.append(rows)
                self._list.append(group)
            rows.append(self._row(entry, title, subtitle, color or entry.color))
        if len(entries) > self._limit:
            more = Gtk.Button(label=_("Show More"), halign=Gtk.Align.CENTER)
            more.connect("clicked", lambda _b: self._show_more())
            self._list.append(more)
        self._stack.set_visible_child_name("full" if self._buttons else "empty")
        if focused is not None and self._buttons:
            self._buttons[min(focused, len(self._buttons) - 1)].grab_focus()

    def _show_more(self) -> None:
        self._limit += PAGE
        self.refresh()

    def _row(self, entry: Deleted, title: str, subtitle: str, color: str) -> Adw.ActionRow:
        row = Adw.ActionRow(title=title, subtitle=subtitle, use_markup=False, title_lines=2)
        if entry.kind == TASK:
            row.add_prefix(Gtk.CheckButton(sensitive=False, can_focus=False, valign=Gtk.Align.CENTER))
        else:
            dot = event_dot(color)
            dot.set_valign(Gtk.Align.CENTER)
            row.add_prefix(dot)
        button = Gtk.Button(label=_("Restore"), valign=Gtk.Align.CENTER)
        button.update_property([Gtk.AccessibleProperty.LABEL], [_("Restore “{title}”").format(title=title)])

        def restore(_button) -> None:
            button.set_sensitive(False)  # once is enough
            self._on_restore(entry, title)
            button.set_sensitive(True)

        button.connect("clicked", restore)
        row.add_suffix(button)
        self._buttons.append(button)
        return row


class RecentlyDeleted:
    """Shows the dialog, and does what its buttons ask."""

    def __init__(self, host: Window, backend: Backend, changes: Changes):
        self.host, self.backend, self.changes = host, backend, changes
        self.dialog: DeletedDialog | None = None  # while it's open
        changes.trash_changed = self._refresh

    def show(self) -> None:
        self.dialog = DeletedDialog(self.changes.trash.shown, self.restore, self._ask_delete_all)
        self.dialog.connect("closed", lambda _d: setattr(self, "dialog", None))
        self.dialog.present(self.host)

    def _refresh(self) -> None:
        if self.dialog:
            self.dialog.refresh()

    def restore(self, entry: Deleted, title: str) -> None:
        """Back where it was, or in the default calendar if that one was removed."""
        cal, target = self.backend.calendar(entry.calendar), entry.calendar
        if cal is None and not self.backend.starting:
            target = self.host.default_task_list() if entry.kind == TASK else self.host.default_calendar()
            cal = self.backend.calendar(target)
        if cal is None or cal.readonly:
            name = cal.name if cal else entry.calendar_name
            self.host.toast(_("“{calendar}” can’t be changed right now").format(calendar=name))
            return
        try:
            op, snapshots = self.backend.plan_undelete(entry, target)
        except FileExistsError:  # an import or another program brought it back
            self.changes.trash.drop({entry.id})
            self.changes.save_trash()
            self.host.toast(_("“{title}” is in “{calendar}” already").format(title=title, calendar=cal.name))
            return
        except ValueError:
            self.host.toast(_("Couldn’t restore “{title}”").format(title=title))
            return
        if target == entry.calendar:
            done = _("“{title}” restored").format(title=title)
        else:
            done = _("“{title}” restored to “{calendar}”").format(title=title, calendar=cal.name)
        self.changes.write(
            [op],
            _("Restore “{title}”").format(title=title),
            snapshots,
            lambda _r: self.host.toast(done, undo=True),
            failure=_("Couldn’t restore “{title}”").format(title=title),
            toggles=[entry.id],
        )

    def _ask_delete_all(self) -> None:
        entries = self.changes.trash.shown()
        n = len(entries)
        dialog = Adw.AlertDialog(
            heading=_("Delete All for Good?"),
            body=ngettext(
                "The {n} item in Recently Deleted can’t be restored afterwards.",
                "The {n} items in Recently Deleted can’t be restored afterwards.",
                n,
            ).format(n=n),
        )
        dialog.add_response("cancel", _("_Cancel"))
        dialog.add_response("delete", _("_Delete for Good"))
        dialog.set_response_appearance("delete", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_close_response("cancel")

        def answered(_dialog, response: str) -> None:
            if response == "delete":
                ids = {e.id for e in entries}
                self.changes.trash.drop(ids)
                # Undo would still bring them back.
                self.changes.history.forget({(e.calendar, e.uid) for e in entries if not e.one}, ids)
                self.host.dismiss_undo()
                self.changes.save_trash()
                self.host.update_actions()

        dialog.connect("response", answered)
        dialog.present(self.host)
