# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""The Adw.Application: app-wide actions, dialogs, starting and quitting."""

from __future__ import annotations

import gc
import sys
import time
from collections.abc import Callable
from datetime import date

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, GLib, GObject, Gtk

from . import DONATE_URL, HELP_URL, VERSION, desktop, places, stuck, updating, waiting
from .config import Config
from .i18n import FOLDER, _, ngettext
from .model import ical, otherdates
from .model.eds import Backend
from .model.models import Task
from .model.tasks import finish
from .reminders import SUMMARY_HOUR, ReminderService
from .resources import RESOURCE_BASE, load_font
from .search_provider import SearchProvider
from .widgets import style, workhours
from .widgets.accounts import AccountsPage
from .widgets.calendars import CalendarsPage
from .widgets.datapage import DataPage, daily
from .widgets.dock import DockPage
from .widgets.draw import fmt_hour, set_time_format
from .widgets.editor import REMINDER_CHOICES, open_uri
from .widgets.iconrow import IconRow
from .widgets.place_search import PlaceSearch
from .widgets.preferences import PreferencesDialog, subpage
from .widgets.shortcuts import ShortcutsDialog
from .widgets.updates import DailyCheck, UpdatesDialog
from .window import VIEWS, Window


def _add_donate_row(about: Adw.AboutDialog, parent: Gtk.Window) -> bool:
    """Donate to Taara, on the About dialog's main page under Report an Issue.

    libadwaita has no API for rows on that page (add_link() only reaches the
    Details page), so this finds the list that holds Report an Issue and adds a
    row like it. Returns False if that list isn't there, so the caller can fall
    back to add_link()."""
    report = GLib.dgettext("libadwaita", "_Report an Issue")

    def lists(widget: Gtk.Widget):
        child = widget.get_first_child()
        while child is not None:
            if isinstance(child, Gtk.ListBox):
                yield child
            yield from lists(child)
            child = child.get_next_sibling()

    # The dialog's content: not part of the dialog's widget tree until it's shown.
    for listbox in lists(about.get_child() or about):
        rows = []
        row = listbox.get_first_child()
        while row is not None:
            rows.append(row)
            row = row.get_next_sibling()
        if any(isinstance(r, Adw.PreferencesRow) and r.get_title() == report for r in rows):
            donate = Adw.ActionRow(title=_("_Donate to Taara"), use_underline=True, activatable=True)
            donate.add_suffix(
                Gtk.Image(
                    icon_name="adw-external-link-symbolic", accessible_role=Gtk.AccessibleRole.PRESENTATION
                )
            )
            donate.set_tooltip_text(DONATE_URL)
            donate.connect("activated", lambda _r: Gtk.UriLauncher.new(DONATE_URL).launch(parent, None, None))
            listbox.append(donate)
            return True
    return False


GC_AFTER_S = 5  # once the window is there and the calendars are read
SEND_S = 4  # how long quitting waits for the calendar servers
ICON_WAIT_MS = 700  # for another look to be chosen


