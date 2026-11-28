# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Managing calendars: the Preferences page, adding calendars, import/export."""

from __future__ import annotations

from collections.abc import Callable

from gi.repository import Adw, Gdk, Gio, GLib, Gtk

from ..i18n import N_, _, ngettext
from ..model import ical
from ..model.dates import date_format
from ..model.eds import Backend, Calendar, ImportPlan
from ..model.models import EVENT_COLORS
from .draw import fmt_date_time
from .style import color_css_class


def _rgba(hex_color: str) -> Gdk.RGBA:
    rgba = Gdk.RGBA()
    rgba.parse(hex_color)
    return rgba


def _hex(rgba: Gdk.RGBA) -> str:
    return "#{:02x}{:02x}{:02x}".format(*(round(c * 255) for c in (rgba.red, rgba.green, rgba.blue)))


def open_online_accounts() -> None:
    """GNOME Settings → Online Accounts (Google, Microsoft 365, Nextcloud, CalDAV…).

    Asks GNOME Settings over D-Bus, which also works from a Flatpak; the command
    line is the fallback for older GNOME versions.
    """

    def done(bus, result):
        try:
            bus.call_finish(result)
        except GLib.Error:
            try:
                Gio.AppInfo.create_from_commandline(
                    "gnome-control-center online-accounts", None, Gio.AppInfoCreateFlags.NONE
                ).launch([], None)
            except GLib.Error:
                pass

    panel = GLib.Variant("(sav)", ("online-accounts", []))
    Gio.bus_get_sync(Gio.BusType.SESSION).call(
        "org.gnome.Settings",
        "/org/gnome/Settings",
        "org.freedesktop.Application",
        "ActivateAction",
        GLib.Variant("(sava{sv})", ("launch-panel", [panel], {})),
        None,
        Gio.DBusCallFlags.NONE,
        -1,
        None,
        done,
    )


def next_color(backend: Backend) -> str:
    used = {c.color for c in backend.calendars.values()}
    return next((c for _name, c in EVENT_COLORS if c not in used), EVENT_COLORS[0][1])


def calendar_group(cal: Calendar) -> tuple[int, str]:
    """Where a calendar lives, for grouping: this computer, an online account,
    or other calendars (subscriptions, holidays, birthdays)."""
    if cal.backend_name == "local":
        return 0, _("On This Computer")
    if cal.is_account and cal.account:
        return 1, cal.account
    return 2, _("Other Calendars")


def grouped_calendars(backend: Backend) -> list[tuple[str, Calendar]]:
    """Every calendar with its group's name, in the order they're shown."""
    cals = [(calendar_group(c), c) for c in backend.calendars.values()]
    cals.sort(key=lambda gc: (gc[0][0], gc[0][1].casefold(), gc[1].name.casefold()))
    return [(group, cal) for (_rank, group), cal in cals]


def can_rename(cal: Calendar) -> bool:
    return cal.backend_name in ("local", "webcal")


def can_remove(cal: Calendar) -> bool:
    return cal.removable and cal.backend_name in ("local", "webcal")


