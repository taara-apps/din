# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Preferences: Data and Backups. Where the calendars are kept, a backup every day,
putting one back, and Recently Deleted."""

from __future__ import annotations

from datetime import date, datetime, timedelta

from gi.repository import Adw, Gio, GLib, Gtk

from ..i18n import N_, _, ngettext
from ..model.backups import Backup
from ..model.dates import date_format
from .calendars import add_row, show_error
from .draw import fmt_date_time
from .preferences import PreferencesDialog, subpage

KEEP_DAYS = (7, 30, 90, 365)


def daily(backend, config) -> None:
    """Today's backup, if it's turned on and there isn't one yet."""
    if not config["daily-backup"] or backend.starting:
        return
    days = config["keep-backups"]

    def make() -> None:
        now = datetime.now()
        if backend.backups.due(now):
            backend.backups.make(now)
            backend.backups.purge(days, now)

    def made(_result, error: GLib.Error | None) -> None:
        if error:
            print(f"Din: couldn’t back up: {error.message}")

    backend.run(make, made)


def _when(at: datetime) -> str:
    today = date.today()
    if at.date() == today:
        day = _("Today")
    elif at.date() == today - timedelta(days=1):
        day = _("Yesterday")
    else:
        far = at.year != today.year
        day = at.strftime(date_format(N_("%A, %B %-d, %Y") if far else N_("%A, %B %-d")))
    return fmt_date_time(day, at)


def _holds(backup: Backup) -> str:
    calendars = ngettext("{n} calendar", "{n} calendars", backup.calendars).format(n=backup.calendars)
    if not backup.task_lists:
        return calendars
    lists = ngettext("{n} task list", "{n} task lists", backup.task_lists).format(n=backup.task_lists)
    return _("{calendars}, {lists}").format(calendars=calendars, lists=lists)


class DataPage(Adw.PreferencesPage):
    def __init__(self, window, config):
        super().__init__(title=_("Data and Backups"), icon_name="din-data-symbolic", name="data")
        self._window, self._backend, self._config = window, window.backend, config

        place = Adw.PreferencesGroup(title=_("Where Your Calendars Live"))
        place.set_description(_("One .ics file for each calendar, which any calendar app can read"))
        place.add(add_row(_("_Open Folder"), "folder-symbolic", self._open_folder))
        self.add(place)

        backups = Adw.PreferencesGroup(title=_("Backups"))
        every_day = Adw.SwitchRow(
            title=_("Back Up Every _Day"), use_underline=True, active=config["daily-backup"]
        )
        every_day.connect("notify::active", self._on_daily)
        backups.add(every_day)
        keep = Adw.ComboRow(
            title=_("_Keep Backups For"),
            use_underline=True,
            model=Gtk.StringList.new([ngettext("{n} day", "{n} days", n).format(n=n) for n in KEEP_DAYS]),
        )
        days = config["keep-backups"]
        keep.set_selected(KEEP_DAYS.index(days) if days in KEEP_DAYS else 1)
        keep.connect("notify::selected", self._on_keep)
        backups.add(keep)
        self._now = add_row(_("Back Up _Now"), "din-back-up-symbolic", self._back_up)
        backups.add(self._now)
        backups.add(add_row(_("_Restore a Backup…"), "din-restore-symbolic", self._choose))
        self.add(backups)

        tidying = Adw.PreferencesGroup(title=_("Tidying Up"))
        deleted = Adw.ActionRow(
            title=_("Recently D_eleted"),
            subtitle=_("Events and tasks from the last 30 days"),
            use_underline=True,
            activatable=True,
        )
        deleted.add_suffix(Gtk.Image(icon_name="go-next-symbolic"))
        deleted.connect("activated", lambda _r: window.show_deleted())
        tidying.add(deleted)
        self.add(tidying)

        computer = Adw.PreferencesGroup(title=_("This Computer"))
        search = Adw.SwitchRow(
            title=_("Show Events in _System Search"),
            subtitle=_("In the search of GNOME’s overview"),
            use_underline=True,
            active=config["system-search"],
        )
        search.connect("notify::active", lambda r, _p: config.__setitem__("system-search", r.get_active()))
        computer.add(search)
        self.add(computer)

    def _open_folder(self, *_args) -> None:
        folder = Gio.File.new_for_path(str(self._backend.local.calendars))

        def opened(launcher, result) -> None:
            try:
                launcher.launch_finish(result)
            except GLib.Error as e:
                if not e.matches(Gtk.dialog_error_quark(), Gtk.DialogError.DISMISSED):
                    show_error(self, e.message, _("Couldn’t Open Folder"))

        Gtk.FileLauncher.new(folder).launch(self._window, None, opened)

    def _on_daily(self, row: Adw.SwitchRow, _pspec) -> None:
        self._config["daily-backup"] = row.get_active()
        daily(self._backend, self._config)

    def _on_keep(self, row: Adw.ComboRow, _pspec) -> None:
        # Older ones go with the next backup, not now: choosing by mistake loses nothing.
        self._config["keep-backups"] = KEEP_DAYS[row.get_selected()]

    def _back_up(self, *_args) -> None:
        self._now.set_sensitive(False)

        def made(path, error: GLib.Error | None) -> None:
            self._now.set_sensitive(True)
            if error:
                show_error(self, error.message, _("Couldn’t Back Up"))
            else:
                self._window.toast(_("Backed up") if path else _("There are no calendars to back up"))

        self._backend.run(self._backend.backups.make, made)

    def _choose(self, *_args) -> None:
        def listed(backups: list[Backup] | None, error: GLib.Error | None) -> None:
            dialog = self.get_ancestor(PreferencesDialog)
            if error:
                show_error(self, error.message, _("Couldn’t Read Backups"))
            elif dialog is not None:
                content = _Restore(self._window, backups) if backups else _no_backups()
                dialog.push_subpage(subpage(_("Restore a Backup"), content))

        self._backend.run(self._backend.backups.list, listed)