class Application(Adw.Application):
    def __init__(self):
        super().__init__(
            application_id=desktop.APP_ID,
            flags=Gio.ApplicationFlags.HANDLES_OPEN,
            # The same resources for the released app and development builds (whose
            # app ID ends in .Devel): style.css and icons are found here.
            resource_base_path=RESOURCE_BASE,
        )
        self.add_main_option(
            waiting.BACKGROUND_OPTION,
            0,
            GLib.OptionFlags.NONE,
            GLib.OptionArg.NONE,
            _("Look at the calendars for reminders, without opening a window"),
            None,
        )
        self.add_main_option(
            desktop.QUICK_ADD_OPTION,
            0,
            GLib.OptionFlags.NONE,
            GLib.OptionArg.NONE,
            _("Add an event or a task in a small window"),
            None,
        )
        self.window: Window | None = None
        self._start_hidden = False
        self._start_quick_add = False
        self.wait_after = False  # become the reminder helper once this has quit
        self.restart_after = False  # become Din again, after an update
        self.search_provider = SearchProvider(self)

    # -- lifecycle ---------------------------------------------------------------

    def do_handle_local_options(self, options: GLib.VariantDict) -> int:
        if Gdk.Display.get_default() is None:  # half started, it would keep its name from the next one
            print("Din: there’s no screen to open on", file=sys.stderr)
            return 1
        self._start_hidden = options.contains(waiting.BACKGROUND_OPTION)
        if self._start_hidden:
            self.register(None)
            if self.get_is_remote():  # it's open already, and looks by itself
                return 0
        if options.contains(desktop.QUICK_ADD_OPTION):
            self.register(None)
            if self.get_is_remote():
                self.activate_action("quick-add", None)
                self.get_dbus_connection().flush_sync(None)  # sent before this copy ends
                return 0
            self._start_quick_add = True
        return -1  # continue normal startup

    def do_dbus_register(self, connection, object_path) -> bool:
        Adw.Application.do_dbus_register(self, connection, object_path)
        self.search_provider.register(connection, object_path)
        return True

    def do_dbus_unregister(self, connection, object_path) -> None:
        self.search_provider.unregister(connection)
        Adw.Application.do_dbus_unregister(self, connection, object_path)

    def show_search(self, text: str) -> None:
        """Open the window with a search (from GNOME Shell)."""
        self.activate()
        self.window.search_bar.set_search_mode(True)
        self.window.search_entry.set_text(text)

    def do_startup(self):
        load_font()  # before anything draws text
        Adw.Application.do_startup(self)
        stuck.alive()
        GLib.set_application_name("Din")
        style.install()
        self.config = Config()
        self._icon = self.config["app-icon"]
        self._icon_wait = 0
        desktop.install(self._icon)
        self.config.settings.connect("changed::app-icon", self._on_icon_changed)
        ical.set_display_zone(self.config["time-zone"] or None)  # before anything reads a time
        set_time_format(self.config["time-format"])
        style.set_style(self.config["style"])
        stuck.alive()
        self.backend = Backend(share=self.config["share-with-gnome"], ask=True)
        stuck.alive()
        self.reminders = ReminderService(self, self.backend, self.config)
        self.backend.connect("notify::busy", self._ensure_calendar)
        self._install_actions()

    def do_activate(self):
        if self._start_hidden:
            # At login, or for the reminder helper: show what was missed, write down
            # what's to come, and quit.
            self._start_hidden = False
            self.hold()
            self.reminders.when_ready(self.release)
            return
        if self._start_quick_add:
            self._start_quick_add = False
            self._quick_add()
            return
        self._make_window()
        self.window.quick_only = False
        self.window.present()

    def _make_window(self) -> None:
        if self.window is not None:
            return
        stuck.alive()
        self.window = Window(self, self.backend, self.config)
        stuck.alive()
        self.window.connect("close-request", self._on_close_request)
        self.reminders.when_ready(self._ask_background)
        self._daily_check = DailyCheck(self)
        self._update_watch = desktop.watch_for_update(self._on_updated)
        GLib.timeout_add_seconds(20, lambda: daily(self.backend, self.config) and False)
        GLib.timeout_add_seconds(1800, lambda: daily(self.backend, self.config) or True)

    def _on_updated(self) -> None:
        if self.window and not self.window.quick_only:  # quick add closes by itself
            dialog = self.window.get_visible_dialog()
            if isinstance(dialog, UpdatesDialog) and dialog.updating:
                return  # it says so
            text = _("Din was updated. Open it again to use the new version")
            self.window.toast(text, again=self._quit, button=_("_Quit"))

    def _quick_add(self) -> None:
        """Quick add in a window of its own (`din --quick-add`, or the launcher's menu).
        If Din isn't open, it's made unseen, and quits again when that's done."""
        if self.backend.asking:  # the very first start: the welcome page first
            self.activate()
            return
        if self.window is None:
            self._make_window()
            self.window.quick_only = True

        def closed() -> None:
            if self.window.quick_only:
                self._when_written(lambda: self.window.quick_only and self.window.destroy())

        self.window.quick_add.open_alone(closed)

    def _join(self, url: str) -> None:
        """A video meeting from a reminder or a menu. App actions can be called by other
        programs over D-Bus, so only web links are opened this way."""
        if (GLib.Uri.peek_scheme(url) or "") in ("https", "http"):
            Gio.AppInfo.launch_default_for_uri(url, None)

    def do_open(self, files, _n_files, _hint):
        """An .ics file opened from Files or an email app (an invitation, say)."""
        self.activate()
        self.window.open_files(files)

    def _ensure_calendar(self, *_args) -> None:
        """The first time, there's always a calendar to add events to, and a task list."""
        lists = self.backend.ensure_task_list(_("To Do"))
        if self.backend.ensure_calendar(_("Personal")) and lists:
            self.backend.disconnect_by_func(self._ensure_calendar)

    def do_shutdown(self):
        stuck.stop()  # writing everything down may take as long as it needs
        updating.quitting()
        if self.window:
            self.window.save_state()
            self.window.accounts.close()
        if hasattr(self, "reminders"):  # not if starting up failed
            if self._icon_wait:
                GLib.source_remove(self._icon_wait)
                self._change_icon()
            self.reminders.save()
            self.wait_after = self.reminders.hand_over()
        Gio.Settings.sync()  # settings are written in the background; finish before quitting
        Adw.Application.do_shutdown(self)

    def _on_close_request(self, window: Window) -> bool:
        window.save_state()
        if not (self.backend.writing or window.accounts.unsent):
            return False
        window.set_visible(False)
        self._when_written(window.destroy)
        return True

    def _quit(self) -> None:
        self._when_written(self.quit)

    def restart(self) -> None:
        self.restart_after = True
        self._quit()

    def _when_written(self, then: Callable[[], None]) -> None:
        """Quit only once every change is in its calendar, and in the undo history. A
        server gets a few seconds too; what it didn't get is sent next time."""
        began = time.monotonic()

        def unfinished() -> bool:
            if self.backend.writing:
                return True
            if self.window is None or time.monotonic() - began > SEND_S:
                return False
            self.window.accounts.send_now()
            return self.window.accounts.unsent

        def look() -> bool:
            if unfinished():
                return GLib.SOURCE_CONTINUE
            then()
            return GLib.SOURCE_REMOVE

        if unfinished():
            GLib.timeout_add(50, look)
        else:
            then()

    def _ask_background(self) -> None:
        """In a Flatpak: ask to wait for reminders without a window, if that's needed."""
        if desktop.IN_FLATPAK and self.config["run-in-background"] and not self.reminders.desktop.active:
            desktop.request_background(desktop.autostart_enabled(self.config))

    # -- actions -----------------------------------------------------------------

    def _install_actions(self) -> None:
        for name, handler in [
            ("quit", self._quit),
            ("about", self._show_about),
            ("preferences", self._show_preferences),
            ("quick-add", self._quick_add),
            ("shortcuts", self._show_shortcuts),
            ("check-updates", self._check_updates),
            ("help", self._show_help),
        ]:
            action = Gio.SimpleAction.new(name, None)
            action.connect("activate", lambda _a, _p, h=handler: h())
            self.add_action(action)

        # A newer Din that's started asks for it, to take this one's place (handover.py).
        self.add_action(Gio.SimpleAction.new_stateful("version", None, GLib.Variant("s", VERSION)))
        show_date = Gio.SimpleAction.new("show-date", GLib.VariantType.new("s"))
        show_date.connect("activate", self._on_show_date)
        self.add_action(show_date)
        join = Gio.SimpleAction.new("join", GLib.VariantType.new("s"))  # a video meeting's link
        join.connect("activate", lambda _a, p: self._join(p.get_string()))
        self.add_action(join)
        finish = Gio.SimpleAction.new("finish-task", GLib.VariantType.new("s"))
        finish.connect("activate", lambda _a, p: self._finish_task(p.get_string()))
        self.add_action(finish)
        snooze = Gio.SimpleAction.new("snooze", GLib.VariantType.new("s"))
        snooze.connect("activate", lambda _a, p: self.reminders.snooze(p.get_string()))
        self.add_action(snooze)
        for name, handler in [
            ("calendars", lambda: self._show_preferences("calendars")),
            ("customize-dock", lambda: self._show_preferences("dock")),
        ]:
            action = Gio.SimpleAction.new(name, None)
            action.connect("activate", lambda _a, _p, h=handler: h())
            self.add_action(action)

        accels = {
            "app.quit": ["<Control>q"],
            "app.preferences": ["<Control>comma"],
            "app.shortcuts": ["<Control>question"],
            "app.help": ["F1"],
            "win.close": ["<Control>w"],
            "win.toggle-sidebar": ["F9"],
            "win.refresh": ["<Control>r"],
            "win.search": ["<Control>f"],
            "win.jump": ["<Control>g"],
            "win.print": ["<Control>p"],
            "win.new-event": ["<Control>n"],
            "win.today": ["<Control>t"],
            "win.previous": ["<Alt>Left", "<Control>Page_Up"],
            "win.next": ["<Alt>Right", "<Control>Page_Down"],
            "win.zoom-in": ["<Control>plus", "<Control>equal", "<Control>KP_Add"],
            "win.zoom-out": ["<Control>minus", "<Control>KP_Subtract"],
            "win.zoom-reset": ["<Control>0", "<Control>KP_0"],
        }
        accels.update({f"win.view-{name}": [accel] for name, accel, _icon in VIEWS})
        # Copy, paste, delete, undo and redo are bound in the window, only while
        # the calendar has focus (see window.EVENT_SHORTCUTS).
        for action, keys in accels.items():
            self.set_accels_for_action(action, keys)

    def _on_show_date(self, _action, param) -> None:
        self.activate()
        self.window.open_day(date.fromisoformat(param.get_string()))

    def _finish_task(self, ident: str) -> None:
        """Mark as Done, in a notification: also when that starts Din, unseen."""
        self.withdraw_notification(f"task-{ident}")
        self.hold()
        waited = 0

        def look() -> bool:
            nonlocal waited
            waited += 1
            for task in self.backend.tasks():
                if f"{task.list}\x1f{task.uid}" == ident:
                    if not task.done:
                        self._write_finished(task)
                    break
            else:
                if waited < 100:  # its list isn't read yet
                    return GLib.SOURCE_CONTINUE
            self._when_written(self.release)
            return GLib.SOURCE_REMOVE

        GLib.timeout_add(100, look)

    def _write_finished(self, task: Task) -> None:
        if self.window is not None:
            self.window.toggle_task(task, True)
            return

        def written(_result, error: GLib.Error | None) -> None:
            if error:
                print(f"Din: couldn’t mark a task as done: {error.message}", file=sys.stderr)

        self.backend.run(self.backend.plan_save_task(finish(task, date.today())), written)

    def _on_icon_changed(self, *_args) -> None:
        """Once the choice has settled: the desktop loads all its icons anew each time."""
        if self._icon_wait:
            GLib.source_remove(self._icon_wait)
        self._icon_wait = GLib.timeout_add(ICON_WAIT_MS, self._change_icon)

    def _change_icon(self) -> None:
        self._icon_wait = 0
        look = self.config["app-icon"]
        if look == self._icon:
            return
        if desktop.set_icon(look):
            self._icon = look
            return
        self.config["app-icon"] = self._icon
        if self.window:
            self.window.toast(_("Couldn’t change the icon in your list of apps"))

    def _show_help(self) -> None:
        """The user guide, on Din's website, in the browser."""
        self.activate()
        open_uri(HELP_URL, self.window)

    def _check_updates(self) -> None:
        self.activate()
        if not isinstance(self.window.get_visible_dialog(), UpdatesDialog):
            UpdatesDialog(self.config).present(self.window)

    def _show_about(self) -> None:
        """Built from the AppStream file, so About and Flathub always match: name,
        developer, license, links and this version's release notes."""
        about = Adw.AboutDialog.new_from_appdata(f"{RESOURCE_BASE}/metainfo.xml", VERSION)
        about.set_application_icon(desktop.icon_name(self.config["app-icon"]))
        about.set_version(VERSION)
        about.set_developers(["Nave Kuhar"])
        about.set_copyright("© 2026 Nave Kuhar")
        about.set_translator_credits(_("translator-credits"))
        icons = FOLDER.joinpath("data/icons", style.ICON_THEME, "LICENSE-lucide.txt")
        if icons.is_file():
            text = GLib.markup_escape_text(icons.read_text("utf-8"))
            about.add_legal_section(_("Icons"), "© Lucide Icons and Contributors", Gtk.License.CUSTOM, text)
        if not _add_donate_row(about, self.window):
            about.add_link(_("Donate to Taara"), DONATE_URL)  # libadwaita's layout changed: Details page
        about.present(self.window)

    def _show_preferences(self, page_name: str | None = None) -> None:
        self.activate()
        builder = Gtk.Builder.new_from_resource(f"{RESOURCE_BASE}/ui/preferences.ui")
        get = builder.get_object
        config, window = self.config, self.window

        def combo(row_id, key, choices, apply=True):
            """Fill a combo row with (label, value) choices bound to a config key."""
            row = get(row_id)
            if row.get_enable_search():  # first: it selects again, and nothing was chosen
                row.set_expression(Gtk.PropertyExpression.new(Gtk.StringObject, None, "string"))
            row.set_model(Gtk.StringList.new([label for label, _value in choices]))
            values = [value for _label, value in choices]
            row.set_selected(values.index(config[key]) if config[key] in values else 0)

            def changed(r, _p):
                config[key] = values[r.get_selected()]
                if apply:
                    window.apply_settings()

            row.connect("notify::selected", changed)

        def switch(row_id, key, apply=True):
            row = get(row_id)
            row.set_active(bool(config[key]))

            def changed(r, _p):
                config[key] = r.get_active()
                if key in ("online", "weather"):
                    window.weather.refresh()
                if apply:
                    window.apply_settings()

            row.connect("notify::active", changed)
            return row

        look = get("style")
        look.set_active_name(config["style"])

        def restyle(group, _p):
            config["style"] = group.get_active_name()
            style.set_style(config["style"])

        look.connect("notify::active-name", restyle)
        switch("compact", "compact")
        command = desktop.quick_add_command()
        get("quick_add_command").set_subtitle(command)

        def copy_command(button: Gtk.Button) -> None:
            button.get_clipboard().set(command)
            button.set_icon_name("object-select-symbolic")
            GLib.timeout_add(1500, lambda: button.set_icon_name("edit-copy-symbolic"))

        get("copy_quick_add_command").connect("clicked", copy_command)
        writable = [(c.name, c.uid) for c in self.backend.writable_calendars()]
        combo("new_event_calendar", "new-event-calendar", [(_("Last used"), ""), *writable], apply=False)
        combo(
            "all_day_reminder",
            "all-day-reminder",
            [
                (_("None"), -1),
                (_("1 day before, {time}").format(time=fmt_hour(9)), 900),
                (_("1 day before, {time}").format(time=fmt_hour(18)), 360),
                (_("1 week before, {time}").format(time=fmt_hour(9)), 7 * 1440 - 540),
            ],
            apply=False,
        )
        minutes = lambda *n: [(ngettext("{n} minute", "{n} minutes", m).format(n=m), m) for m in n]  # noqa: E731
        combo("snap_minutes", "snap-minutes", minutes(5, 10, 15, 30) + [(_("1 hour"), 60)], apply=False)
        combo(
            "open_with",
            "open-with",
            [(_("Last used view"), "")]
            + [(_("Day"), "day"), (_("Week"), "week"), (_("Month"), "month"), (_("Agenda"), "agenda")],
            apply=False,
        )
        combo("snooze_minutes", "snooze-minutes", minutes(5, 10, 15, 30) + [(_("1 hour"), 60)], apply=False)
        switch("leave_reminders", "leave-reminders", apply=False)
        events = switch("event_reminders", "event-reminders", apply=False)
        if self.reminders.desktop.active and config["share-with-gnome"]:
            events.set_sensitive(False)
            events.set_subtitle(_("GNOME shows these. Its notification settings have the switch."))
        switch("task_reminders", "task-reminders", apply=False)
        switch("missed_reminders", "missed-reminders", apply=False)
        summary = switch("morning_summary", "morning-summary", apply=False)

        def write_summary(*_args) -> None:
            summary.set_subtitle(_("What’s on today, at {time}").format(time=fmt_hour(SUMMARY_HOUR)))

        write_summary()
        combo(
            "default_reminder",
            "default-reminder",
            [(_("None"), -1)] + [(_(label), value) for label, value in REMINDER_CHOICES],
            apply=False,
        )
        combo(
            "default_duration",
            "default-duration",
            [
                (_("15 minutes"), 15),
                (_("30 minutes"), 30),
                (_("45 minutes"), 45),
                (_("1 hour"), 60),
                (_("90 minutes"), 90),
                (_("2 hours"), 120),
            ],
            apply=False,
        )
        combo(
            "first_weekday",
            "first-weekday",
            [(_("From the region"), -1), (_("Sunday"), 6), (_("Monday"), 0), (_("Saturday"), 5)],
        )
        combo("week_span", "week-span", [(_("7 days"), 7), (_("4 days"), 4), (_("3 days"), 3)])
        switch("hide_weekends", "hide-weekends")
        show_tasks = switch("show_tasks", "show-tasks")
        at_time = switch("tasks_at_time", "tasks-at-time")
        show_tasks.bind_property("active", at_time, "sensitive", GObject.BindingFlags.SYNC_CREATE)
        switch("week_numbers", "week-numbers")
        switch("show_year_view", "show-year-view")
        others = otherdates.available()
        combo(
            "second_calendar",
            "second-calendar",
            [(_("None"), "")] + [(_(otherdates.NAMES[kind]), kind) for kind in others],
        )
        get("second_calendar").set_visible(bool(others))
        combo(
            "time_format",
            "time-format",
            [(_("From the region"), "auto"), (_("12-hour"), "12h"), (_("24-hour"), "24h")],
        )

        def fill_zones(page) -> None:
            """Hundreds of them: only once their page is opened."""
            page.disconnect(opened)
            zones = [(ical.zone_label(z), z) for z in ical.all_tzids()]
            computer = _("This Computer’s ({zone})").format(
                zone=ical.zone_label(ical.COMPUTER_TZID).rsplit("/", 1)[-1]
            )
            combo("time_zone", "time-zone", [(computer, ""), *zones])
            combo("second_timezone", "second-timezone", [(_("None"), ""), *zones])

        opened = get("views").connect("map", fill_zones)
        switch("shade_work_hours", "shade-work-hours")
        hours_row = get("work_hours")

        def write_hours(*_args) -> None:
            hours_row.set_subtitle(workhours.describe(workhours.of(config)))

        def hours_changed() -> None:
            write_hours()
            window.apply_settings()

        write_hours()
        get("time_format").connect("notify::selected", write_hours)  # after combo()'s own handler
        get("time_format").connect("notify::selected", write_summary)
        hours_row.connect(
            "activated",
            lambda _r: dialog.push_subpage(
                subpage(
                    _("Working Hours"),
                    workhours.WorkHoursPage(config, hours_changed, narrow=window.get_width() < 480),
                )
            ),
        )

        offline = switch("work_offline", "work-offline", apply=False)
        offline.connect("notify::active", lambda *_args: window.online_changed())
        online = switch("online", "online")
        offline.bind_property(
            "active",
            online,
            "sensitive",
            GObject.BindingFlags.SYNC_CREATE | GObject.BindingFlags.INVERT_BOOLEAN,
        )
        show_weather = switch("show_weather", "weather")
        place_row = get("weather_place")
        combo(
            "temperature_unit",
            "temperature-unit",
            [(_("From the region"), "auto"), (_("Celsius (°C)"), "c"), (_("Fahrenheit (°F)"), "f")],
        )
        for row in (show_weather, place_row, get("temperature_unit")):
            online.bind_property("active", row, "sensitive", GObject.BindingFlags.SYNC_CREATE)
        place = config["weather-place"]

        def picked(p) -> None:
            config["weather-place"] = {"name": p.label, "lat": p.lat, "lon": p.lon}
            window.weather.refresh()

        search = PlaceSearch(
            place_row, picked, near=lambda: places.home(config), enabled=lambda: config.online
        )
        search.set_text(place["name"] if place else "")

        icons: IconRow = get("app_icon")
        icons.set_visible(desktop.can_change_icon())

        def choose_icon(look: str) -> str:
            config["app-icon"] = look
            return config["app-icon"]  # as it was, if it can't be changed

        icons.fill(config["app-icon"], choose_icon)
        combo("app_name", "app-name", [("Din", "din"), (_("Calendar"), "calendar")])
        switch("share_with_gnome", "share-with-gnome")
        switch("system_search", "system-search", apply=False)
        if desktop.IN_FLATPAK:  # which leaves this to the person, for every app
            get("system_search").set_subtitle(_("First turn Din on in Settings → Search"))
        elif desktop.APPIMAGE:  # GNOME looks for it in the system's folders only
            get("system_search").set_visible(False)
        switch("check_updates", "check-updates", apply=False)
        if self.reminders.desktop.active:  # the desktop shows them, so there's little left for Din
            get("closed_group").set_description(
                _("GNOME shows your reminders, so Din doesn’t have to keep running.")
            )
            get("run_in_background").set_subtitle(_("For what GNOME doesn’t show, such as when to leave"))
        background = get("run_in_background")
        background.set_active(config["run-in-background"])
        background.connect("notify::active", self._on_background_toggled)
        autostart = get("autostart")
        autostart.set_active(desktop.autostart_enabled(config))
        autostart.connect("notify::active", lambda row, _p: desktop.set_autostart(row.get_active(), config))

        pages = [
            get("general"),
            get("views"),
            CalendarsPage(self.backend, window, window.toast),
            AccountsPage(window),
            get("notifications"),
            DockPage(window),
            get("online_extras"),
            DataPage(window, config),
            get("advanced"),
        ]
        dialog = PreferencesDialog(pages, page_name)
        dialog.present(window)

    def _on_background_toggled(self, row, _pspec) -> None:
        self.config["run-in-background"] = row.get_active()
        self._ask_background()

    def _show_shortcuts(self) -> None:
        ShortcutsDialog().present(self.window)


def _started(shown: list) -> bool:
    """Each second while Din starts. A window that was there the last time has been drawn."""
    if shown:
        stuck.stop()
        return GLib.SOURCE_REMOVE
    stuck.alive()
    shown += [w for w in Gtk.Window.list_toplevels() if w.get_mapped()]
    return GLib.SOURCE_CONTINUE


def _collect_again() -> bool:
    gc.enable()
    return GLib.SOURCE_REMOVE


def main() -> int:
    GLib.timeout_add_seconds(GC_AFTER_S, _collect_again)  # turned off while Din loads (__init__.py)
    app = Application()
    Gio.Application.set_default(app)  # frozen.py's question may have been it before
    stuck.watch()
    GLib.timeout_add_seconds(1, _started, [])
    status = app.run(sys.argv)
    stuck.stop()
    if app.restart_after:
        waiting.restart()
    if app.wait_after:
        waiting.become(waiting.OPTION)
    return status