class CalendarsPage(Adw.PreferencesPage):
    """CalendarSources: every calendar, where it lives and how many events it
    holds, each opening a page to rename, recolor, export or remove it; then
    other sources (import, subscriptions, holidays) and online accounts."""

    def __init__(self, backend: Backend, window: Gtk.Window, toast: Callable[[str], None]):
        super().__init__(title=_("Calendars"), icon_name="x-office-calendar-symbolic", name="calendars")
        self.backend = backend
        self.window = window
        self._toast = toast
        self._rows: list[Gtk.Widget] = []
        self._subpage: tuple[Calendar, Adw.NavigationPage] | None = None
        # Follow calendar changes only while shown: a page that is never shown (or
        # whose dialog is closed) must not stay connected, rebuilding itself forever.
        self._handler: int | None = None
        self.connect("map", lambda *_args: self._follow_changes(True))
        self.connect("unmap", lambda *_args: self._follow_changes(False))

        self.calendars = Adw.PreferencesGroup(title=_("Calendars"))
        self.new_row = Adw.ButtonRow(
            title=_("_New Calendar…"), use_underline=True, start_icon_name="list-add-symbolic"
        )
        self.new_row.connect("activated", lambda *_args: new_calendar_dialog(backend, self))
        self.add(self.calendars)

        sources = Adw.PreferencesGroup(title=_("Other Sources"))
        sources.set_description(_("Exporting all calendars makes a backup you can import later."))
        for title, icon, handler in [
            (
                _("_Import From File…"),
                "document-open-symbolic",
                lambda *_args: import_flow(backend, self, window.default_calendar(), window.import_events),
            ),
            (
                _("_Export Events…"),
                "document-save-symbolic",
                lambda *_args: export_flow(backend, self, toast),
            ),
            (
                _("_Subscribe to Calendar…"),
                "application-rss+xml-symbolic",
                lambda *_args: subscribe_dialog(backend, self),
            ),
            (
                _("Add Public _Holidays…"),
                "emoji-flags-symbolic",
                lambda *_args: holidays_dialog(backend, self),
            ),
        ]:
            row = Adw.ButtonRow(title=title, use_underline=True, start_icon_name=icon)
            row.connect("activated", handler)
            sources.add(row)
        self.add(sources)

        accounts = Adw.PreferencesGroup(title=_("Online Accounts"))
        accounts.set_description(
            _(
                "Google, Microsoft 365, Exchange, Nextcloud and iCloud or other CalDAV servers are "
                "added in GNOME Settings and appear here automatically. Din never asks for passwords."
            )
        )
        row = Adw.ButtonRow(
            title=_("_Online Accounts"), use_underline=True, start_icon_name="avatar-default-symbolic"
        )
        row.connect("activated", lambda *_args: open_online_accounts())
        accounts.add(row)
        self.add(accounts)
        self._rebuild()

    def _follow_changes(self, follow: bool) -> None:
        if follow and self._handler is None:
            self._handler = self.backend.connect("calendars-changed", lambda *_args: self._rebuild())
            self._rebuild()  # catch up on changes made while hidden
        elif not follow and self._handler is not None:
            self.backend.disconnect(self._handler)
            self._handler = None

    def _rebuild(self) -> None:
        for row in self._rows:
            self.calendars.remove(row)
        self._rows = [self._row(group, cal) for group, cal in grouped_calendars(self.backend)]
        self._rows.append(self.new_row)
        for row in self._rows:
            self.calendars.add(row)
        # The open subpage's calendar was removed (here, or elsewhere): go back.
        if self._subpage and self.backend.calendar(self._subpage[0].uid) is None:
            dialog = self.get_ancestor(Adw.PreferencesDialog)
            if dialog:
                dialog.pop_subpage()
            self._subpage = None

    def _row(self, group: str, cal: Calendar) -> Adw.ActionRow:
        if cal.error:
            status = cal.error
        elif not cal.loaded:
            status = _("Loading…")
        else:
            status = ngettext("{n} event", "{n} events", cal.events).format(n=cal.events)
            if cal.readonly:
                status = _("{events}, read-only").format(events=status)
        row = Adw.ActionRow(
            title=cal.name,
            subtitle=_("{place} · {status}").format(place=group, status=status),
            use_markup=False,
            activatable=True,
        )
        row.add_prefix(
            Gtk.Box(
                valign=Gtk.Align.CENTER,
                css_classes=["calendar-color-dot", color_css_class(cal.color)],
                accessible_role=Gtk.AccessibleRole.PRESENTATION,
            )
        )
        row.add_suffix(Gtk.Image(icon_name="go-next-symbolic"))
        row.connect("activated", lambda _r: self._open(cal))
        return row

    def _open(self, cal: Calendar) -> None:
        """A calendar's own page: name, color, shown or not, export, remove."""
        dialog = self.get_ancestor(Adw.PreferencesDialog)
        page = Adw.PreferencesPage()
        details = Adw.PreferencesGroup()
        name = Adw.EntryRow(
            title=_("_Name"),
            text=cal.name,
            use_underline=True,
            show_apply_button=True,
            sensitive=can_rename(cal),
        )
        name.connect(
            "apply",
            lambda r: r.get_text().strip() and self.backend.rename_calendar(cal, r.get_text().strip()),
        )
        details.add(name)
        color_button = Gtk.ColorDialogButton(
            dialog=Gtk.ColorDialog(with_alpha=False, title=_("Calendar Color")),
            rgba=_rgba(cal.color),
            valign=Gtk.Align.CENTER,
        )
        color_button.connect("notify::rgba", lambda b, _p: self.backend.set_color(cal, _hex(b.get_rgba())))
        color = Adw.ActionRow(title=_("_Color"), use_underline=True, activatable_widget=color_button)
        color.add_suffix(color_button)
        details.add(color)
        shown = Adw.SwitchRow(title=_("_Show Events"), use_underline=True, active=cal.visible)
        shown.connect("notify::active", lambda r, _p: self.backend.set_visible(cal, r.get_active()))
        details.add(shown)
        page.add(details)

        actions = Adw.PreferencesGroup()
        export = Adw.ButtonRow(
            title=_("_Export…"), use_underline=True, start_icon_name="document-save-symbolic"
        )
        export.connect(
            "activated", lambda _r: export_calendars(self.backend, self, [cal], cal.name, self._toast)
        )
        actions.add(export)
        page.add(actions)
        if can_remove(cal):  # on its own, at the bottom
            remove = Adw.ButtonRow(title=_("_Remove Calendar"), use_underline=True)
            remove.add_css_class("destructive-action")  # added, not set: the row has classes of its own
            remove.connect("activated", lambda _r: confirm_remove(self.backend, self, cal, self._toast))
            danger = Adw.PreferencesGroup()
            danger.add(remove)
            page.add(danger)

        view = Adw.ToolbarView(content=page)
        view.add_top_bar(Adw.HeaderBar())
        subpage = Adw.NavigationPage(title=cal.name, child=view)
        self._subpage = (cal, subpage)
        dialog.push_subpage(subpage)


