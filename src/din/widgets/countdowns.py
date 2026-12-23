# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Countdowns: how many days are left until the events you chose.

Which ones is Din's own setting, not part of the event: so holidays and birthdays can
be counted down to, and nobody you share a calendar with sees it."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from datetime import date, datetime

from gi.repository import Adw, Gtk

from ..config import Config
from ..i18n import N_, _, ngettext
from ..model.dates import date_format
from ..model.eds import Backend
from ..model.models import Occurrence
from .dialogs import add_row
from .style import event_dot

Key = tuple[str, str]  # the calendar's and the event's identifiers
LISTED = 60  # events to choose from, before searching


def key_of(occ: Occurrence) -> Key:
    return occ.event.calendar, occ.event.uid


class Countdowns:
    """The events counted down to. One that's deleted, over or in a hidden calendar just
    isn't shown: it's there again when the event is (undo, or a calendar shown again)."""

    def __init__(self, config: Config, backend: Backend):
        self._config, self._backend = config, backend

    def has(self, key: Key) -> bool:
        return key in self._config["countdowns"]

    def set(self, key: Key, on: bool) -> None:
        others = [k for k in self._config["countdowns"] if k != key]
        self._config["countdowns"] = [*others, key] if on else others

    def follow(self, old: Key, new: Iterable[Key]) -> None:
        """An event moved to another calendar, or part of a series became its own. The
        old one stays too, for undo and for what's left of the series."""
        if self.has(old):
            for key in new:
                self.set(key, True)

    def shown(self, now: datetime) -> list[Occurrence]:
        """The next time of each, soonest first."""
        found = [self._backend.next_time(*key, now) for key in self._config["countdowns"]]
        return sorted((occ for occ in found if occ), key=lambda occ: (occ.start, occ.event.title))


def days_left(occ: Occurrence, today: date) -> int:
    return max(0, (occ.start.date() - today).days)


def left_text(days: int) -> str:
    """ "6 days"."""
    if days == 0:
        return _("Today")
    return ngettext("{n} day", "{n} days", days).format(n=f"{days:n}")


def day_text(occ: Occurrence, today: date) -> str:
    far = days_left(occ, today) >= 330  # else it could be this year's or next year's
    return occ.start.strftime(date_format(N_("%A, %B %-d, %Y") if far else N_("%A, %B %-d")))


def sidebar_row(occ: Occurrence, today: date) -> Adw.ActionRow:
    row = Adw.ActionRow(
        title=occ.event.title,
        subtitle=occ.start.strftime(date_format(N_("%a, %b %-d"))),
        activatable=True,
        use_markup=False,
        title_lines=1,
    )
    row.add_prefix(event_dot(occ.color))
    row.add_suffix(Gtk.Label(label=left_text(days_left(occ, today)), css_classes=["caption", "dimmed"]))
    row.occurrence = occ
    return row


