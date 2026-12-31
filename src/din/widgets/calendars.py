# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Managing calendars: the Preferences page, adding calendars, import/export."""

from __future__ import annotations

from collections.abc import Callable

from gi.repository import Adw, Gio, GLib, Gtk, Pango

from ..i18n import _, ngettext
from ..model import ical
from ..model.dates import fmt_day
from ..model.eds import Backend, Calendar, ImportPlan
from ..model.models import EVENT_COLORS
from .colorrow import ColorRow
from .dialogs import FormDialog, add_row, ask_dialog
from .draw import fmt_date_time
from .preferences import PreferencesDialog, subpage
from .style import color_css_class, event_dot


def when_gnome_settings_known(then: Callable[[bool], None]) -> None:
    """Asks the bus whether GNOME Settings is there: it isn't on KDE, Xfce and others."""

    def answered(bus: Gio.DBusConnection, result: Gio.AsyncResult) -> None:
        try:
            names = bus.call_finish(result).unpack()[0]
        except GLib.Error:
            names = []
        then("org.gnome.Settings" in names)

    try:
        bus = Gio.bus_get_sync(Gio.BusType.SESSION)
    except GLib.Error:
        then(False)
        return
    name, path = "org.freedesktop.DBus", "/org/freedesktop/DBus"
    bus.call(name, path, name, "ListActivatableNames", None, None, Gio.DBusCallFlags.NONE, -1, None, answered)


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