def _entry_dialog(
    parent: Gtk.Widget,
    heading: str,
    body: str,
    fields: list[tuple[str, str]],
    action: str,
    on_done: Callable[[list[str]], str | None],
) -> None:
    """An alert dialog with entry rows; on_done returns an error message or None."""
    dialog = Adw.AlertDialog(heading=heading, body=body)
    box = Gtk.ListBox(css_classes=["boxed-list"], selection_mode=Gtk.SelectionMode.NONE)
    rows = []
    for title, text in fields:
        row = Adw.EntryRow(title=title, text=text, use_underline=True)
        box.append(row)
        rows.append(row)
    dialog.set_extra_child(box)
    dialog.add_response("cancel", _("_Cancel"))
    dialog.add_response("ok", action)
    dialog.set_response_appearance("ok", Adw.ResponseAppearance.SUGGESTED)
    dialog.set_default_response("ok")
    dialog.set_close_response("cancel")

    def validate(*_args):
        dialog.set_response_enabled("ok", all(r.get_text().strip() for r in rows))

    for row in rows:
        row.connect("changed", validate)
    validate()

    def on_response(_d, response):
        if response == "ok":
            error = on_done([r.get_text().strip() for r in rows])
            if error:
                show_error(parent, error)

    dialog.connect("response", on_response)
    dialog.present(parent)
    rows[0].grab_focus()


def show_error(parent: Gtk.Widget, message: str, heading: str | None = None) -> None:
    dialog = Adw.AlertDialog(heading=heading or _("Something Went Wrong"), body=message)
    dialog.add_response("close", _("_Close"))
    dialog.present(parent)


def new_calendar_dialog(backend: Backend, parent: Gtk.Widget) -> None:
    def create(values):
        try:
            backend.add_local_calendar(values[0], next_color(backend))
        except GLib.Error as e:
            return e.message
        return None

    _entry_dialog(
        parent,
        _("New Calendar"),
        _("The calendar is stored on this computer."),
        [(_("_Name"), "")],
        _("_Create"),
        create,
    )