def _no_backups() -> Adw.StatusPage:
    return Adw.StatusPage(
        icon_name="din-restore-symbolic",
        title=_("No Backups Yet"),
        description=_("Din makes one every day while that’s turned on."),
    )


class _Restore(Adw.PreferencesPage):
    def __init__(self, window, backups: list[Backup]):
        super().__init__()
        self._window, self._backend = window, window.backend
        self._checks: list[tuple[Gtk.CheckButton, Backup]] = []
        group = Adw.PreferencesGroup()
        for backup in backups:
            check = Gtk.CheckButton(valign=Gtk.Align.CENTER, active=not self._checks)
            if self._checks:
                check.set_group(self._checks[0][0])
            row = Adw.ActionRow(title=_when(backup.at), subtitle=_holds(backup), activatable_widget=check)
            row.add_prefix(check)
            group.add(row)
            self._checks.append((check, backup))
        note = Gtk.Box(spacing=12, margin_start=8)
        note.append(
            Gtk.Image(
                icon_name="dialog-information-symbolic",
                css_classes=["dimmed"],
                valign=Gtk.Align.START,
                accessible_role=Gtk.AccessibleRole.PRESENTATION,
            )
        )
        text = _(
            "Your calendars as they are now are backed up first, so you can go back. "
            "Calendars made since then stay."
        )
        note.append(Gtk.Label(label=text, wrap=True, xalign=0, css_classes=["caption", "dimmed"]))
        self._button = Gtk.Button(
            label=_("_Restore"),
            use_underline=True,
            halign=Gtk.Align.END,
            css_classes=["pill", "suggested-action"],
        )
        self._button.connect("clicked", lambda _b: self._restore())
        below = Adw.PreferencesGroup()
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=20)
        box.append(note)
        box.append(self._button)
        below.add(box)
        self.add(group)
        self.add(below)

    def _restore(self) -> None:
        backup = next(b for check, b in self._checks if check.get_active())
        self._button.set_sensitive(False)

        def done(_names, error: GLib.Error | None) -> None:
            self._button.set_sensitive(True)
            if error:
                show_error(self, error.message, _("Couldn’t Restore Backup"))
                return
            dialog = self.get_ancestor(PreferencesDialog)
            if dialog is not None:
                dialog.close()
            self._window.toast(_("Calendars restored"))

        self._backend.restore_backup(backup.path, done)