class CountdownsDialog(Adw.Dialog):
    def __init__(
        self,
        countdowns: Countdowns,
        backend: Backend,
        on_open: Callable[[Occurrence], None],
        on_change: Callable[[], None],
    ):
        super().__init__(title=_("Countdowns"), content_width=480)
        self._countdowns, self._backend = countdowns, backend
        self._on_open, self._on_change = on_open, on_change
        self._list = Gtk.ListBox(css_classes=["boxed-list"], selection_mode=Gtk.SelectionMode.NONE)
        self._list.connect("row-activated", self._activated)
        note = Gtk.Box(spacing=12, margin_start=4)
        note.append(
            Gtk.Image(
                icon_name="help-about-symbolic",
                css_classes=["dimmed"],
                accessible_role=Gtk.AccessibleRole.PRESENTATION,
            )
        )
        note.append(
            Gtk.Label(
                label=_("Turn on “Count Down” in any event to see it here and in the sidebar."),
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
        self.refresh()

    def refresh(self) -> None:
        self._list.remove_all()
        now = datetime.now()
        for occ in self._countdowns.shown(now):
            self._list.append(self._row(occ, now.date()))
        self._list.append(add_row(_("_Count Down to an Event…"), "list-add-symbolic", self._choose))

    def _row(self, occ: Occurrence, today: date) -> Adw.ActionRow:
        title, days = occ.event.title, days_left(occ, today)
        row = Adw.ActionRow(
            title=title,
            subtitle=day_text(occ, today),
            use_markup=False,
            title_lines=2,
            activatable=True,
            css_classes=["countdown"],
        )
        row.occurrence = occ
        remove = Gtk.Button(
            icon_name="window-close-symbolic",
            valign=Gtk.Align.CENTER,
            tooltip_text=_("Stop Counting Down"),
            css_classes=["flat", "circular", "remove"],
        )
        remove.connect("clicked", lambda _b: self._remove(occ))
        row.add_suffix(remove)
        left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, valign=Gtk.Align.CENTER)
        if days:
            left.append(Gtk.Label(label=f"{days:n}", xalign=1, css_classes=["number", "numeric"]))
            unit = ngettext("day", "days", days)
            left.append(Gtk.Label(label=unit, xalign=1, css_classes=["caption", "dimmed"]))
        else:
            left.append(Gtk.Label(label=_("Today"), css_classes=["strong"]))
        row.add_suffix(left)
        row.update_property(
            [Gtk.AccessibleProperty.LABEL], [f"{title}, {left_text(days)}, {row.get_subtitle()}"]
        )
        return row

    def _activated(self, _list, row) -> None:
        if hasattr(row, "occurrence"):
            self.close()
            self._on_open(row.occurrence)

    def _set(self, occ: Occurrence, on: bool) -> None:
        self._countdowns.set(key_of(occ), on)
        self.refresh()
        self._on_change()

    def _remove(self, occ: Occurrence) -> None:
        self._set(occ, False)
        toast = Adw.Toast(
            title=_("Stopped counting down to “{title}”").format(title=occ.event.title),
            button_label=_("_Undo"),
            use_markup=False,
        )
        toast.connect("button-clicked", lambda _t: self._set(occ, True))
        self._toasts.add_toast(toast)

    def _choose(self) -> None:
        ChooseEventDialog(
            self._backend,
            lambda occ: not self._countdowns.has(key_of(occ)),
            lambda occ: self._set(occ, True),
        ).present(self)


class ChooseEventDialog(Adw.Dialog):
    """The next events, and a search for any other."""

    def __init__(
        self, backend: Backend, wanted: Callable[[Occurrence], bool], on_chosen: Callable[[Occurrence], None]
    ):
        super().__init__(title=_("Count Down to an Event"), content_width=440, content_height=560)
        self._backend, self._wanted, self._on_chosen = backend, wanted, on_chosen
        self._entry = Gtk.SearchEntry(placeholder_text=_("Search events"), hexpand=True)
        self._entry.connect("search-changed", lambda _e: self._fill())
        self._entry.connect("stop-search", lambda _e: self.close())
        self._entry.connect("activate", lambda _e: self._pick(self._list.get_row_at_index(0)))
        self._list = Gtk.ListBox(css_classes=["boxed-list"], selection_mode=Gtk.SelectionMode.NONE)
        self._list.connect("row-activated", lambda _l, row: self._pick(row))
        self._none = Gtk.Label(label=_("No upcoming events found"), css_classes=["dimmed"], margin_top=24)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=20, css_classes=["form"])
        box.append(self._list)
        box.append(self._none)
        view = Adw.ToolbarView(
            content=Gtk.ScrolledWindow(child=box, hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True)
        )
        view.add_top_bar(Adw.HeaderBar())
        bar = Gtk.Box(css_classes=["search-row"])
        bar.append(self._entry)
        view.add_top_bar(bar)
        self.set_child(view)
        self.set_focus(self._entry)
        self._fill()

    def _found(self, now: datetime) -> list[Occurrence]:
        text = self._entry.get_text().strip()
        if text:
            found = self._backend.search(text, now)
        else:
            seen: set[Key] = set()
            found = []
            for occ in self._backend.occurrences(now, now.replace(year=min(now.year + 1, 9999), day=1)):
                if key_of(occ) not in seen:  # a repeating event once, as its next time
                    seen.add(key_of(occ))
                    found.append(occ)
            found.sort(key=lambda occ: occ.start)
        return [occ for occ in found if occ.end > now and self._wanted(occ)][:LISTED]

    def _fill(self) -> None:
        self._list.remove_all()
        now = datetime.now()
        found = self._found(now)
        for occ in found:
            row = Adw.ActionRow(
                title=occ.event.title,
                subtitle=day_text(occ, now.date()),
                use_markup=False,
                title_lines=1,
                activatable=True,
            )
            row.add_prefix(event_dot(occ.color))
            row.occurrence = occ
            self._list.append(row)
        self._list.set_visible(bool(found))
        self._none.set_visible(not found)

    def _pick(self, row: Gtk.ListBoxRow | None) -> None:
        if row is not None:
            self.close()
            self._on_chosen(row.occurrence)