def subscribe_dialog(backend: Backend, parent: Gtk.Widget) -> None:
    def subscribe(values):
        url, name = values
        if not url.startswith(("http://", "https://", "webcal://")):
            return _("Calendar links start with https:// or webcal://")
        try:
            backend.subscribe(url, name, next_color(backend))
        except GLib.Error as e:
            return e.message
        return None

    _entry_dialog(
        parent,
        _("Subscribe to Calendar"),
        _(
            "Add a read-only calendar from a link, such as public holidays or a sports "
            "schedule. It’s refreshed once a day."
        ),
        [(_("_Link"), ""), (_("_Name"), "")],
        _("_Subscribe"),
        subscribe,
    )


def holidays_dialog(backend: Backend, parent: Gtk.Widget) -> None:
    from ..model.holidays import HOLIDAYS, calendar_name, default_index, feed_url

    row = Adw.ComboRow(
        title=_("_Country or Region"),
        use_underline=True,
        enable_search=True,
        model=Gtk.StringList.new([_(name) for name, _id, _codes in HOLIDAYS]),
        expression=Gtk.PropertyExpression.new(Gtk.StringObject, None, "string"),
    )
    row.set_selected(default_index())
    box = Gtk.ListBox(css_classes=["boxed-list"], selection_mode=Gtk.SelectionMode.NONE)
    box.append(row)
    dialog = Adw.AlertDialog(
        heading=_("Add Public Holidays"),
        body=_(
            "Holidays are added as a read-only calendar, using Google’s public holiday "
            "feed. No account is needed."
        ),
    )
    dialog.set_extra_child(box)
    dialog.add_response("cancel", _("_Cancel"))
    dialog.add_response("add", _("_Add"))
    dialog.set_response_appearance("add", Adw.ResponseAppearance.SUGGESTED)
    dialog.set_default_response("add")
    dialog.set_close_response("cancel")

    def on_response(_d, response):
        if response != "add":
            return
        name, calendar_id, _codes = HOLIDAYS[row.get_selected()]
        try:
            backend.subscribe(feed_url(calendar_id), calendar_name(name), next_color(backend))
        except GLib.Error as e:
            show_error(parent, e.message, _("Couldn’t Add Holidays"))

    dialog.connect("response", on_response)
    dialog.present(parent)


def _calendar_picker(choices: list[tuple[str, str]], selected: int = 0) -> Adw.ComboRow:
    row = Adw.ComboRow(
        title=_("_Calendar"), use_underline=True, model=Gtk.StringList.new([n for _uid, n in choices])
    )
    row.set_selected(selected)
    box = Gtk.ListBox(css_classes=["boxed-list"], selection_mode=Gtk.SelectionMode.NONE)
    box.append(row)
    row.box = box
    return row


def import_flow(
    backend: Backend,
    parent: Gtk.Window,
    default_uid: str | None,
    on_import: Callable[[ImportPlan, str], None],
) -> None:
    """Pick an .ics file, pick a calendar, import."""
    filters = Gio.ListStore.new(Gtk.FileFilter)
    ics = Gtk.FileFilter(name=_("Calendar Files"))
    ics.add_pattern("*.ics")
    ics.add_mime_type("text/calendar")
    filters.append(ics)
    file_dialog = Gtk.FileDialog(title=_("Import Events"), filters=filters)

    def on_file(dialog, result):
        try:
            file = dialog.open_finish(result)
        except GLib.Error:
            return  # cancelled
        import_file(backend, parent, file, default_uid, on_import)

    file_dialog.open(parent, None, on_file)


CALENDAR_SUFFIXES = (".ics", ".ical", ".ifb", ".vcs")


def looks_like_calendar(file: Gio.File) -> bool:
    """By its name only, so it's instant (for files still being dragged)."""
    return (file.get_basename() or "").lower().endswith(CALENDAR_SUFFIXES)


def is_calendar_file(file: Gio.File) -> bool:
    if looks_like_calendar(file):
        return True
    try:
        info = file.query_info("standard::content-type", Gio.FileQueryInfoFlags.NONE, None)
    except GLib.Error:
        return False
    return Gio.content_type_is_a(info.get_content_type() or "", "text/calendar")