def calendar_choices(cals: list[Calendar]) -> Gtk.Widget:
    """For an event's menu: the calendars it can move to, two in a row."""
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, css_classes=["calendar-choices"])
    box.append(Gtk.Label(label=_("Move to Calendar"), xalign=0, css_classes=["caption-heading", "dimmed"]))
    grid = Gtk.Grid(column_homogeneous=True, column_spacing=4, row_spacing=4)
    for i, cal in enumerate(cals):
        content = Gtk.Box(spacing=8)
        content.append(event_dot(cal.color))
        content.append(Gtk.Label(label=cal.name, ellipsize=Pango.EllipsizeMode.END, max_width_chars=10))
        button = Gtk.Button(
            child=content,
            tooltip_text=_("Move to “{calendar}”").format(calendar=cal.name),
            action_name="win.move-to-calendar",
            action_target=GLib.Variant.new_string(cal.uid),
        )
        button.connect("clicked", lambda b: b.get_ancestor(Gtk.Popover).popdown())
        grid.attach(button, i % 2, i // 2, 1, 1)
    box.append(grid)
    return box


OWN = ("local", "webcal", "holidays")  # added in Din, so they're renamed and removed in Din


def can_rename(cal: Calendar) -> bool:
    return cal.backend_name in OWN


def can_remove(cal: Calendar) -> bool:
    return cal.removable and cal.backend_name in OWN


class CalendarsPage(Adw.PreferencesPage):
    """CalendarSources: every calendar, where it lives and how many events it
    holds, each opening a page to rename, recolor, export or remove it; then
    other sources (import, subscriptions, holidays)."""

    def __init__(self, backend: Backend, window: Gtk.Window, toast: Callable[[str], None]):
        super().__init__(title=_("Calendars"), icon_name="din-calendars-symbolic", name="calendars")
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
        self.new_row = add_row(
            _("_New Calendar…"), "list-add-symbolic", lambda: new_calendar_dialog(backend, self)
        )
        self.add(self.calendars)
        self.lists = Adw.PreferencesGroup(title=_("Task Lists"))
        self._list_rows: list[Gtk.Widget] = []
        self.new_list_row = add_row(
            _("New _Task List…"), "list-add-symbolic", lambda: new_calendar_dialog(backend, self, "tasks")
        )
        self.add(self.lists)

        sources = Adw.PreferencesGroup(title=_("Other Sources"))
        sources.set_description(_("Exporting all calendars makes a backup you can import later."))
        for title, icon, handler in [
            (
                _("_Import From File…"),
                "folder-download-symbolic",
                lambda *_args: import_flow(backend, self, window.default_calendar(), window.import_events),
            ),
            (
                _("_Export Events…"),
                "folder-upload-symbolic",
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
            sources.add(add_row(title, icon, handler))
        self.add(sources)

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
        for row in self._list_rows:
            self.lists.remove(row)
        lists = sorted(self.backend.task_lists.values(), key=lambda t: (t.account, t.name.casefold()))
        self._list_rows = [self._row(calendar_group(tl)[1], tl) for tl in lists]
        self._list_rows.append(self.new_list_row)
        for row in self._list_rows:
            self.lists.add(row)
        # The open subpage's calendar was removed (here, or elsewhere): go back.
        if self._subpage and self.backend.calendar(self._subpage[0].uid) is None:
            dialog = self.get_ancestor(PreferencesDialog)
            if dialog:
                dialog.pop_subpage()
            self._subpage = None

    def _row(self, group: str, cal: Calendar) -> Adw.ActionRow:
        if cal.error:
            status = cal.error
        elif not cal.loaded:
            status = _("Loading…")
        else:
            if cal.kind == "tasks":
                n = len(cal.with_steps())
                status = ngettext("{n} task", "{n} tasks", n).format(n=n)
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
        dialog = self.get_ancestor(PreferencesDialog)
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
        tasks = cal.kind == "tasks"
        shown = Adw.SwitchRow(
            title=_("_Show Tasks") if tasks else _("_Show Events"), use_underline=True, active=cal.visible
        )
        shown.connect("notify::active", lambda r, _p: self.backend.set_visible(cal, r.get_active()))
        details.add(shown)
        page.add(details)
        colors = Adw.PreferencesGroup(title=_("Color"))
        swatches = ColorRow(cal.color, lambda color: self.backend.set_color(cal, color))
        swatches.add_css_class("color-card")
        colors.add(swatches)
        page.add(colors)

        actions = Adw.PreferencesGroup()
        actions.add(
            add_row(
                _("_Export…"),
                "folder-upload-symbolic",
                lambda: export_calendars(self.backend, self, [cal], cal.name, self._toast),
            )
        )
        page.add(actions)
        if can_remove(cal):  # on its own, at the bottom
            remove = Adw.ButtonRow(
                title=_("_Remove Task List") if tasks else _("_Remove Calendar"), use_underline=True
            )
            remove.add_css_class("destructive-action")  # added, not set: the row has classes of its own
            remove.connect("activated", lambda _r: confirm_remove(self.backend, self, cal, self._toast))
            danger = Adw.PreferencesGroup()
            danger.add(remove)
            page.add(danger)

        own = subpage(cal.name, page)
        self._subpage = (cal, own)
        dialog.push_subpage(own)


def show_error(parent: Gtk.Widget, message: str, heading: str | None = None) -> None:
    dialog = Adw.AlertDialog(heading=heading or _("Something Went Wrong"), body=message)
    dialog.add_response("close", _("_Close"))
    dialog.present(parent)


def _named(row: Adw.EntryRow, dialog: FormDialog, *others: Adw.EntryRow) -> None:
    """The dialog's action waits until every field has something in it."""
    rows = (row, *others)

    def validate(*_args):
        dialog.set_ready(all(r.get_text().strip() for r in rows))

    for r in rows:
        r.connect("changed", validate)
    validate()


def new_calendar_dialog(backend: Backend, parent: Gtk.Widget, kind: str = "events") -> None:
    name = Adw.EntryRow(title=_("_Name"), use_underline=True)
    colors = ColorRow(next_color(backend))

    def create() -> str | None:
        try:
            backend.add_local_calendar(name.get_text().strip(), colors.color, kind)
        except GLib.Error as e:
            return e.message
        return None

    dialog = FormDialog(
        _("New Task List") if kind == "tasks" else _("New Calendar"),
        _("The list is stored on this computer.")
        if kind == "tasks"
        else _("The calendar is stored on this computer."),
        [name, colors],
        _("C_reate"),
        create,
    )
    _named(name, dialog)
    dialog.present(parent)


def _subscribe(backend: Backend, url: str, name: str) -> str | None:
    """What went wrong, if it did."""
    if not backend.can_subscribe:
        return _("Calendars from a link need GNOME’s calendar service, which isn’t on this computer")
    try:
        backend.subscribe(url, name, next_color(backend))
    except GLib.Error as e:
        return e.message
    return None


def subscribe_dialog(backend: Backend, parent: Gtk.Widget) -> None:
    link = Adw.EntryRow(title=_("_Link"), use_underline=True, input_purpose=Gtk.InputPurpose.URL)
    name = Adw.EntryRow(title=_("_Name"), use_underline=True)

    def subscribe() -> str | None:
        url = link.get_text().strip()
        if not url.startswith(("http://", "https://", "webcal://")):
            link.grab_focus()
            return _("Calendar links start with https:// or webcal://")
        return _subscribe(backend, url, name.get_text().strip())

    dialog = FormDialog(
        _("Subscribe to Calendar"),
        _(
            "Add a read-only calendar from a link, such as public holidays or a sports "
            "schedule. It’s refreshed once a day."
        ),
        [link, name],
        _("_Subscribe"),
        subscribe,
    )
    _named(link, dialog, name)
    dialog.present(parent)


def _names_row(title: str, names: list[str]) -> Adw.ComboRow:
    return Adw.ComboRow(
        title=title,
        use_underline=True,
        enable_search=True,
        search_match_mode=Gtk.StringFilterMatchMode.SUBSTRING,
        model=Gtk.StringList.new(names),
        expression=Gtk.PropertyExpression.new(Gtk.StringObject, None, "string"),
    )


def holidays_dialog(backend: Backend, parent: Gtk.Widget) -> None:
    from ..model import holidays

    places = holidays.countries() if holidays.available() else []
    country = _names_row(
        _("C_ountry or Religion"), [*(n for _code, n in places), *(_(n) for n, _id in holidays.FEEDS)]
    )
    region = _names_row(_("_Region"), [])
    regions: list[tuple[str, str]] = []

    def on_country(*_args) -> None:
        n = country.get_selected()
        regions[:] = holidays.regions(places[n][0]) if n < len(places) else []
        region.set_model(Gtk.StringList.new([_("Whole Country"), *(name for _code, name in regions)]))
        region.set_visible(bool(regions))

    country.connect("notify::selected", on_country)
    codes = [code for code, _name in places]
    country.set_selected(codes.index(holidays.default_country()) if codes else 0)
    on_country()

    def add() -> str | None:
        n = country.get_selected()
        if n < len(places):
            place = places[n][0]
            if regions and region.get_selected():
                place += f"-{regions[region.get_selected() - 1][0]}"
            backend.add_holidays(place, holidays.calendar_name(place), next_color(backend))
            return None
        name, calendar_id = holidays.FEEDS[n - len(places)]
        return _subscribe(backend, holidays.feed_url(calendar_id), _(name))

    FormDialog(
        _("Add Public Holidays"),
        _(
            "Holidays are added as a read-only calendar. A country’s are worked out on your "
            "computer; religious ones come from Google’s public feed. No account is needed."
        ),
        [country, region],
        _("_Add"),
        add,
    ).present(parent)


def _calendar_picker(choices: list[tuple[str, str]], selected: int = 0) -> Adw.ComboRow:
    row = Adw.ComboRow(
        title=_("Ca_lendar"), use_underline=True, model=Gtk.StringList.new([n for _uid, n in choices])
    )
    row.set_selected(selected)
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


MAX_IMPORT = 100_000_000  # bytes: hundreds of thousands of events


def import_file(
    backend: Backend,
    parent: Gtk.Widget,
    file: Gio.File,
    default_uid: str | None,
    on_import: Callable[[ImportPlan, str], None],
    on_cancel: Callable[[], None] = lambda: None,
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
            on_cancel()  # go on with the next file
            return
        _ask_import(backend, parent, file, text, default_uid, on_import, on_cancel)

    def sized(source, result):
        try:
            size = source.query_info_finish(result).get_size()
        except GLib.Error:
            size = 0  # loading says what's wrong
        if size > MAX_IMPORT:
            show_error(
                parent,
                _("“{file}” is too big to import.").format(file=file.get_basename()),
                _("Couldn’t Import Events"),
            )
            on_cancel()
            return
        source.load_contents_async(None, loaded)

    file.query_info_async("standard::size", Gio.FileQueryInfoFlags.NONE, GLib.PRIORITY_DEFAULT, None, sized)


def _ask_import(
    backend: Backend,
    parent: Gtk.Widget,
    file: Gio.File,
    text: str,
    default_uid: str | None,
    on_import: Callable[[ImportPlan, str], None],
    on_cancel: Callable[[], None] = lambda: None,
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
        on_cancel()
        return
    writable = backend.writable_calendars()
    if not writable:
        show_error(parent, _("There’s no calendar you can add events to. Create one first."))
        on_cancel()
        return
    uids = [c.uid for c in writable]
    picker = _calendar_picker(
        [(c.uid, c.name) for c in writable], uids.index(default_uid) if default_uid in uids else 0
    )
    try:
        events = ical.parse_calendar(text)[0] if count == 1 else []
        ev = ical.event_from_component(events[0], ical.builtin_zone) if len(events) == 1 else None
    except (ValueError, OverflowError, OSError, RecursionError):
        ev = None  # said when importing it
    if ev:  # one event, like an invitation: say what it is
        when = fmt_day(ev.start)
        if not ev.all_day:
            when = fmt_date_time(when, ev.start)
        heading = _("Add “{title}”?").format(title=ev.title or _("Untitled Event"))
        body = _("{when}. Choose a calendar for it.").format(when=when)
        add_label = _("_Add")
    else:
        heading = ngettext("Import {n} Event?", "Import {n} Events?", count).format(n=count)
        body = _("Choose a calendar for the events in “{file}”.").format(file=file.get_basename())
        add_label = _("_Import")

    def do_import():
        try:
            plan = backend.plan_import(uids[picker.get_selected()], text)
        except ValueError:
            show_error(
                parent,
                _("“{file}” isn’t a calendar file.").format(file=file.get_basename()),
                _("Couldn’t Import Events"),
            )
            on_cancel()
            return
        on_import(plan, file.get_basename())

    ask_dialog(heading, body, [picker], add_label, do_import, on_cancel).present(parent)


def edit_calendar_dialog(backend: Backend, parent: Gtk.Widget, cal: Calendar) -> None:
    """Edit Calendar…: its name and color."""
    name = Adw.EntryRow(title=_("_Name"), text=cal.name, use_underline=True, sensitive=can_rename(cal))
    colors = ColorRow(cal.color)

    def done() -> None:
        new_name = name.get_text().strip()
        if new_name and new_name != cal.name:
            backend.rename_calendar(cal, new_name)
        if colors.color != cal.color.lower():
            backend.set_color(cal, colors.color)

    dialog = FormDialog(_("Edit Calendar"), "", [name, colors], _("_Done"), done)
    _named(name, dialog)
    dialog.present(parent)


def confirm_remove(
    backend: Backend, parent: Gtk.Widget, cal: Calendar, on_done: Callable[[str], None]
) -> None:
    """Removing a calendar can't be undone, so it asks first, and offers to export
    the calendar instead."""
    local = cal.backend_name == "local"
    tasks = cal.kind == "tasks"
    dialog = Adw.AlertDialog(
        heading=_("Remove Task List?") if tasks else _("Remove Calendar?"),
        prefer_wide_layout=True,
        body=(
            _("“{name}” and all its tasks will be removed from Din. You can export them first.")
            if tasks
            else _("“{name}” and all its events will be removed from Din. You can export them first.")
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

    def export():
        index = picker.get_selected()
        chosen = cals if index == 0 else [cals[index - 1]]
        export_calendars(backend, parent, chosen, _("Din Backup") if index == 0 else chosen[0].name, on_done)

    ask_dialog(
        _("Export Events?"),
        _("Events are saved as an .ics file that other calendar apps can open."),
        [picker],
        _("_Export…"),
        export,
        default=False,
    ).present(parent)