def import_file(
    backend: Backend,
    parent: Gtk.Widget,
    file: Gio.File,
    default_uid: str | None,
    on_import: Callable[[ImportPlan, str], None],
    on_cancel: Callable[[], None] | None = None,
) -> None:
    """Add the events in an .ics file (an invitation from an email, a file
    opened from Files or dropped on the window) to a calendar of your choice.
    The file is read in the background, so a big one (or one on a slow network
    share) doesn't freeze the window."""

    def loaded(source, result):
        try:
            text = source.load_contents_finish(result)[1].decode("utf-8", "replace")
        except GLib.Error as e:
            show_error(parent, e.message, _("Couldn’t Open File"))
            if on_cancel:
                on_cancel()  # go on with the next file
            return
        _ask_import(backend, parent, file, text, default_uid, on_import, on_cancel)

    file.load_contents_async(None, loaded)


def _ask_import(
    backend: Backend,
    parent: Gtk.Widget,
    file: Gio.File,
    text: str,
    default_uid: str | None,
    on_import: Callable[[ImportPlan, str], None],
    on_cancel: Callable[[], None] | None = None,
) -> None:
    # Counting is enough to choose the dialog; only a single event is parsed (to
    # say what it is). The import parses the file once more, as it always did.
    count = text.count("BEGIN:VEVENT")
    if not count:
        show_error(
            parent,
            _("“{file}” has no events in it.").format(file=file.get_basename()),
            _("Couldn’t Import Events"),
        )
        if on_cancel:
            on_cancel()
        return
    writable = backend.writable_calendars()
    if not writable:
        show_error(parent, _("There’s no calendar you can add events to. Create one first."))
        if on_cancel:
            on_cancel()
        return
    uids = [c.uid for c in writable]
    picker = _calendar_picker(
        [(c.uid, c.name) for c in writable], uids.index(default_uid) if default_uid in uids else 0
    )
    events = ical.parse_calendar(text)[0] if count == 1 else []
    if len(events) == 1:  # one event, like an invitation: say what it is
        ev = ical.event_from_component(events[0], ical.builtin_zone)
        when = ev.start.strftime(date_format(N_("%A, %B %-d")))
        if not ev.all_day:
            when = fmt_date_time(when, ev.start)
        alert = Adw.AlertDialog(
            heading=_("Add “{title}”?").format(title=ev.title or _("Untitled Event")),
            body=_("{when}. Choose a calendar for it.").format(when=when),
        )
        add_label = _("_Add")
    else:
        alert = Adw.AlertDialog(
            heading=ngettext("Import {n} Event?", "Import {n} Events?", count).format(n=count),
            body=_("Choose a calendar for the events in “{file}”.").format(file=file.get_basename()),
        )
        add_label = _("_Import")
    alert.set_extra_child(picker.box)
    alert.add_response("cancel", _("_Cancel"))
    alert.add_response("import", add_label)
    alert.set_response_appearance("import", Adw.ResponseAppearance.SUGGESTED)
    alert.set_default_response("import")
    alert.set_close_response("cancel")

    def on_response(_d, response):
        if response != "import":
            if on_cancel:
                on_cancel()
            return
        try:
            plan = backend.plan_import(uids[picker.get_selected()], text)
        except ValueError:
            show_error(
                parent,
                _("“{file}” isn’t a calendar file.").format(file=file.get_basename()),
                _("Couldn’t Import Events"),
            )
            if on_cancel:
                on_cancel()
            return
        on_import(plan, file.get_basename())

    alert.connect("response", on_response)
    alert.present(parent)


def edit_calendar_dialog(backend: Backend, parent: Gtk.Widget, cal: Calendar) -> None:
    """Edit Calendar…: its name and color."""
    dialog = Adw.AlertDialog(heading=_("Edit Calendar"))
    box = Gtk.ListBox(css_classes=["boxed-list"], selection_mode=Gtk.SelectionMode.NONE)
    name = Adw.EntryRow(title=_("_Name"), text=cal.name, use_underline=True, sensitive=can_rename(cal))
    box.append(name)
    color_button = Gtk.ColorDialogButton(
        dialog=Gtk.ColorDialog(with_alpha=False, title=_("Calendar Color")),
        rgba=_rgba(cal.color),
        valign=Gtk.Align.CENTER,
    )
    color = Adw.ActionRow(title=_("_Color"), use_underline=True, activatable_widget=color_button)
    color.add_suffix(color_button)
    box.append(color)
    dialog.set_extra_child(box)
    dialog.add_response("cancel", _("_Cancel"))
    dialog.add_response("done", _("_Done"))
    dialog.set_response_appearance("done", Adw.ResponseAppearance.SUGGESTED)
    dialog.set_default_response("done")
    dialog.set_close_response("cancel")
    name.connect("changed", lambda r: dialog.set_response_enabled("done", bool(r.get_text().strip())))

    def on_response(_d, response):
        if response != "done":
            return
        new_name, new_color = name.get_text().strip(), _hex(color_button.get_rgba())
        if new_name and new_name != cal.name:
            backend.rename_calendar(cal, new_name)
        if new_color != cal.color:
            backend.set_color(cal, new_color)

    dialog.connect("response", on_response)
    dialog.present(parent)


def confirm_remove(
    backend: Backend, parent: Gtk.Widget, cal: Calendar, on_done: Callable[[str], None]
) -> None:
    """Removing a calendar can't be undone, so it asks first, and offers to export
    the calendar instead."""
    local = cal.backend_name == "local"
    dialog = Adw.AlertDialog(
        heading=_("Remove Calendar?"),
        body=(
            _("“{name}” and all its events will be removed from Din. You can export them first.")
            if local
            else _("You will no longer be subscribed to “{name}”.")
        ).format(name=cal.name),
    )
    dialog.add_response("cancel", _("_Cancel"))
    if local:
        dialog.add_response("export", _("_Export…"))
    dialog.add_response("remove", _("_Remove"))
    dialog.set_response_appearance("remove", Adw.ResponseAppearance.DESTRUCTIVE)
    dialog.set_close_response("cancel")

    def on_response(_d, response):
        if response == "remove":
            backend.remove_calendar(cal)
        elif response == "export":
            export_calendars(backend, parent, [cal], cal.name, on_done)

    dialog.connect("response", on_response)
    dialog.present(parent)


def export_calendars(
    backend: Backend, parent: Gtk.Widget, cals: list[Calendar], name: str, on_done: Callable[[str], None]
) -> None:
    """Choose a file, then save the calendars' events in it, without blocking the window."""
    file_dialog = Gtk.FileDialog(
        title=_("Export Events"), initial_name=f"{GLib.filename_display_name(name)}.ics"
    )

    def on_file(dialog, result):
        try:
            file = dialog.save_finish(result)
        except GLib.Error:
            return  # cancelled

        def saved(source, result):
            try:
                source.replace_contents_finish(result)
            except GLib.Error as e:
                show_error(parent, e.message, _("Couldn’t Save File"))
                return
            on_done(_("Exported to “{file}”").format(file=file.get_basename()))

        data = GLib.Bytes.new(backend.export_text(cals).encode())
        file.replace_contents_bytes_async(data, None, False, Gio.FileCreateFlags.NONE, None, saved)

    file_dialog.save(parent, None, on_file)


def export_flow(backend: Backend, parent: Gtk.Window, on_done: Callable[[str], None]) -> None:
    """Pick calendars, pick a file, export. "All Calendars" doubles as a backup."""
    cals = backend.sorted_calendars()
    picker = _calendar_picker([("", _("All calendars (backup)"))] + [(c.uid, c.name) for c in cals])
    alert = Adw.AlertDialog(
        heading=_("Export Events?"),
        body=_("Events are saved as an .ics file that other calendar apps can open."),
    )
    alert.set_extra_child(picker.box)
    alert.add_response("cancel", _("_Cancel"))
    alert.add_response("export", _("_Export…"))
    alert.set_response_appearance("export", Adw.ResponseAppearance.SUGGESTED)
    alert.set_close_response("cancel")

    def on_response(_d, response):
        if response != "export":
            return
        index = picker.get_selected()
        chosen = cals if index == 0 else [cals[index - 1]]
        export_calendars(backend, parent, chosen, _("Din Backup") if index == 0 else chosen[0].name, on_done)

    alert.connect("response", on_response)
    alert.present(parent)
