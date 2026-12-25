# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""The main window: header bar, sidebar, the views and all event actions."""

from __future__ import annotations

import sys
from collections.abc import Callable, Collection
from dataclasses import dataclass, replace
from datetime import date, datetime, time, timedelta

from gi.repository import Adw, Gdk, Gio, GLib, GObject, Graphene, Gtk, Pango

from . import desktop, places, printing, weather, worldclock
from .config import Config
from .i18n import N_, _, ngettext, pgettext
from .layout import Change, align_starts, same_length, space_evenly
from .model import accounts, ical, repeat
from .model.accounts import Account, Accounts, Report
from .model.dates import date_format, fmt_day, month_first
from .model.eds import Backend, Calendar, LocalCalendar
from .model.history import History
from .model.meetings import find_meeting
from .model.models import (
    NO_RULE,
    TASK_COLOR,
    Event,
    Freq,
    Occurrence,
    Reply,
    Scope,
    Task,
    TaskMark,
    overlaps,
    sort_occurrences,
)
from .model.quickadd import QuickEvent
from .model.quickadd import parse as quick_parse
from .model.tasks import finish
from .model.templates import Template, Templates, starts_like, understand, with_name
from .model.trash import TASK, Deleted, Trash
from .online import USER_AGENT
from .resources import RESOURCE_BASE
from .weather import WeatherService
from .widgets import workhours
from .widgets.accounts import AddAccountDialog, PasswordDialog
from .widgets.agenda import AgendaView
from .widgets.calendars import (
    calendar_choices,
    can_remove,
    confirm_remove,
    edit_calendar_dialog,
    export_calendars,
    grouped_calendars,
    import_flow,
    new_calendar_dialog,
    open_online_accounts,
)
from .widgets.countdowns import Countdowns, CountdownsDialog, sidebar_row
from .widgets.deleted import DeletedDialog
from .widgets.dialogs import FormDialog, add_row, menu_item, menu_style, popup_at, popup_menu, rectangle
from .widgets.dock import Dock
from .widgets.draw import (
    Theme,
    fmt_date_time,
    fmt_time,
    fmt_time_range,
    on_clock_change,
    set_first_weekday,
    set_time_format,
    spoken_event,
)
from .widgets.editor import CalendarChoice, EventEditor, ask_scope, open_uri, overlap_text, reminder_label
from .widgets.emptypage import EmptyPage
from .widgets.eventpopover import EventDetails, EventPopover
from .widgets.freetimes import free_times_dialog
from .widgets.gotodate import go_to_date_dialog
from .widgets.letgo import let_go, watch_dialogs
from .widgets.minicalendar import MiniCalendar
from .widgets.month import MonthView
from .widgets.motion import Turner, ease_by
from .widgets.print_dialog import PrintDialog
from .widgets.quickentry import QuickEntry
from .widgets.quickwindow import QuickAddWindow
from .widgets.selectionbar import ALIGN, SelectionBar
from .widgets.style import check_css_class, color_css_class, event_dot, set_color_class
from .widgets.tasks import TaskDialog, task_row
from .widgets.templates import Suggestions, TemplateForm, TemplatesDialog
from .widgets.timegrid import ZOOM_STEP, TimeGridView
from .widgets.welcome import Welcome, bring_dialog
from .widgets.year import YearView

VIEWS = [  # name, shortcut, icon (for the bottom switcher), in the order of the view toggles
    ("day", "<Control>1", "view-paged-symbolic"),
    ("week", "<Control>2", "view-dual-symbolic"),
    ("month", "<Control>3", "view-grid-symbolic"),
    ("year", "<Control>4", "view-app-grid-symbolic"),  # only when turned on in Preferences
    ("agenda", "<Control>5", "view-list-symbolic"),
]
UPCOMING_DAYS = 14
MENU_CALENDARS = 8  # shown in an event's own menu; more of them go in a submenu
PROGRESS_FROM = 200  # imports bigger than this show a progress row
RECENT_SEARCHES = 5
FIRST_RESULTS = 20  # rows shown at once, usually more than fit; the rest when Din is idle
RESULTS_STEP = 10
SIDEBAR_ROWS = 3  # upcoming events and open tasks shown before "Show More"
LOCAL_BACKENDS = ("local", "holidays", "contacts", "weather")
DROP_WAIT_MS = 5000  # longest to show a saved drop the calendar hasn’t reported yet

# Event shortcuts that would clash with text editing (copy, paste, delete,
# undo, select all) only apply while the calendar has focus, not in dialogs.
EVENT_SHORTCUTS = [
    ("<Control>c", "win.copy"),
    ("<Control>x", "win.cut"),
    ("<Control>v", "win.paste"),
    ("<Control>d", "win.duplicate"),
    ("<Control>a", "win.select-all"),
    ("<Control>z", "win.undo"),
    ("<Shift><Control>z", "win.redo"),
    ("Delete", "win.delete"),
    ("KP_Delete", "win.delete"),
    ("BackSpace", "win.delete"),
    ("Return", "win.open"),
    ("KP_Enter", "win.open"),
    ("Escape", "win.select-none"),
    # Taara's calendar keys: T for today, Page Up and Page Down for the period.
    ("t", "win.today"),
    ("Page_Up", "win.previous"),
    ("Page_Down", "win.next"),
]


def _toggles(group: Adw.ToggleGroup) -> list[Adw.Toggle]:
    return [group.get_toggle(i) for i in range(group.get_n_toggles())]


def as_date(target: date | datetime) -> date:
    return target.date() if isinstance(target, datetime) else target


def relative_day(d: date) -> str:
    today = date.today()
    if d == today:
        return _("Today")
    if d == today + timedelta(days=1):
        return _("Tomorrow")
    if today < d < today + timedelta(days=7):
        return d.strftime("%A")
    return d.strftime(date_format(N_("%a, %b %-d")))


def how_far(occ: Occurrence) -> str:
    """ "Past", "Now", "Today" or "In 2 days", for a search result."""
    now = datetime.now()
    if occ.end <= now:
        return _("Past")
    if occ.start <= now:
        return _("Now")
    days = (occ.start.date() - now.date()).days
    if days < 2:
        return relative_day(occ.start.date())
    return ngettext("In {n} day", "In {n} days", days).format(n=days)


def describe_occurrence(occ: Occurrence, calendar_name: str = "") -> str:
    """What's announced when an event is selected: as in the grids, with the full date."""
    return spoken_event(occ, calendar_name, date_format(N_("%A, %B %-d")))


def describe_when(start: datetime, end: datetime, all_day: bool, full: bool = False) -> str:
    """ "Thu, November 26 · 6:00 – 7:00 PM"; full: "Thursday, November 26 · …". With the
    year when it isn't this one."""

    def written(day: datetime) -> str:
        if day.year != date.today().year:
            return day.strftime(date_format(N_("%A, %B %-d, %Y") if full else N_("%a, %B %-d, %Y")))
        return day.strftime(date_format(N_("%A, %B %-d") if full else N_("%a, %B %-d")))

    day = written(start)
    if all_day:
        days = (end.date() - start.date()).days
        if days <= 1:
            return _("{day} · All day").format(day=day)
        last = written(end - timedelta(days=1))
        return _("{first} – {last}").format(first=day, last=last)
    same_day = end.date() == start.date() or end == datetime.combine(start.date() + timedelta(days=1), time())
    if same_day:
        return _("{day} · {time}").format(day=day, time=fmt_time_range(start, end))
    return _("{day} · {start} – {end} ({end_day})").format(
        day=day, start=fmt_time(start), end=fmt_time(end), end_day=end.strftime("%a")
    )


def count_label(n: int) -> str:
    return ngettext("{n} event", "{n} events", n).format(n=n)


@dataclass(eq=False)
class Drop:
    """A dragged event, shown where it was dropped until the calendar reports the change."""

    old_key: tuple | None  # the occurrence it replaces; None for a copy
    shown: Occurrence
    saved: bool = False


def one_off(ev: Event) -> Event:
    """ev without a repeat rule: a single event (e.g. a copy of one occurrence)."""
    return ev.set_rule(NO_RULE)


@Gtk.Template(resource_path=f"{RESOURCE_BASE}/ui/window.ui")
class Window(Adw.ApplicationWindow):
    __gtype_name__ = "DinWindow"

    toasts: Adw.ToastOverlay = Gtk.Template.Child()
    split_view: Adw.OverlaySplitView = Gtk.Template.Child()
    calendar_box: Gtk.Box = Gtk.Template.Child()
    calendar_list: Gtk.ListBox = Gtk.Template.Child()
    upcoming: Gtk.ListBox = Gtk.Template.Child()
    upcoming_empty: Gtk.Label = Gtk.Template.Child()
    countdowns_section: Gtk.Box = Gtk.Template.Child()
    countdowns_list: Gtk.ListBox = Gtk.Template.Child()
    tasks_section: Gtk.Box = Gtk.Template.Child()
    tasks_list: Gtk.ListBox = Gtk.Template.Child()
    clocks_list: Gtk.ListBox = Gtk.Template.Child()
    view_toggles: Adw.ToggleGroup = Gtk.Template.Child()
    view_bar: Adw.ViewSwitcherBar = Gtk.Template.Child()
    progress_revealer: Gtk.Revealer = Gtk.Template.Child()
    zone_label: Gtk.Label = Gtk.Template.Child()
    progress_label: Gtk.Label = Gtk.Template.Child()
    progress_bar: Gtk.ProgressBar = Gtk.Template.Child()
    progress_stop: Gtk.Button = Gtk.Template.Child()
    narrow_breakpoint: Adw.Breakpoint = Gtk.Template.Child()
    short_breakpoint: Adw.Breakpoint = Gtk.Template.Child()
    tiny_breakpoint: Adw.Breakpoint = Gtk.Template.Child()
    narrow_short_breakpoint: Adw.Breakpoint = Gtk.Template.Child()
    tiny_short_breakpoint: Adw.Breakpoint = Gtk.Template.Child()
    new_event_button: Gtk.Button = Gtk.Template.Child()
    new_event_end_button: Gtk.Button = Gtk.Template.Child()
    menu_button: Gtk.MenuButton = Gtk.Template.Child()
    dock_menu_button: Gtk.MenuButton = Gtk.Template.Child()
    no_results: Adw.Bin = Gtk.Template.Child()
    quick_add_overlap: Gtk.Box = Gtk.Template.Child()
    quick_add_suggestions: Suggestions = Gtk.Template.Child()
    quick_add_overlap_text: Gtk.Label = Gtk.Template.Child()
    new_calendar_button: Gtk.Button = Gtk.Template.Child()
    quick_add_popover: Gtk.Popover = Gtk.Template.Child()
    quick_add_entry: QuickEntry = Gtk.Template.Child()
    quick_add_stack: Gtk.Stack = Gtk.Template.Child()
    quick_add_hint: Gtk.Label = Gtk.Template.Child()
    quick_add_result: Gtk.Box = Gtk.Template.Child()
    quick_add_dot: Gtk.Box = Gtk.Template.Child()
    quick_add_title: Gtk.Label = Gtk.Template.Child()
    quick_add_when: Gtk.Label = Gtk.Template.Child()
    quick_add_details: Gtk.Label = Gtk.Template.Child()
    quick_edit_button: Gtk.Button = Gtk.Template.Child()
    quick_add_button: Gtk.Button = Gtk.Template.Child()
    search_bar: Gtk.SearchBar = Gtk.Template.Child()
    search_entry: Gtk.SearchEntry = Gtk.Template.Child()
    banner: Adw.Banner = Gtk.Template.Child()
    content_stack: Gtk.Stack = Gtk.Template.Child()
    search_stack: Gtk.Stack = Gtk.Template.Child()
    search_results: Gtk.ListBox = Gtk.Template.Child()
    recent_searches: Gtk.ListBox = Gtk.Template.Child()
    period_label: Gtk.Label = Gtk.Template.Child()
    year_label: Gtk.Label = Gtk.Template.Child()
    spinner: Adw.Spinner = Gtk.Template.Child()
    stack: Adw.ViewStack = Gtk.Template.Child()
    views_overlay: Gtk.Overlay = Gtk.Template.Child()
    turner: Turner = Gtk.Template.Child()
    style_probes: Gtk.Box = Gtk.Template.Child()
    day_list_scroller: Gtk.ScrolledWindow = Gtk.Template.Child()
    day_list: Gtk.ListBox = Gtk.Template.Child()
    day_list_title: Gtk.Label = Gtk.Template.Child()
    calendar_bar: Gtk.ScrolledWindow = Gtk.Template.Child()
    dock_box: Gtk.Box = Gtk.Template.Child()

    def __init__(self, app: Adw.Application, backend: Backend, config: Config):
        super().__init__(application=app)
        self.backend = backend
        self.config = config
        self.theme = Theme(self.style_probes)
        self.touched = False  # the views were last pressed with a finger
        self.selection_bar = SelectionBar()  # over the views, while several events are selected
        self.hour_zoom = config["hour-zoom"]  # day and week views; saved a moment after changing
        weather.set_unit(config["temperature-unit"])
        self.weather = WeatherService(config)  # the forecast shown under the days
        # Whether the coming events' places are open then (looked up in the background).
        places.load_cache()
        self._forget_event_texts()
        self.place_checker = places.PlaceChecker(config, self.refresh)
        self._zoom_save = 0
        self.views_overlay.add_overlay(self.selection_bar)
        self.current = date.today()  # the date the visible period is built around
        self.target: date | datetime = self.current  # focused day/slot, for paste & new
        self.selection: list[Occurrence] = []
        self.clipboard: list[tuple[Event, timedelta]] = []  # events and offsets from the first
        self.history = History()
        self.trash = Trash(backend.local.root)
        self.accounts = Accounts(backend, config, self.trash, agent=USER_AGENT)
        self.accounts.connect("changed", lambda *_args: self._update_banner())
        self.accounts.connect(
            "not-stored",
            lambda *_args: self.toast(
                _("Your password couldn’t be stored, so Din asks for it when it starts again")
            ),
        )
        self.accounts.connect("synced", lambda _a, report: self._on_synced(report))
        self.templates = Templates(backend.local.root)
        self._picked: Template | None = None  # in quick add: an event used before
        self._quick_window: QuickAddWindow | None = None  # quick add on its own (see quick_add_alone)
        self.quick_only = False  # made for that window, and not shown itself
        self._deleted_dialog: DeletedDialog | None = None
        self._cut: tuple[str, ...] = ()  # what the clipboard took out, as entries of the trash
        self._visible_range = None
        self._select_after_refresh: set | None = None
        self._searched = ""  # the search on screen, if it found something
        self._results_text = ""  # what the rows of results are for
        self._more_results = 0  # the idle source adding the rest of them
        self._undo_toast: Adw.Toast | None = None  # the one about the last change
        self._drops: list[Drop] = []  # dragged events waiting for the calendar to save them

        self.set_default_size(config["width"], config["height"])
        if desktop.DEVEL:  # libadwaita's striped header bar, so it's never mistaken for the release
            self.add_css_class("devel")
        if config["maximized"]:
            self.maximize()
        self._apply_first_weekday()
        self._apply_display_zone()  # the zone label, when Preferences shows another zone

        self._event_popover: Gtk.Popover | None = None
        self._big_imports: list = []  # imports showing the progress row, in the order they run
        self.narrow = False  # below 550sp: month dots and the day's events listed underneath
        self.views = {
            "day": TimeGridView(self, "day"),
            "week": TimeGridView(self, "week"),
            "month": MonthView(self),
            "year": YearView(self),
            "agenda": AgendaView(self),
        }
        for name, _accel, icon in VIEWS:
            self.stack.add_titled_with_icon(self.views[name], name, self.views[name].page_title(), icon)
        # The round toggle group in the header; very narrow windows show the same
        # views in the bottom bar (view_bar) instead. Both follow the view stack.
        self._fill_view_toggles()

        self.calendar = MiniCalendar(self._on_calendar_day, self._days_with_events)
        self.calendar_box.append(self.calendar)
        self.calendar_list.set_header_func(self._calendar_list_header)
        right_click = Gtk.GestureClick(button=Gdk.BUTTON_SECONDARY)
        right_click.connect("pressed", lambda _g, _n, x, y: self._calendar_menu(x, y))
        self.calendar_list.add_controller(right_click)
        long_press = Gtk.GestureLongPress(touch_only=True)
        long_press.connect("pressed", lambda _g, x, y: self._calendar_menu(x, y))
        self.calendar_list.add_controller(long_press)
        menu_key = Gtk.EventControllerKey()
        menu_key.connect("key-pressed", self._on_calendar_list_key)
        self.calendar_list.add_controller(menu_key)
        self.new_calendar_button.connect("clicked", lambda _b: new_calendar_dialog(self.backend, self))
        self.calendar_list.connect("row-activated", self._on_calendar_row_activated)
        self.day_list.connect("row-activated", self._on_day_row_activated)
        self.upcoming.connect("row-activated", self._on_upcoming_activated)
        self.countdowns_list.connect("row-activated", self._on_upcoming_activated)
        self.connect("notify::current-breakpoint", lambda *_args: self._on_breakpoint())
        # .ics files dropped on the window are added like opened ones.
        # While they're dragged over the window, a dashed outline says what happens (DropTarget).
        self.drop_overlay = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL,
            spacing=12,
            can_target=False,
            visible=False,
            css_classes=["drop-overlay"],
        )
        self.drop_overlay.append(
            Gtk.Image(
                icon_name="x-office-calendar-symbolic", pixel_size=64, vexpand=True, valign=Gtk.Align.END
            )
        )
        self.drop_overlay.append(
            Gtk.Label(
                label=_("Drop to Add Events"), vexpand=True, valign=Gtk.Align.START, css_classes=["title-2"]
            )
        )
        self.views_overlay.add_overlay(self.drop_overlay)
        drop = Gtk.DropTarget.new(Gdk.FileList, Gdk.DragAction.COPY)
        drop.set_preload(True)  # to see the files while they're dragged over
        drop.connect("notify::value", self._on_drag_value)
        drop.connect("leave", lambda *_args: self.drop_overlay.set_visible(False))
        drop.connect("drop", self._on_drop)
        self.add_controller(drop)
        self._banner_action: Callable[[], None] = lambda: None
        self.banner.connect("button-clicked", lambda *_args: self._banner_action())

        # Search: Ctrl+F, the search button, or just start typing.
        self.search_bar.set_key_capture_widget(self)
        self.search_bar.connect_entry(self.search_entry)
        self.search_entry.connect("search-changed", lambda *_args: self._update_search())
        self.search_bar.connect("notify::search-mode-enabled", lambda *_args: self._update_search())
        self.search_results.connect("row-activated", self._on_result_activated)

        # Tasks in the sidebar: a "New task" field, then open tasks.
        self._show_done_tasks = False
        self._show_all_upcoming = False
        self._page_shown: tuple[Gtk.Widget, datetime] | None = None  # the view and its first day
        self.countdowns = Countdowns(self.config, backend)
        self._show_all_tasks = False
        self._task_entry = Adw.EntryRow(title=_("New Task"), show_apply_button=True, use_underline=False)
        self._task_entry.connect("apply", lambda e: self.add_task(e.get_text()))
        self._task_entry.connect("entry-activated", lambda e: self.add_task(e.get_text()))
        self._task_entry.connect("changed", lambda *_args: self._update_task_preview())
        details = Gtk.Button(
            icon_name="view-more-symbolic",
            tooltip_text=_("Add Details…"),
            valign=Gtk.Align.CENTER,
            css_classes=["flat"],
        )
        details.connect("clicked", lambda _b: self._new_task_details())
        self._task_entry.add_suffix(details)
        # Escape leaves the field and forgets what was typed (before the window's
        # Escape, which clears the calendar's selection).
        keys = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", self._on_task_entry_key)
        self._task_entry.add_controller(keys)
        # Leaving the field (clicking or tabbing elsewhere) works like Escape. Its own
        # ⋮ and ✓ buttons are inside it, so using them doesn't count as leaving.
        focus = Gtk.EventControllerFocus()
        focus.connect("leave", lambda _c: GLib.idle_add(self._task_entry_left))
        self._task_entry.add_controller(focus)
        # Clicks on things that don't take focus (empty sidebar, labels) leave it too.
        clicks = Gtk.GestureClick(button=0, propagation_phase=Gtk.PropagationPhase.CAPTURE)
        clicks.connect("pressed", self._on_window_pressed)
        self.add_controller(clicks)
        self.tasks_list.append(self._task_entry)
        # While typing: what the new task will be ("Due: Tomorrow, 5:00 PM · To Do").
        self._task_preview_label = Gtk.Label(
            xalign=0,
            wrap=True,
            margin_start=12,
            margin_end=12,
            margin_top=6,
            margin_bottom=6,
            css_classes=["caption", "dim-label"],
        )
        self._task_preview = Gtk.ListBoxRow(
            child=self._task_preview_label, activatable=False, selectable=False, visible=False
        )
        self.tasks_list.append(self._task_preview)
        self._task_entry.update_relation(
            [Gtk.AccessibleRelation.DESCRIBED_BY],
            [Gtk.AccessibleList.new_from_list([self._task_preview_label])],
        )

        self._no_results = EmptyPage("din-no-results-symbolic", _("No Results"), "")
        self.no_results.set_child(self._no_results)
        for button in (self.menu_button, self.dock_menu_button):
            menu_style(button.get_popover())

        # Quick add: type "Lunch with Sam tomorrow 1pm" and press Enter.
        self.quick_add_popover.set_default_widget(self.quick_add_button)
        self.progress_stop.connect("clicked", lambda _b: self._stop_imports())
        # Attached to whichever New Event button is showing, and let go when it closes.
        self.quick_add_popover.connect("closed", lambda p: GLib.idle_add(self._release_quick_add))
        self.quick_add_popover.connect("show", lambda *_args: self._reset_quick_add())
        self.quick_add_suggestions.on_pick = self._pick_suggestion
        self.quick_add_entry.connect("changed", lambda *_args: self._update_quick_add())
        self.quick_add_entry.connect("activate", lambda *_args: self._quick_add())  # Enter
        self.quick_add_button.connect("clicked", lambda *_args: self._quick_add())
        self.quick_edit_button.connect("clicked", lambda *_args: self._quick_edit())

        shortcuts = Gtk.ShortcutController()
        for accel, action in EVENT_SHORTCUTS:
            shortcuts.add_shortcut(
                Gtk.Shortcut.new(Gtk.ShortcutTrigger.parse_string(accel), Gtk.NamedAction.new(action))
            )
        self.split_view.add_controller(shortcuts)
        self._install_actions()
        watch_dialogs(self)  # frees them once they're closed
        self._apply_compact()
        self._fill_view_toggles()  # now that the actions exist: Ctrl+4 only with the Year view

        mode = config["open-with"] or config["view"]
        if mode not in self._shown_views():
            mode = "month"
        self._opening = True  # a window that opens very narrow starts in the agenda
        self.connect("map", lambda *_args: GLib.idle_add(self._opened))
        # Remember whether the sidebar was open (not while it's an overlay).
        self.split_view.set_show_sidebar(config["sidebar"])
        self.split_view.connect("notify::show-sidebar", lambda *_args: self._remember_sidebar())
        self.stack.set_visible_child_name(mode)
        flags = GObject.BindingFlags.SYNC_CREATE | GObject.BindingFlags.BIDIRECTIONAL
        self.stack.bind_property("visible-child-name", self.view_toggles, "active-name", flags)
        self.stack.connect("notify::visible-child-name", self._on_view_changed)
        self._show_bottom_bar()
        self._calendar_list_state: list[tuple] = []  # what the sidebar's calendars show
        self._lists_until = datetime.max  # when the sidebar lists go out of date
        self.dock = Dock(self, self.dock_box)
        self.refresh()
        self._refresh_lists()
        self._welcome: Welcome | None = None
        if backend.asking:
            self._show_welcome()
        backend.connect("changed", self._on_backend_changed)
        self.weather.connect("changed", lambda *_args: self._on_weather())
        backend.connect(
            "calendars-changed",
            lambda *_args: (
                self._update_banner(),
                self._refresh_calendar_list(),
                self.dock.update(),
                self._quick_window and self._update_quick_add(),  # there may be a calendar to add to now
            ),
        )
        backend.connect("notify::busy", lambda *_args: self.spinner.set_visible(backend.busy))
        self._network = Gio.NetworkMonitor.get_default()
        self._network.connect("notify::network-available", lambda *_args: self._update_banner())
        self.spinner.set_visible(backend.busy)
        self._update_banner()
        self._refresh_calendar_list()
        self._refresh_clocks()
        GLib.timeout_add_seconds(60, self._tick)
        on_clock_change(self.refresh)  # times are written in the 12- or 24-hour style
        # The minute's tick may still be up to a minute away after waking the computer
        # or opening the window: catch up at once, so "today" is never a day behind.
        self.connect("notify::is-active", lambda *_args: self.is_active() and self._tick())

    # -- actions --------------------------------------------------------------------

    def _install_actions(self) -> None:
        simple = {
            "today": self.go_today,
            "previous": lambda: self.step(-1),
            "next": lambda: self.step(1),
            "jump": self.show_jump,
            "search": lambda: self.search_bar.set_search_mode(not self.search_bar.get_search_mode()),
            "new-event": self.new_event,
            "open": self.open_target,
            "edit": lambda: self._with_selected(self.edit_occurrence),
            "copy": self.copy,
            "cut": self.cut,
            "paste": lambda: self.paste(self.target),
            "duplicate": self.duplicate,
            "delete": self.delete_selection,
            "select-all": self.select_all,
            "select-none": self.select_none,
            "align-starts": lambda: self._line_up(align_starts, _("{n} events start together")),
            "same-length": lambda: self._line_up(same_length, _("{n} events made the same length")),
            "space-evenly": lambda: self._line_up(self._spaced, _("{n} events spaced evenly")),
            "undo": self.undo,
            "redo": self.redo,
            "print": self.print_checklist,
            "free-times": self.show_free_times,
            "countdowns": self.show_countdowns,
            "templates": self.show_templates,
            "recently-deleted": self.show_deleted,
            "close": self.close,
            "refresh": self.refresh_calendars,
            "show-all-calendars": lambda: self._show_calendars(lambda _cal: True),
            "toggle-sidebar": lambda: self.split_view.set_show_sidebar(
                not self.split_view.get_show_sidebar()
            ),
            "zoom-in": lambda: self._zoom(ZOOM_STEP),
            "zoom-out": lambda: self._zoom(1 / ZOOM_STEP),
            "zoom-reset": lambda: self._zoom(1 / self.hour_zoom),
        }
        for name, fn in simple.items():
            action = Gio.SimpleAction.new(name, None)
            action.connect("activate", lambda _a, _p, fn=fn: self._run_action(fn))
            self.add_action(action)
        move = Gio.SimpleAction.new("move-to-calendar", GLib.VariantType.new("s"))
        move.connect("activate", lambda _a, p: self.move_to_calendar(p.get_string()))
        self.add_action(move)
        for name in ("edit-calendar", "export-calendar", "remove-calendar", "show-only"):
            action = Gio.SimpleAction.new(name, GLib.VariantType.new("s"))
            action.connect("activate", lambda _a, p, n=name: self._calendar_action(n, p.get_string()))
            self.add_action(action)
        for name, *_rest in VIEWS:
            action = Gio.SimpleAction.new(f"view-{name}", None)
            action.connect("activate", lambda _a, _p, n=name: self.stack.set_visible_child_name(n))
            self.add_action(action)

    def _run_action(self, fn: Callable[[], None]) -> None:
        if fn != self.select_none:  # events moved with the arrow keys are saved first
            self._finish_nudge()
        fn()

    def _finish_nudge(self) -> None:
        if hasattr(view := self.view(), "finish_nudge"):
            view.finish_nudge()

    def _zoom(self, factor: float) -> None:
        view = self.view()
        if isinstance(view, TimeGridView):
            ease_by(view, factor, view.zoom)

    def set_hour_zoom(self, zoom: float) -> None:
        """Both the day and week view follow; the setting is saved once it stops changing."""
        self.hour_zoom = zoom
        for name in ("day", "week"):
            self.views[name]._redraw()
        if self._zoom_save:
            GLib.source_remove(self._zoom_save)

        def save():
            self._zoom_save = 0
            self.config["hour-zoom"] = self.hour_zoom
            return GLib.SOURCE_REMOVE

        self._zoom_save = GLib.timeout_add(500, save)

    def _update_actions(self) -> None:
        for name in ("zoom-in", "zoom-out", "zoom-reset"):
            self.lookup_action(name).set_enabled(self.mode in ("day", "week"))
        has = bool(self.selection)
        editable = has and any(not o.event.readonly for o in self.selection)
        for name in ("edit", "copy", "duplicate"):
            self.lookup_action(name).set_enabled(has)
        for name in ("cut", "delete"):
            self.lookup_action(name).set_enabled(editable)
        timed = sum(not o.is_banner and not o.event.readonly for o in self.selection)
        self.lookup_action("align-starts").set_enabled(timed > 1)
        self.lookup_action("same-length").set_enabled(timed > 1)
        self.lookup_action("space-evenly").set_enabled(timed > 2)
        self.update_selection_bar()
        self.lookup_action("paste").set_enabled(bool(self.clipboard))
        self.lookup_action("undo").set_enabled(bool(self.history.undo))
        self.lookup_action("redo").set_enabled(bool(self.history.redo))

    @property
    def selected(self) -> Occurrence | None:
        """The primary selection: the most recently selected event."""
        return self.selection[-1] if self.selection else None

    def _with_selected(self, fn) -> None:
        if self.selected:
            fn(self.selected)

    # -- settings -------------------------------------------------------------------

    def _apply_first_weekday(self) -> None:
        weekday = self.config["first-weekday"]
        set_first_weekday(None if weekday is None or weekday < 0 else weekday)

    def _apply_display_zone(self) -> None:
        """Show times in the zone chosen in Preferences (or the computer's), and say
        so under the header when it isn't the computer's."""
        zone = self.config["time-zone"] or None
        if (zone or ical.COMPUTER_TZID) != ical.local_tzid():
            ical.set_display_zone(zone)
            self.get_application().reminders.zone_changed()
        shown = bool(zone) and zone != ical.COMPUTER_TZID
        self.zone_label.set_visible(shown)
        if shown:
            self.zone_label.set_label(_("Times in {zone}").format(zone=ical.zone_label(zone)))

    def _apply_compact(self) -> None:
        (self.add_css_class if self.config["compact"] else self.remove_css_class)("taara-compact")

    def apply_settings(self) -> None:
        """Preferences changed: redraw everything with the new settings."""
        self._apply_display_zone()
        self.backend.set_sharing(self.config["share-with-gnome"])
        self._apply_first_weekday()
        set_time_format(self.config["time-format"])
        weather.set_unit(self.config["temperature-unit"])
        self._apply_compact()
        self._fill_view_toggles()
        self._update_view_titles()
        self._show_bottom_bar()
        self.refresh()
        self._refresh_lists()
        for name in ("day", "week"):
            self.views[name].header.queue_draw()
        self.dock.update()

    # -- navigation -------------------------------------------------------------

    @property
    def mode(self) -> str:
        return self.stack.get_visible_child_name()

    def view(self):
        return self.views[self.mode]

    def _on_view_changed(self, *_args):
        # Follow the focused day into the new view if it was on screen.
        if self._visible_range:
            start, end = self._visible_range
            if start.date() <= as_date(self.target) < end.date():
                self.current = as_date(self.target)
        self.config["view"] = self.mode
        self.refresh()
        self.view().grab_focus()

    def step(self, direction: int) -> None:
        self.go_to(self.view().next_anchor(direction))

    def go_today(self) -> None:
        self.go_to(date.today())
        if isinstance(view := self.view(), TimeGridView):
            view.show_now()

    def go_to(self, d: date) -> None:
        self.current = d
        self.target = d
        self.refresh()

    def open_day(self, d: date) -> None:
        self.target = d
        self.current = d
        if self.mode == "day":
            self.refresh()
        else:
            self.stack.set_visible_child_name("day")

    def show_jump(self) -> None:
        """Ctrl+G: a date, typed the way you'd say it or picked."""
        go_to_date_dialog(self.current, self._jump).present(self)

    def show_free_times(self) -> None:
        """When you're free on the next days, as text for a message."""

        def busy(start: datetime, end: datetime) -> list[tuple[datetime, datetime]]:
            # Your own calendars count even while they're hidden: that time is still taken.
            cals = [c for c in self.backend.calendars.values() if c.visible or not c.readonly]
            occs = self.backend.occurrences(start, end, cals)
            return [
                (o.start - timedelta(minutes=o.event.travel_minutes), o.end)
                for o in occs
                if not o.event.all_day and self.takes_time(o.event)
            ]

        def copy(text: str) -> None:
            self.get_clipboard().set(text)
            self.toast(_("Free times copied"))

        free_times_dialog(busy, workhours.of(self.config), copy).present(self)

    def _jump(self, day: date) -> None:
        self.go_to(day)
        self.view().grab_focus()

    def move_target(self, target: date | datetime) -> None:
        """Keyboard focus moved to another day or time slot."""
        self.target = target
        self.selection = []
        self._select_after_refresh = None
        start, end = self._visible_range
        if not start <= datetime.combine(as_date(target), time()) < end:
            self.current = as_date(target)
            self.refresh()
        else:
            view = self.view()
            view.set_selected(set())
            view.set_target(target)
            self._update_actions()
            self._refresh_day_list()
        if hasattr(self.view(), "reveal"):
            self.view().reveal(target)
        self._announce(self._describe_target())

    def cycle_selection(self, direction: int) -> None:
        """Space / Shift+Space: select the next or previous event on the focused day."""
        day = as_date(self.target)
        start = datetime.combine(day, time())
        occs = self.backend.occurrences(start, start + timedelta(days=1))
        if not occs:
            self._announce(_("No events on {day}").format(day=fmt_day(day)))
            return
        keys = [o.key for o in occs]
        current = keys.index(self.selected.key) if self.selected and self.selected.key in keys else -1
        index = (current + direction) % len(occs) if current >= 0 else (0 if direction > 0 else -1)
        occ = occs[index]
        self.select(occ, occ.start if not occ.is_banner and self.mode in ("day", "week") else day)
        cal = self.backend.calendar(occ.event.calendar)
        self._announce(describe_occurrence(occ, cal.name if cal else ""))

    def open_target(self) -> None:
        """Enter: open the selected event, or create one at the focused day or time."""
        if self.selected:
            self.edit_occurrence(self.selected)
        else:
            self.new_event()

    def _describe_target(self) -> str:
        target = self.target
        day = as_date(target)
        start = datetime.combine(day, time())
        count = len(self.backend.occurrences(start, start + timedelta(days=1)))
        events = count_label(count) if count else _("no events")
        day = fmt_day(target)
        if isinstance(target, datetime):
            day = fmt_date_time(day, target)
        return _("{day}, {events}").format(day=day, events=events)

    def _announce(self, message: str) -> None:
        widget = self.view()
        if isinstance(widget, TimeGridView):
            widget = widget.grid
        elif isinstance(widget, YearView):
            widget = widget.canvas
        if hasattr(widget, "announce"):  # GTK 4.14+
            widget.announce(message, Gtk.AccessibleAnnouncementPriority.MEDIUM)

    # -- display ------------------------------------------------------------------

    def _period_year(self) -> str:
        if self.mode == "year":
            return ""
        start, end = self._visible_range
        if self.mode == "month":
            return str(self.current.year)
        first, last = start.date(), (end - timedelta(days=1)).date()
        if self.narrow and first.year != last.year:
            return ""  # no room for both; the days say which it is
        return str(first.year) if first.year == last.year else f"{first.year} – {last.year}"

    def refresh(self) -> None:
        self._forget_event_texts()
        view = self.view()
        view.set_anchor(self.current)
        view.set_target(self.target)
        before = self._page_shown
        start, end = self._visible_range = view.visible_range()
        self._page_shown = (view, start)
        if before is not None and before[0] is not view:
            self.turner.switch()
        elif before is not None and before[1] != start and not isinstance(view, AgendaView):
            still = view.metrics().gutter if isinstance(view, TimeGridView) else 0
            self.turner.turn(1 if start > before[1] else -1, still)
        if isinstance(view, YearView):  # a year of days with events, not every occurrence in it
            view.set_busy_days(self.backend.busy_days(start.year))
            occs = []
        else:
            occs = self._with_drops(self.backend.occurrences(start, end), start, end)
        pending = self._select_after_refresh  # events just created, once they appear
        found = [o for o in occs if o.key in pending] if pending else []
        if found:
            self.selection = found
            self._select_after_refresh = None
        else:  # keep the selection, reflecting edits
            keys = {o.key for o in self.selection}
            self.selection = [o for o in occs if o.key in keys]
        banners = sum(o.is_banner for o in occs)  # they come first; then tasks, then by time
        at_time = self.config["tasks-at-time"] and isinstance(view, TimeGridView)
        marks = [] if isinstance(view, (YearView, AgendaView)) else self.task_marks(start, end, at_time)
        view.set_occurrences(occs[:banners] + marks + occs[banners:])
        view.set_selected({o.key for o in self.selection})

        # Repeating events for this year and its neighbors, worked out while idle.
        # Nearest first: the years on screen, then the next, then the one before.
        on_screen = range(start.year, (end - timedelta(microseconds=1)).year + 1)
        years = list(dict.fromkeys([*on_screen, on_screen[-1] + 1, on_screen[0] - 1]))
        self.backend.prefetch(years, busy_days=isinstance(view, YearView))

        period, year = view.period_title(), self._period_year()
        self.period_label.set_label(period)
        self.year_label.set_label(year)
        self.set_title(f"{period} {year} – Din".replace("  ", " "))
        self.calendar.select(self.current)
        self._update_actions()
        self._refresh_day_list()

    def task_marks(self, start: datetime, end: datetime, at_time: bool = False) -> list[TaskMark]:
        """Open tasks due between two times, for the views to show among the events.
        at_time: those with a due time go at that time (see TaskMark)."""
        if not self.config["show-tasks"]:
            return []
        return [
            TaskMark(t, at_time)
            for t in self.backend.tasks()
            if not t.done and t.due_date and start.date() <= t.due_date < end.date()
        ]

    def _refresh_lists(self) -> None:
        """Upcoming events, tasks and search results: they follow the calendars and
        the time of day, not the period on screen."""
        self._mark_calendar_days()
        self._sync_calendar_checks()
        self.dock.update()
        self._refresh_upcoming()
        self._refresh_countdowns()
        self._refresh_tasks()
        if self.search_bar.get_search_mode():
            self._update_search()

    def _update_banner(self) -> None:
        def banner(title: str, button: str = "", action: Callable[[], None] = lambda: None) -> None:
            self.banner.set_title(title)
            self.banner.set_button_label(button)
            self._banner_action = action
            self.banner.set_revealed(True)

        app = self.get_application()
        # Hiding a calendar that can't be loaded also puts the warning away.
        failed = [c for c in self.backend.calendars.values() if c.error and c.visible]
        signed_out = [
            a
            for a in self.accounts.all
            if (p := self.accounts.problems.get(a.id)) and p.kind == accounts.PASSWORD
        ]
        online = [c for c in self.backend.calendars.values() if c.backend_name not in LOCAL_BACKENDS]
        if failed:
            title = (
                _("“{name}” couldn’t be loaded").format(name=failed[0].name)
                if len(failed) == 1
                else ngettext(
                    "{n} calendar couldn’t be loaded", "{n} calendars couldn’t be loaded", len(failed)
                ).format(n=len(failed))
            )
            banner(title, _("_Manage Calendars"), lambda: app.activate_action("calendars"))
        elif signed_out:
            banner(
                _("“{name}” needs you to sign in again").format(name=signed_out[0].name),
                _("_Sign In"),
                lambda: self.sign_in_again(signed_out[0]),
            )
        elif self.accounts.all and self.config["work-offline"]:
            banner(_("You’re working offline, so changes sync later"), _("_Go Online"), self._go_online)
        elif online and not self._network.get_network_available():
            banner(_("You’re offline, so changes to online calendars sync later"))
        else:
            self.banner.set_revealed(False)

    def _refresh_upcoming(self) -> None:
        self.upcoming.remove_all()
        now = datetime.now()
        end = datetime.combine(date.today() + timedelta(days=UPCOMING_DAYS), time())
        occs = [o for o in self.backend.occurrences(now, end) if o.end > now]
        occs.sort(key=lambda o: (o.start.date(), not o.is_banner, o.start))
        # Update again when a listed event is over, or tomorrow ("Today" and due dates change).
        tomorrow = datetime.combine(date.today() + timedelta(days=1), time())
        occs = occs[:40]
        self._lists_until = min([o.end for o in occs] + [tomorrow])
        # A few at first, so tasks and world clocks stay in view.
        shown = occs if self._show_all_upcoming else occs[:SIDEBAR_ROWS]
        for occ in shown:
            self.upcoming.append(self._occurrence_row(occ, occ.start.date(), with_day=True))
        if len(occs) > SIDEBAR_ROWS:
            self.upcoming.append(self._more_row(len(occs) - len(shown), self._toggle_upcoming))
        self.upcoming.set_visible(bool(occs))
        self.upcoming_empty.set_visible(not occs)

    def _refresh_countdowns(self) -> None:
        self.countdowns_list.remove_all()
        occs = self.countdowns.shown(datetime.now())
        for occ in occs[:SIDEBAR_ROWS]:
            self.countdowns_list.append(sidebar_row(occ, date.today()))
        if len(occs) > SIDEBAR_ROWS:
            self.countdowns_list.append(self._more_row(len(occs) - SIDEBAR_ROWS, self.show_countdowns))
        self.countdowns_section.set_visible(bool(occs))

    def show_countdowns(self) -> None:
        CountdownsDialog(
            self.countdowns, self.backend, self._show_occurrence, self._refresh_countdowns
        ).present(self)

    def _count_down(self, key: tuple[str, str], on: bool) -> None:
        self.countdowns.set(key, on)
        self._refresh_countdowns()

    # -- templates ----------------------------------------------------------------

    def show_templates(self) -> None:
        TemplatesDialog(
            self.templates, self._calendar_choices(), self._save_templates, self._use_template
        ).present(self)

    def _save_templates(self) -> None:
        def saved(_result, error) -> None:
            if error is not None:
                print(f"Din: couldn’t save the templates: {error.message}", file=sys.stderr)
                self.toast(_("Couldn’t save the change"))

        self.backend.run(self.templates.save, saved)

    def _save_as_template(self, ev: Event, parent: Gtk.Widget) -> None:
        def save(template: Template) -> None:
            self.templates.put(template)
            self._save_templates()

        TemplateForm(
            Template.of(ev), self._calendar_choices(), self.templates.named, save, _("New Template")
        ).present(parent)

    def _use_template(self, template: Template) -> None:
        """The editor, with a new event made from it, on the day or time last clicked."""
        self._picked = None
        self.quick_add_entry.set_text(template.name)
        if ev := self._quick_event():
            self._edit_new(ev)

    def _more_row(self, hidden: int, toggle: Callable[[], None]) -> Adw.ActionRow:
        """ "Show 3 More", or "Show Less" when everything is shown."""
        label = (
            ngettext("Show {n} More", "Show {n} More", hidden).format(n=hidden) if hidden else _("Show Less")
        )
        return self._quiet_row(label, toggle)

    @staticmethod
    def _quiet_row(label: str, on_activated: Callable[[], None]) -> Adw.ActionRow:
        row = Adw.ActionRow(title=label, activatable=True, css_classes=["more-row"])
        row.connect("activated", lambda _r: on_activated())
        return row

    def _toggle_upcoming(self) -> None:
        self._show_all_upcoming = not self._show_all_upcoming
        self._refresh_upcoming()

    def _toggle_tasks(self) -> None:
        self._show_all_tasks = not self._show_all_tasks
        self._refresh_tasks()

    def _refresh_tasks(self) -> None:
        self.tasks_section.set_visible(bool(self.backend.task_lists))
        self._task_entry.set_sensitive(bool(self.backend.writable_task_lists()))
        while (row := self._task_preview.get_next_sibling()) is not None:
            self.tasks_list.remove(row)
        tasks = self.backend.tasks()
        finished = [t for t in tasks if t.done]
        open_tasks = [t for t in tasks if not t.done]
        shown = open_tasks if self._show_all_tasks else open_tasks[:SIDEBAR_ROWS]
        for task in shown + (finished if self._show_done_tasks else []):
            self.tasks_list.append(task_row(task, self.toggle_task, self.edit_task))
        if len(open_tasks) > SIDEBAR_ROWS:
            self.tasks_list.append(self._more_row(len(open_tasks) - len(shown), self._toggle_tasks))
        if finished:
            label = (
                _("Hide Finished Tasks")
                if self._show_done_tasks
                else ngettext("Show {n} Finished Task", "Show {n} Finished Tasks", len(finished)).format(
                    n=len(finished)
                )
            )
            self.tasks_list.append(self._quiet_row(label, self._toggle_done_tasks))

    def _toggle_done_tasks(self) -> None:
        self._show_done_tasks = not self._show_done_tasks
        self._refresh_tasks()

    def _show_occurrence(self, occ: Occurrence) -> None:
        """Go to an event and select it."""
        self.current = occ.start.date()
        self.target = occ.start if not occ.is_banner else occ.start.date()
        self.selection = [occ]
        self.refresh()
        if self.split_view.get_collapsed():
            self.split_view.set_show_sidebar(False)
        self.view().grab_focus()

    # -- sidebar: the calendars ----------------------------------------------------

    def _refresh_calendar_list(self) -> None:
        """CalendarList: each calendar's rounded check, filled with its color when shown,
        then its name; grouped by where it lives."""
        calendars = grouped_calendars(self.backend)
        state = [(g, c.uid, c.name, c.color, c.visible, c.error) for g, c in calendars]
        if state == self._calendar_list_state:
            return
        self._calendar_list_state = state
        self.calendar_list.remove_all()
        for group, cal in calendars:
            box = Gtk.Box(spacing=12)
            check = Gtk.CheckButton(
                active=cal.visible,
                valign=Gtk.Align.CENTER,
                can_focus=False,
                css_classes=["calendar-check", check_css_class(cal.color)],
            )
            check.update_property([Gtk.AccessibleProperty.LABEL], [cal.name])
            check.connect("toggled", self._on_calendar_check, cal)
            box.append(check)
            box.append(Gtk.Label(label=cal.name, xalign=0, hexpand=True, ellipsize=Pango.EllipsizeMode.END))
            if cal.error:
                box.append(Gtk.Image(icon_name="dialog-warning-symbolic", tooltip_text=cal.error))
            row = Gtk.ListBoxRow(child=box)
            row.update_property([Gtk.AccessibleProperty.LABEL], [cal.name])
            row.check, row.account, row.calendar = check, group, cal
            self.calendar_list.append(row)

    def _on_calendar_check(self, check: Gtk.CheckButton, cal: Calendar) -> None:
        if check.get_active() != cal.visible:  # not when _sync_calendar_checks set it
            self.backend.set_visible(cal, check.get_active())

    def _sync_calendar_checks(self) -> None:
        """Follow calendars shown or hidden elsewhere (the bottom bar, Preferences),
        without building the list again: that would take the keyboard's focus away."""
        for i in range(len(self._calendar_list_state)):
            row = self.calendar_list.get_row_at_index(i)
            row.check.set_active(row.calendar.visible)

    def _calendar_list_header(self, row, before) -> None:
        if before is not None and before.account == row.account:
            row.set_header(None)
            return
        row.set_header(
            Gtk.Label(
                label=row.account,
                xalign=0,
                ellipsize=Pango.EllipsizeMode.END,
                css_classes=["sidebar-section"],
                margin_top=0 if before is None else 14,
            )
        )

    def _calendar_menu(self, x: float, y: float) -> None:
        """Right-click (or long press) on a calendar: show only it, change it, then remove it."""
        row = self.calendar_list.get_row_at_y(int(y))
        if row is None or not hasattr(row, "calendar"):
            return
        cal = row.calendar
        menu, first, last = Gio.Menu(), Gio.Menu(), Gio.Menu()
        only = [c.uid for c in self.backend.calendars.values() if c.visible] == [cal.uid]
        for item in (
            menu_item(_("_Show All Calendars"), "win.show-all-calendars", "view-reveal-symbolic")
            if only
            else menu_item(_("_Show Only This"), "win.show-only", "view-reveal-symbolic", cal.uid),
            menu_item(_("_Edit Calendar…"), "win.edit-calendar", "document-edit-symbolic", cal.uid),
            menu_item(_("Sync _Now"), "win.refresh", "view-refresh-symbolic", accel="<Control>r"),
            menu_item(_("E_xport…"), "win.export-calendar", "folder-upload-symbolic", cal.uid),
        ):
            first.append_item(item)
        menu.append_section(None, first)
        if can_remove(cal):
            last.append_item(
                menu_item(_("_Remove Calendar…"), "win.remove-calendar", "user-trash-symbolic", cal.uid)
            )
            menu.append_section(None, last)
        _ok, at = self.calendar_list.compute_point(row, Graphene.Point().init(x, y))
        popup_menu(menu, row, at.x, at.y)

    def _on_calendar_list_key(self, _controller, keyval, _code, state) -> bool:
        """The Menu key or Shift+F10 on a calendar opens its menu, as a right-click does."""
        if keyval == Gdk.KEY_Menu or (keyval == Gdk.KEY_F10 and state & Gdk.ModifierType.SHIFT_MASK):
            row = self.calendar_list.get_focus_child()
            if row is not None:
                ok, bounds = row.compute_bounds(self.calendar_list)
                if ok:
                    self._calendar_menu(24, bounds.get_y() + bounds.get_height() / 2)
                    return True
        return False

    def _calendar_action(self, name: str, uid: str) -> None:
        cal = self.backend.calendar(uid)
        if cal is None:
            return
        if name == "edit-calendar":
            edit_calendar_dialog(self.backend, self, cal)
        elif name == "export-calendar":
            export_calendars(self.backend, self, [cal], cal.name, self.toast)
        elif name == "remove-calendar":
            confirm_remove(self.backend, self, cal, self.toast)
        elif name == "show-only":
            self._show_calendars(lambda c: c.uid == uid)

    def _show_calendars(self, shown: Callable[[Calendar], bool]) -> None:
        for cal in list(self.backend.calendars.values()):
            if cal.visible != shown(cal):
                self.backend.set_visible(cal, not cal.visible)

    def _on_calendar_row_activated(self, _list, row) -> None:
        row.check.set_active(not row.check.get_active())

    # -- narrow windows ---------------------------------------------------------------

    def _on_breakpoint(self) -> None:
        current = self.get_current_breakpoint()
        tiny = current in (self.tiny_breakpoint, self.tiny_short_breakpoint)
        narrow = tiny or current in (self.narrow_breakpoint, self.narrow_short_breakpoint)
        self._show_bottom_bar()
        if tiny and self._opening:
            self.stack.set_visible_child_name("agenda")  # the best view on a very narrow window
        if narrow != self.narrow:
            (self.toasts.add_css_class if narrow else self.toasts.remove_css_class)("above-tabs")
            self.narrow = narrow  # month dots with the day's events underneath; 3-day week
            self._update_view_titles()
            self.update_selection_bar()
            self.views["month"].queue_draw()
            self.views["week"]._redraw()
            self.refresh()

    def _show_bottom_bar(self) -> None:
        """Unless it's turned off in Preferences, or a short or very narrow window has no
        room for it. (Not breakpoint setters: those would forget the setting.)"""
        no_room = (
            self.short_breakpoint,
            self.narrow_short_breakpoint,
            self.tiny_breakpoint,
            self.tiny_short_breakpoint,
        )
        shown = self.config["footbar"] and self.get_current_breakpoint() not in no_room
        self.calendar_bar.set_visible(shown)
        (self.toasts.add_css_class if shown else self.toasts.remove_css_class)("above-bar")

    def _opened(self) -> bool:
        self._opening = False
        return GLib.SOURCE_REMOVE

    def _remember_sidebar(self) -> None:
        if not self.split_view.get_collapsed():
            self.config["sidebar"] = self.split_view.get_show_sidebar()

    # -- the views ----------------------------------------------------------------------

    def _shown_views(self) -> list[str]:
        """The views in the toggles: Year only when turned on in Preferences."""
        return [name for name, *_rest in VIEWS if name != "year" or self.config["show-year-view"]]

    def _fill_view_toggles(self) -> None:
        shown = self._shown_views()
        mode = self.mode if self.mode in shown else "month"
        if [t.get_name() for t in _toggles(self.view_toggles)] != shown:
            # Emptying the group clears its choice, which the binding would pass on to
            # the views: put back the view that was showing afterwards.
            self.view_toggles.remove_all()
            for name in shown:
                self.view_toggles.add(Adw.Toggle(name=name, label=self.views[name].page_title()))
        self.stack.get_page(self.views["year"]).set_visible("year" in shown)
        self.stack.set_visible_child_name(mode)
        self.view_toggles.set_active_name(mode)
        if action := self.lookup_action("view-year"):
            action.set_enabled("year" in shown)

    def _update_view_titles(self) -> None:
        """ "Week" becomes "3 Days" on narrow windows, or with the Week View setting."""
        for name, *_rest in VIEWS:
            title = self.views[name].page_title()
            self.stack.get_page(self.views[name]).set_title(title)
            if toggle := self.view_toggles.get_toggle_by_name(name):
                toggle.set_label(title)

    def _refresh_day_list(self) -> None:
        """Narrow month view: dots in the grid, and the focused day's events listed here."""
        shown = self.narrow and self.mode == "month"
        self.day_list_scroller.set_visible(shown)
        if not shown:
            return
        day = as_date(self.target)
        start = datetime.combine(day, time())
        self.day_list_title.set_label(fmt_day(day))
        self.day_list.remove_all()
        occs = self.backend.occurrences(start, start + timedelta(days=1))
        marks = self.task_marks(start, start + timedelta(days=1))
        for mark in marks:
            self.day_list.append(task_row(mark.task, self.toggle_task, self.edit_task, show_due=False))
        for occ in occs:
            self.day_list.append(self._occurrence_row(occ, day, bar=True))
        if not occs and not marks:
            self.day_list.append(
                Adw.ActionRow(title=_("No Events"), activatable=False, css_classes=["dim-label"])
            )

    def _occurrence_row(
        self, occ: Occurrence, day: date, *, with_day: bool = False, bar: bool = False
    ) -> Adw.ActionRow:
        if occ.is_banner:
            when = _("All day")
        elif occ.start.date() == day:
            when = fmt_time_range(occ.start, occ.end)
        else:
            when = _("Until {time}").format(time=fmt_time(occ.end))
        if with_day:  # "Today, 4:00 – 4:30 PM"
            shown = relative_day(max(day, date.today()))
            when = pgettext("day and time", "{day}, {time}").format(
                day=shown, time=when.lower() if occ.is_banner else when
            )
        row = Adw.ActionRow(
            title=occ.event.title, subtitle=when, activatable=True, use_markup=False, title_lines=1
        )
        if bar:
            row.add_prefix(
                Gtk.Box(valign=Gtk.Align.CENTER, css_classes=["event-bar", color_css_class(occ.color)])
            )
        else:
            row.add_prefix(event_dot(occ.color))
        row.occurrence = occ
        return row

    def _on_day_row_activated(self, _list, row) -> None:
        if hasattr(row, "occurrence"):
            self.select(row.occurrence, as_date(self.target))
            self.show_event(row.occurrence, row, None, Gtk.PositionType.BOTTOM)

    def show_day_events(self, widget: Gtk.Widget, day: date, rect: tuple) -> None:
        """ "+N more" in the month view: a popover with all of that day's events."""
        start = datetime.combine(day, time())
        listbox = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, css_classes=["day-events"])
        end = start + timedelta(days=1)
        for mark in self.task_marks(start, end):
            listbox.append(task_row(mark.task, self.toggle_task, self.edit_task, show_due=False))
        for occ in self.backend.occurrences(start, end):
            listbox.append(self._occurrence_row(occ, day, bar=True))
        scroller = Gtk.ScrolledWindow(
            child=listbox,
            hscrollbar_policy=Gtk.PolicyType.NEVER,
            propagate_natural_height=True,
            max_content_height=360,
            width_request=280,
        )
        title = Gtk.Label(label=fmt_day(day), xalign=0, hexpand=True, css_classes=["strong"])
        content = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL,
            spacing=8,
        )
        close = Gtk.Button(
            icon_name="window-close-symbolic", tooltip_text=_("Close"), css_classes=["flat", "circular"]
        )
        head = Gtk.Box()
        head.append(title)
        head.append(close)
        content.append(head)
        content.append(scroller)
        popover = Gtk.Popover(child=content, css_classes=["event-popover"], has_arrow=False)
        close.connect("clicked", lambda _b: popover.popdown())

        def activated(_list, row):
            popover.popdown()
            if not hasattr(row, "occurrence"):
                return  # a task: its row opens it
            self.select(row.occurrence, day)
            self.edit_occurrence(row.occurrence)

        listbox.connect("row-activated", activated)
        popup_at(popover, widget, rectangle(*rect))

    def place_warning(self, occ: Occurrence) -> str | None:
        """ "Closed at 9:00 PM"… if the event's place won't be open then (as far as known).
        Asked for every event in every frame: remembered until the next refresh (which
        also comes when a place's opening hours arrive) or the minute's tick."""
        try:
            return self._warnings[occ.key]
        except KeyError:
            warning = self._warnings[occ.key] = self.place_checker.warning(occ)
            return warning

    def spoken_event(self, occ: Occurrence) -> str:
        """How a screen reader reads an event, with the warning about its place
        (remembered like the warnings: the views ask for it in every frame)."""
        try:
            return self._spoken[occ.key]
        except KeyError:
            pass
        warning = self.place_warning(occ)
        cal = self.backend.calendar(occ.event.calendar)
        spoken = spoken_event(occ, cal.name if cal else "")
        text = _("{event}. {warning}").format(event=spoken, warning=warning) if warning else spoken
        self._spoken[occ.key] = text
        return text

    def _forget_event_texts(self) -> None:
        self._warnings, self._spoken = {}, {}

    def _on_weather(self) -> None:
        for name in ("day", "week"):
            self.views[name]._redraw()
        self.views["month"].queue_draw()
        self.dock.update()

    def show_sidebar_section(self, section: str) -> None:
        """Open the sidebar at the tasks or the world clocks."""
        self.split_view.set_show_sidebar(True)
        if section == "tasks":
            self._task_entry.grab_focus()
        elif row := self.clocks_list.get_row_at_index(0):
            row.grab_focus()

    def _on_upcoming_activated(self, _list, row) -> None:
        if hasattr(row, "occurrence"):
            self._show_occurrence(row.occurrence)

    def _mark_calendar_days(self) -> None:
        """Events or the date changed: the sidebar month's dots and today follow."""
        self.calendar.rebuild()

    def _days_with_events(self, first: date, last: date) -> set[date]:
        """The days from first up to last that have events (the sidebar month's dots)."""
        days = set()
        for year in range(first.year, last.year + 1):  # cached per year (see busy_days)
            days.update(d for d in self.backend.busy_days(year) if first <= d < last)
        return days

    def _on_calendar_day(self, day: date) -> None:
        self.go_to(day)
        if self.split_view.get_collapsed():
            self.split_view.set_show_sidebar(False)

    def _tick(self) -> bool:
        self._forget_event_texts()  # "closed in an hour" and the like change with time
        self.view().tick()
        self._refresh_clocks()
        self.dock.update()
        if datetime.now() >= self._lists_until:
            self._refresh_lists()
        return GLib.SOURCE_CONTINUE

    # -- world clocks -----------------------------------------------------------

    def _refresh_clocks(self) -> None:
        self.clocks_list.remove_all()
        for tzid in self.config["world-clocks"]:
            time_text, detail = worldclock.describe(tzid)
            city = worldclock.city_name(tzid)
            line = Gtk.Box(spacing=12)
            line.append(Gtk.Label(label=city, xalign=0, hexpand=True, ellipsize=Pango.EllipsizeMode.END))
            line.append(Gtk.Label(label=time_text, css_classes=["numeric"]))
            line.append(Gtk.Label(label=worldclock.ahead(tzid), css_classes=["caption", "dimmed"]))
            remove = Gtk.Button(
                icon_name="list-remove-symbolic",
                halign=Gtk.Align.END,
                valign=Gtk.Align.CENTER,
                tooltip_text=_("Remove Clock"),
                css_classes=["flat", "circular"],
            )
            remove.connect("clicked", lambda _b, z=tzid: self._remove_clock(z))
            # Over the row's end, only while it's pointed at or focused (style.css).
            overlay = Gtk.Overlay(child=line)
            overlay.add_overlay(remove)
            row = Gtk.ListBoxRow(child=overlay, activatable=False, css_classes=["clock-row"])
            row.set_tooltip_text(detail)
            row.update_property([Gtk.AccessibleProperty.LABEL], [f"{city}, {time_text}, {detail}"])
            self.clocks_list.append(row)
        self.clocks_list.append(add_row(_("_Add World Clock…"), "list-add-symbolic", self._ask_clock))

    def _remove_clock(self, tzid: str) -> None:
        self.config["world-clocks"] = [z for z in self.config["world-clocks"] if z != tzid]
        self._refresh_clocks()

    def _ask_clock(self) -> None:
        zones = [z for z in ical.all_tzids() if z not in self.config["world-clocks"]]
        row = Adw.ComboRow(
            title=_("_City or Time Zone"),
            use_underline=True,
            enable_search=True,
            model=Gtk.StringList.new([ical.zone_label(z) for z in zones]),
            expression=Gtk.PropertyExpression.new(Gtk.StringObject, None, "string"),
        )

        def add():
            self.config["world-clocks"] = self.config["world-clocks"] + [zones[row.get_selected()]]
            self._refresh_clocks()

        FormDialog(
            _("Add World Clock"),
            _("Search for a city in the time zone you want."),
            [row],
            _("_Add"),
            add,
        ).present(self)

    # -- search -------------------------------------------------------------------

    def _update_search(self) -> None:
        if self._more_results:
            GLib.source_remove(self._more_results)
            self._more_results = 0
        text = self.search_entry.get_text().strip()
        open_ = self.search_bar.get_search_mode()
        if not (open_ and text):
            self._remember_search()
        recent = self.config["recent-searches"] if open_ and not text else []
        searching = open_ and bool(text or recent)
        self.content_stack.set_visible_child_name("search" if searching else "calendar")
        # The same search again (a calendar changed): as many rows as there are now, or
        # the list would jump under someone who scrolled down.
        rows = self.search_results.observe_children().get_n_items() if text == self._results_text else 0
        self._results_text = text
        self.search_results.remove_all()
        if not searching:
            return
        if recent:
            self._show_recent_searches(recent)
            return
        results = self.backend.search(text, datetime.now())
        self._add_results(results, max(rows, FIRST_RESULTS))
        self.search_stack.set_visible_child_name("results" if results else "empty")
        # Deleting letters one by one isn't searching for what's left of the word.
        if not self._searched.startswith(text):
            self._searched = text if results else ""
        if not results:
            guess = self.backend.suggest(text)
            quoted = _("Nothing matches “{text}”.").format(text=text)
            self._no_results.set_text(
                _("{nothing} Did you mean this?").format(nothing=quoted)
                if guess
                else _("{nothing} Try a different search.").format(nothing=quoted)
            )
            self._no_results.set_button(
                _("Search for “{text}”").format(text=guess) if guess else None,
                lambda: self.search_entry.set_text(guess),
            )

    def _add_results(self, results: list[Occurrence], at_once: int) -> None:
        """Rows for the first ones now, and for the rest a few at a time while idle."""
        for occ in results[:at_once]:
            self.search_results.append(self._result_row(occ))
        rest = results[at_once:]

        def more() -> bool:
            for occ in rest[:RESULTS_STEP]:
                self.search_results.append(self._result_row(occ))
            del rest[:RESULTS_STEP]
            if rest:
                return GLib.SOURCE_CONTINUE
            self._more_results = 0
            return GLib.SOURCE_REMOVE

        if rest:
            self._more_results = GLib.idle_add(more)

    def _result_row(self, occ: Occurrence) -> Adw.ActionRow:
        cal = self.backend.calendar(occ.event.calendar)
        when = occ.start.strftime(date_format(N_("%a, %b %-d, %Y")))
        if not occ.is_banner:
            when = fmt_date_time(when, occ.start)
        parts = [when] + ([occ.event.location] if occ.event.location else [])
        row = Adw.ActionRow(
            title=occ.event.title,
            subtitle=" · ".join(parts),
            use_markup=False,
            activatable=True,
            tooltip_text=cal.name if cal else None,
            css_classes=["result"],
        )
        row.add_prefix(event_dot(occ.color))
        row.add_suffix(Gtk.Label(label=how_far(occ), css_classes=["dimmed", "caption"]))
        row.occurrence = occ
        return row

    def _remember_search(self) -> None:
        """What was typed last and found something, once the search is over."""
        text, self._searched = self._searched, ""
        if text:
            others = [t for t in self.config["recent-searches"] if t.casefold() != text.casefold()]
            self.config["recent-searches"] = [text, *others][:RECENT_SEARCHES]

    def _show_recent_searches(self, recent: list[str]) -> None:
        self.recent_searches.remove_all()
        for text in recent:
            row = Adw.ActionRow(title=text, use_markup=False, activatable=True)
            row.add_prefix(Gtk.Image(icon_name="din-clock-symbolic"))
            row.connect("activated", lambda _r, t=text: self._search_for(t))
            self.recent_searches.append(row)
        clear = add_row(_("Clear Recent Searches"), "window-close-symbolic", self._clear_recent_searches)
        self.recent_searches.append(clear)
        self.search_stack.set_visible_child_name("recent")

    def _search_for(self, text: str) -> None:
        self.search_entry.set_text(text)
        self.search_entry.set_position(-1)
        self.search_entry.grab_focus()

    def _clear_recent_searches(self) -> None:
        self.config["recent-searches"] = []
        self._update_search()
        self.search_entry.grab_focus()

    def _on_result_activated(self, _list, row) -> None:
        self.search_bar.set_search_mode(False)
        self._show_occurrence(row.occurrence)

    # -- selection (called by the views) ------------------------------------------

    def select(self, occ: Occurrence | None, target, mode: str = "replace") -> None:
        """mode: "replace", "extend" (Ctrl/Shift+click toggles occ), or "context"
        (right-click: keep the selection if occ is already part of it)."""
        if isinstance(occ, TaskMark):  # not an event: nothing for events applies to it
            occ, mode = None, "replace"
        self._select_after_refresh = None  # an explicit choice replaces a pending one
        keys = [o.key for o in self.selection]
        if mode == "extend" and occ is not None:
            if occ.key in keys:
                self.selection = [o for o in self.selection if o.key != occ.key]
            else:
                self.selection = self.selection + [occ]
        elif mode == "extend" or (mode == "context" and occ is not None and occ.key in keys):
            pass  # Ctrl+click on an empty place keeps what's selected
        else:
            self.selection = [occ] if occ else []
        if target is not None:
            self.target = target
        view = self.view()
        view.set_selected({o.key for o in self.selection})
        view.set_target(self.target)
        self._update_actions()
        self._refresh_day_list()
        if len(self.selection) > 1:
            self.announce_selection()

    def select_none(self) -> None:
        """Escape: stops a drag, or clears the selection."""
        if not (hasattr(view := self.view(), "cancel_drag") and view.cancel_drag()):
            self.select(None, None)

    def select_many(self, occs: list[Occurrence]) -> None:
        self._select_after_refresh = None
        self.selection = occs
        self.view().set_selected({o.key for o in occs})
        self._update_actions()

    def update_selection_bar(self) -> None:
        """While several events are selected (or one, picked up with a finger), but out of
        the way while they're dragged."""
        view = self.view()
        dragging = hasattr(view, "dragging") and view.dragging
        self.selection_bar.update(0 if dragging else len(self.selection), self.narrow, self.touched)
        shown = self.selection_bar.get_visible()
        (self.toasts.add_css_class if shown else self.toasts.remove_css_class)("above-selection")

    def announce_selection(self) -> None:
        n = len(self.selection)
        self._announce(ngettext("{n} event selected", "{n} events selected", n).format(n=n))

    def select_all(self) -> None:
        self.select_many(self.backend.occurrences(*self._visible_range))
        self.announce_selection()

    def show_context_menu(self, widget: Gtk.Widget, x: float, y: float) -> None:
        """Taara's context menu order (design/taara/components/ContextMenu.md): do it
        now, then change, then remove on its own; shortcuts shown where there are some."""

        def section(*items):
            part = Gio.Menu()
            for item in items:
                part.append_item(menu_item(*item))
            menu.append_section(None, part)

        menu, parts = Gio.Menu(), {}
        if self.selection:
            n = len(self.selection)
            now = []
            if n == 1:
                readonly = self.selected.event.readonly
                label = _("_Open") if readonly else _("_Edit…")
                now.append((label, "win.edit", "document-edit-symbolic", None, "Return"))
                if meeting := find_meeting(self.selected.event):
                    now.insert(0, (_("_Join Meeting"), "app.join", "camera-video-symbolic", meeting.url))
            section(
                *now,
                (
                    _("D_uplicate") if n > 1 else _("D_uplicate…"),
                    "win.duplicate",
                    "edit-copy-symbolic",
                    None,
                    "<Control>d",
                ),
                (_("_Copy"), "win.copy", "edit-paste-symbolic", None, "<Control>c"),
                (_("Cu_t"), "win.cut", "edit-cut-symbolic", None, "<Control>x"),
            )
            if n > 1:
                section(*((_(label), action, icon) for icon, label, action in ALIGN))
            editable = [o for o in self.selection if not o.event.readonly]
            current = {o.event.calendar for o in editable}
            targets = [c for c in self.backend.writable_calendars() if {c.uid} != current]
            if editable and targets:
                move = Gio.Menu()
                if len(targets) <= MENU_CALENDARS:  # right there, in their colors
                    item = Gio.MenuItem.new(None, None)
                    item.set_attribute_value("custom", GLib.Variant.new_string("calendars"))
                    move.append_item(item)
                    parts["calendars"] = calendar_choices(targets)
                else:
                    choices = Gio.Menu()
                    for cal in targets:
                        item = Gio.MenuItem.new(cal.name.replace("_", "__"), None)
                        item.set_action_and_target_value(
                            "win.move-to-calendar", GLib.Variant.new_string(cal.uid)
                        )
                        choices.append_item(item)
                    move.append_submenu(_("_Move to Calendar"), choices)
                menu.append_section(None, move)
            if editable:
                label = (
                    _("_Delete Event")
                    if n == 1
                    else ngettext("_Delete {n} Event", "_Delete {n} Events", n).format(n=n)
                )
                section((label, "win.delete", "user-trash-symbolic", None, "Delete"))
        else:
            section(
                (_("_New Event…"), "win.new-event", "list-add-symbolic", None, "<Control>n"),
                (_("_Paste"), "win.paste", "edit-paste-symbolic", None, "<Control>v"),
            )
        popup_menu(menu, widget, x, y, parts)

    # -- writing ------------------------------------------------------------------

    def _write(
        self,
        ops: list,
        label: str,
        snapshots,
        on_success=None,
        failure: str | None = None,
        drops: list[Drop] = (),
        on_failure=None,
        calendars: list[str] = (),
        keeps: list[Callable[[], Deleted]] = (),
        toggles: Collection[str] = (),
    ) -> None:
        """Run backend operations off the UI thread, in order; record undo on success.

        label: names the change in the history. snapshots: what to restore on
        undo, or a function of the ops' results. failure: the toast if it fails,
        and on_failure is called then. drops: dragged events shown in place until
        this write is saved. calendars: the ones changed, when there are several ops,
        so each file is written once. keeps: one for each op, if they delete: what to
        keep in Recently Deleted (see Backend.plan_keep). toggles: the entries there that
        this change brings back.
        """
        batch = self.backend.batch(calendars)

        kept: list[Deleted] = []
        gone: list[Deleted] = []  # kept, and really deleted

        def run_all():
            if keeps:  # before anything is deleted
                kept.extend(keep() for keep in keeps)
                self.trash.add(kept)
                self.trash.save()
            results = []
            with batch:
                for i, op in enumerate(ops):
                    results.append(op())
                    gone.extend(kept[i : i + 1])
            return results

        def done(results, error):
            if error is not None:
                if kept:  # one of Din's own files changes as a whole, or not at all
                    left = [
                        e
                        for e in kept
                        if e not in gone or isinstance(self.backend.calendar(e.calendar), LocalCalendar)
                    ]
                    self.trash.drop({e.id for e in left})
                    self._save_trash()
                print(f"Din: {label} failed: {error.message}", file=sys.stderr)
                self.toast(failure or _("Couldn’t save the change"))
                if on_failure:
                    on_failure()
                self._forget_drops(drops)
                self.refresh()
                return
            self._saved_drops(drops)
            snaps = snapshots(results) if callable(snapshots) else snapshots
            if toggles:
                self.trash.toggle(toggles)
                self._save_trash()
            self.history.record(label, snaps, [*(e.id for e in kept), *toggles])
            if on_success:
                on_success(results)
            self._update_actions()

        self.backend.run(run_all, done)

    def _default_duration(self) -> timedelta:
        return timedelta(minutes=self.config["default-duration"])

    def default_calendar(self) -> str | None:
        writable = self.backend.writable_calendars()
        uids = [c.uid for c in writable]
        for preferred in (self.config["new-event-calendar"], self.config["default-calendar"]):
            if preferred in uids:
                return preferred
        return uids[0] if uids else None

    def _calendar_choices(self) -> list[CalendarChoice]:
        # Name online calendars with their account (“Work · Google”); local ones by name.
        return [
            CalendarChoice(
                c.uid,
                f"{c.name} · {c.account}" if c.account and c.backend_name != "local" else c.name,
                c.color,
            )
            for c in self.backend.writable_calendars()
        ]

    def _overlaps_for(self, uid: str | None):
        """For the editor: titles of other timed events between two times."""

        def overlaps(start: datetime, end: datetime) -> list[str]:
            return [
                o.event.title
                for o in self.backend.occurrences(start, end)
                if not o.is_banner
                and o.event.uid != uid
                and o.start < end
                and o.end > start
                and self.takes_time(o.event)
            ]

        return overlaps

    def my_email(self, calendar_uid: str | None) -> str | None:
        """Your address in a calendar's account (for invitations), if it has one."""
        cal = self.backend.calendar(calendar_uid)
        return (cal.email or None) if cal else None

    def look(self, occ: Occurrence) -> str:
        """How it's drawn, other than filled: "declined" (an invitation you said no to),
        "maybe" (it, or you, may not come) or "free" (it takes none of your time)."""
        ev, reply = occ.event, occ.event.my_reply(self.my_email(occ.event.calendar))
        if reply == Reply.NO:
            return "declined"
        if ev.tentative or reply == Reply.MAYBE:
            return "maybe"
        # All-day events are free as a rule: a holiday, a birthday.
        return "" if ev.busy or occ.is_banner else "free"

    def takes_time(self, ev: Event) -> bool:
        """Does it block your time? Not when shown as free, or an invitation you declined."""
        return ev.busy and ev.my_reply(self.my_email(ev.calendar)) != Reply.NO

    def _editor(
        self, draft: Event, heading: str, on_save, on_delete=None, new=False, on_count_down=None
    ) -> None:
        cal = self.backend.calendar(draft.calendar)
        EventEditor(
            draft,
            heading=heading,
            calendars=self._calendar_choices(),
            on_save=on_save,
            on_delete=on_delete,
            calendar_color=cal.color if cal else None,
            new=new,
            overlaps=self._overlaps_for(draft.uid),
            online=self.config.online,
            near=places.home(self.config),
            me=self.my_email,
            on_count_down=on_count_down,
            on_template=self._save_as_template,
        ).present(self)

    def new_event(self) -> None:
        """Ctrl+N, Enter, the + button: the quick add popover, under whichever
        New Event button shows (the sidebar's, or the header's when it's hidden)."""
        if self._quick_window is not None:  # it has the form
            self._quick_window.present()
            return
        button = (
            self.new_event_end_button if self.new_event_end_button.get_mapped() else self.new_event_button
        )
        if not button.get_mapped():
            self.split_view.set_show_sidebar(True)
            button = self.new_event_button
        popover = self.quick_add_popover
        if popover.get_parent() is not button:
            if popover.get_parent() is not None:
                popover.unparent()
            popover.set_parent(button)
        popover.popup()

    def _release_quick_add(self) -> bool:
        popover = self.quick_add_popover
        if popover.get_parent() is not None and not popover.get_visible():
            popover.unparent()
        return GLib.SOURCE_REMOVE

    # -- quick add -------------------------------------------------------------------

    def quick_add_alone(self, on_closed: Callable[[], None]) -> None:
        """Quick add in a small window, without this one: for a shortcut from any app.
        The form moves there from its popover, and back when it closes."""
        if self._quick_window is not None:
            self._quick_window.present()
            return
        popover = self.quick_add_popover
        popover.popdown()
        form = popover.get_child()
        popover.set_child(None)

        def pick_kind(kind: str) -> None:
            self.config["quick-add-kind"] = kind
            self._update_quick_add()
            self.quick_add_entry.grab_focus()

        def closed(window: QuickAddWindow) -> bool:
            popover.set_child(window.give_back())
            popover.set_default_widget(self.quick_add_button)
            self._quick_window = None
            self._reset_quick_add()
            on_closed()
            return False

        self._quick_window = QuickAddWindow(
            self.get_application(),
            form,
            self.quick_add_button,
            self.config["quick-add-kind"],
            pick_kind,
            lambda: self._quick_add(more=True),
        )
        self._quick_window.connect("close-request", closed)
        self._reset_quick_add()
        self._quick_window.present()

    @property
    def _quick_is_task(self) -> bool:
        return (
            self._quick_window is not None
            and self.config["quick-add-kind"] == "task"
            and bool(self.backend.writable_task_lists())
        )

    def _close_quick_add(self) -> None:
        if self._quick_window is not None:
            self._quick_window.close()
        else:
            self.quick_add_popover.popdown()

    def _quick_parse(self) -> tuple[QuickEvent, Template | None]:
        """What the text means, and the template (or event used before) it names."""
        target = self.target if self._quick_window is None else date.today()

        def parse(text: str, length: timedelta | None) -> QuickEvent:
            return quick_parse(
                text,
                datetime.now(),
                default_duration=length or self._default_duration(),
                month_first=month_first(),
                default_day=as_date(target),
                default_time=target.time() if isinstance(target, datetime) else None,
            )

        known = [*self.templates.all, *([self._picked] if self._picked else [])]
        return understand(self.quick_add_entry.get_text(), known, parse)

    def _quick_calendar(self, template: Template | None) -> str | None:
        cal = self.backend.calendar(template.calendar) if template else None
        return cal.uid if cal and not cal.readonly else self.default_calendar()

    def _suggest(self, quick: QuickEvent, template: Template | None) -> None:
        """Templates and events used before that begin like what's typed; with nothing
        typed yet, the first templates."""
        typed = "" if template else quick.title
        templates = [] if template else [t for t in self.templates.all if starts_like(t.name, typed)]
        before = self.backend.used_before(typed) if len(typed) >= 2 else []
        names = {t.name.casefold() for t in templates}
        self.quick_add_suggestions.show_these(
            templates[:3],
            [ev for ev in before if ev.title.casefold() not in names],
            self.backend.calendar,
        )

    def _pick_suggestion(self, template: Template) -> None:
        self._picked = None if self.templates.named(template.name) else template
        quick, _template = self._quick_parse()
        self.quick_add_entry.set_text(with_name(self.quick_add_entry.get_text(), quick, template.name))
        self.quick_add_entry.grab_focus_without_selecting()
        self.quick_add_entry.set_position(-1)

    def _reset_quick_add(self) -> None:
        self._picked = None
        self.quick_add_hint.set_label(_("Type what, when and where"))
        self.quick_add_entry.set_text("")
        self._update_quick_add()
        self.quick_add_entry.grab_focus()

    def _update_quick_add(self) -> None:
        if self._quick_window is not None:
            self._quick_window.set_tasks_possible(bool(self.backend.writable_task_lists()))
        task = self._quick_is_task
        self.quick_add_entry.set_placeholder_text(
            _("Buy milk tomorrow") if task else _("Lunch with Sam tomorrow 1pm")
        )
        self.quick_add_suggestions.set_visible(not task)
        if task:
            self._update_quick_task()
            return
        q, template = self._quick_parse()
        self._suggest(q, template)
        self.quick_add_entry.set_parts(q.parts)
        # On its own, it can be open before the calendars are read.
        self.quick_add_button.set_sensitive(bool(q.title) and not self.backend.starting)
        self.quick_add_stack.set_visible_child(self.quick_add_result if q.title else self.quick_add_hint)
        cal = self.backend.calendar(self._quick_calendar(template) or "")
        self.quick_add_title.set_label(q.title)
        self.quick_add_when.set_label(describe_when(q.start, q.end, q.all_day) if q.title else "")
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
        if cal:
            details.append(cal.name)
            set_color_class(self.quick_add_dot, (template and template.color) or cal.color)
        self.quick_add_details.set_label(" · ".join(details) if q.title else "")
        busy = self._overlaps_for(None)(q.start, q.end) if q.title and not q.all_day else []
        self.quick_add_overlap.set_visible(bool(busy))
        self.quick_add_overlap_text.set_label(overlap_text(busy) if busy else "")

    def _update_quick_task(self) -> None:
        text = self.quick_add_entry.get_text().strip()
        self.quick_add_entry.set_parts(
            quick_parse(self.quick_add_entry.get_text(), datetime.now(), month_first=month_first()).parts
        )
        self.quick_add_button.set_sensitive(bool(text))
        self.quick_add_stack.set_visible_child(self.quick_add_result if text else self.quick_add_hint)
        self.quick_add_overlap.set_visible(False)
        if not text:
            return
        task = self._parse_task(text)
        tasks = self.backend.calendar(task.list)
        self.quick_add_title.set_label(task.title)
        self.quick_add_when.set_label(self._due_label(task))
        self.quick_add_details.set_label(tasks.name if tasks else "")
        if tasks:
            set_color_class(self.quick_add_dot, tasks.color)

    def _quick_event(self) -> Event | None:
        q, template = self._quick_parse()
        calendar = self._quick_calendar(template)
        if calendar is None:
            self.toast(_("There’s no calendar you can add events to"))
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
            reminders=self._default_reminders(q.all_day),
        )
        return template.fill(ev) if template else ev

    def _default_reminders(self, all_day: bool) -> list[int]:
        reminder = self.config["all-day-reminder" if all_day else "default-reminder"]
        return [] if reminder is None or reminder < 0 else [reminder]

    def _edit_new(self, draft: Event) -> None:
        self._editor(
            draft,
            _("New Event"),
            lambda ev: self._add([ev], _("Add “{title}”").format(title=ev.title)),
            new=True,
        )

    def _quick_add(self, more: bool = False) -> None:
        """more: keep the window open, for the next one."""
        if not self.quick_add_button.get_sensitive():
            return
        if self._quick_is_task:
            task = self._parse_task(self.quick_add_entry.get_text())
            title, add = task.title, lambda: self._create_task(task.list, task)
        else:
            ev = self._quick_event()
            title = ev.title if ev else ""
            add = lambda: ev and self._add([ev], _("Add “{title}”").format(title=title), remember=False)  # noqa: E731
        # First, so a window that's only here for quick add waits for it to be written.
        add()
        if more:
            self._reset_quick_add()
            if title:
                self.quick_add_hint.set_label(_("Added “{title}”").format(title=title))
        else:
            self._close_quick_add()

    def _quick_edit(self) -> None:
        """Edit Details…: the full form, over the calendar."""
        task, text = self._quick_is_task, self.quick_add_entry.get_text().strip()
        ev = None if task else self._quick_event()
        if self._quick_window is not None:
            self.quick_only = False
            self.present()
        self._close_quick_add()
        if task:
            self._new_task_details(text)
            return
        if ev:
            self._edit_new(ev)

    def create_event(self, start: datetime, end: datetime | None, all_day: bool) -> None:
        """Open the editor on a new event; end=None means the default length."""
        calendar = self.default_calendar()
        if calendar is None:
            self.toast(_("There’s no calendar you can add events to"))
            return
        if end is None:
            end = start + self._default_duration()
        draft = Event(
            title="",
            start=start,
            end=end,
            all_day=all_day,
            calendar=calendar,
            reminders=self._default_reminders(all_day),
        )
        self._edit_new(draft)

    def _add(
        self,
        events: list[Event],
        label: str,
        drops: list[Drop] = (),
        done: str | None = None,
        toggles: Collection[str] = (),
        remember: bool = True,
    ) -> None:
        """Create events; select them once they appear. drops: one per event, if dragged.
        done: the toast. toggles: see _write. remember: new events go in this calendar."""
        for ev in events:
            cal = self.backend.calendar(ev.calendar)
            if cal is None or cal.readonly:
                ev.calendar = self.default_calendar()
        if remember:
            self.config["default-calendar"] = events[0].calendar
        ops = [self.backend.plan_create(ev.calendar, ev) for ev in events]

        def created(uids):
            for drop, uid in zip(drops, uids, strict=False):  # so the saved copy replaces the dropped one
                drop.shown.event.uid = uid
            self._select_after_refresh = {
                (ev.calendar, uid, ev.start) for ev, uid in zip(events, uids, strict=False)
            }
            for ev, uid in zip(events, uids, strict=False):
                if ev.counted:
                    self.countdowns.set((ev.calendar, uid), True)
            self.refresh()
            if done:
                self.toast(done, undo=True)

        self._write(
            ops,
            label,
            lambda uids: [(ev.calendar, uid, []) for ev, uid in zip(events, uids, strict=False)],
            created,
            failure=ngettext("Couldn’t add the event", "Couldn’t add the events", len(events)),
            drops=drops,
            calendars=[ev.calendar for ev in events],
            toggles=toggles,
        )  # undo = remove them

    def _with_series_rule(self, occ: Occurrence, ev: Event) -> Event:
        """ev with the whole repeat rule of occ's series. An individually edited
        occurrence has no rule of its own, and a partial one would look like a
        rule change (which rewrites the whole series)."""
        if occ.is_instance:
            ev.set_rule(self.backend.series(occ).rule())
        return ev

    # -- the event popover ----------------------------------------------------------

    def show_event(
        self,
        occ: Occurrence,
        widget: Gtk.Widget,
        rect: tuple | None = None,
        position: Gtk.PositionType = Gtk.PositionType.RIGHT,
    ) -> None:
        """Clicking an event: its details in a popover beside it (EventPopover).
        rect: the event's box in widget's coordinates; None points at the widget."""
        self._close_event_popover()
        ev = occ.event
        cal = self.backend.calendar(ev.calendar)
        series = self.backend.series(occ) if occ.is_instance else ev
        repeats = repeat.sentence(series) if series.is_recurring else ""
        details = EventDetails(
            title=ev.title,
            color=occ.color,
            when=describe_when(occ.start, occ.end, occ.is_banner, full=True),
            repeats=repeats,
            location=ev.location,
            reminder=", ".join(reminder_label(m) for m in sorted(set(ev.reminders))),
            calendar=cal.name if cal else "",
            notes=ev.notes,
            readonly=ev.readonly,
        )
        popover = EventPopover(
            details,
            on_edit=lambda: self.edit_occurrence(occ),
            on_delete=None if ev.readonly else lambda: self.delete_occurrence(occ),
            on_duplicate=self.duplicate if self.backend.writable_calendars() else None,
            on_join=(lambda url=meeting.url: self.activate_action("app.join", GLib.Variant.new_string(url)))
            if (meeting := find_meeting(ev))
            else None,
            open_link=self._open_link,
        )
        popover.set_parent(widget)
        popover.set_position(position)
        if rect is not None:
            popover.set_pointing_to(rectangle(*rect))
        popover.connect("closed", lambda p: GLib.idle_add(self._release_event_popover, p))
        self._event_popover = popover
        popover.popup()

    def _open_link(self, uri: str) -> None:
        if uri.startswith("maps:q="):  # an address: GNOME Maps, or OpenStreetMap in the browser
            query = uri.removeprefix("maps:q=")
            open_uri(uri, self, fallback=f"https://www.openstreetmap.org/search?query={query}")
        else:
            open_uri(uri, self)

    def _close_event_popover(self) -> None:
        if self._event_popover is not None:
            self._event_popover.popdown()

    def _release_event_popover(self, popover: Gtk.Popover) -> bool:
        if popover.get_parent() is not None:
            popover.unparent()
        let_go(popover)
        if self._event_popover is popover:
            self._event_popover = None
        return GLib.SOURCE_REMOVE

    def edit_occurrence(self, occ: Occurrence) -> None:
        self._close_event_popover()
        # Show the clicked occurrence's own times in the editor.
        draft = self._with_series_rule(occ, occ.event.clone(start=occ.start, end=occ.end))
        draft.uid, draft.raw, draft.readonly = occ.event.uid, occ.event.raw, occ.event.readonly
        key = occ.event.calendar, occ.event.uid
        draft.counted = self.countdowns.has(key)
        self._editor(
            draft,
            _("Event Details") if draft.readonly else _("Edit Event"),
            lambda ev: self._save_occurrence(occ, ev, "change"),
            None if draft.readonly else lambda: self.delete_occurrence(occ),
            on_count_down=lambda on: self._count_down(key, on),
        )

    def apply_changes(
        self,
        changes: list[Change],
        copy: bool = False,
        all_day: bool | None = None,
        moved: bool = True,
        done: str | None = None,
    ) -> None:
        """Events were moved, copied or resized, with the pointer or the arrow keys.

        all_day: set when a drag crossed between the all-day row and the hours.
        moved: False if their length changed. done: what the toast says instead.
        """
        if copy:
            self._copy_to(changes, all_day)
            return
        changes = [c for c in changes if all_day is not None or (c[1], c[2]) != (c[0].start, c[0].end)]
        if not changes:
            return
        n, title = len(changes), changes[0][0].event.title
        if done is None and n == 1:
            done = (_("“{title}” moved") if moved else _("“{title}” changed")).format(title=title)
        elif done is None:
            done = (
                ngettext("{n} event moved", "{n} events moved", n)
                if moved
                else ngettext("{n} event changed", "{n} events changed", n)
            ).format(n=n)
        if n > 1:
            self._change_many(changes, done, moved)
            return
        [(occ, start, end)] = changes
        change = self._times(start, end, all_day)
        edited = self._with_series_rule(occ, occ.event.clone(**change))
        edited.uid, edited.raw = occ.event.uid, occ.event.raw
        [drop] = self._drop([(occ, self._shown(occ, change))])
        self._save_occurrence(occ, edited, "move" if moved else "change", drop, done)

    @staticmethod
    def _times(start: datetime, end: datetime, all_day: bool | None) -> dict:
        change = {"start": start, "end": end}
        if all_day is not None:
            change.update(all_day=all_day, tzid=None)
        return change

    @staticmethod
    def _shown(occ: Occurrence, change: dict, **extra) -> Occurrence:
        event = replace(occ.event, **change, **extra)
        return Occurrence(event, change["start"], change["end"], rid=occ.rid, color=occ.color)

    def _copy_to(self, changes: list[Change], all_day: bool | None) -> None:
        """Alt+drag: copies where they were dropped; the originals stay."""
        events, shown = [], []
        for occ, start, end in changes:
            change = self._times(start, end, all_day)
            ev = occ.event.clone(**change)
            if occ.is_instance:  # copy just this occurrence, not the series
                one_off(ev)
            events.append(ev)
            # Read-only until saved: it has no place in the calendar to drag it from yet.
            copied = self._shown(occ, change, readonly=True)
            copied.rid = None
            shown.append((None, copied))
        n, title = len(events), events[0].title
        if n == 1:
            label = _("Duplicate “{title}”").format(title=title)
            done = _("“{title}” duplicated").format(title=title)
        else:
            label = ngettext("Duplicate {n} event", "Duplicate {n} events", n).format(n=n)
            done = ngettext("{n} event duplicated", "{n} events duplicated", n).format(n=n)
        self._add(events, label, self._drop(shown), done)

    def _change_many(self, changes: list[Change], done: str, moved: bool) -> None:
        """Several events in one step, undone in one step. Of repeating events, only the
        ones selected change: asking about each would be one question after another."""
        ops, snapshots, shown = [], {}, []
        failure = _("Couldn’t save the events")
        for occ, start, end in changes:
            change = self._times(start, end, None)
            edited = self._with_series_rule(occ, occ.event.clone(**change))
            edited.uid, edited.raw = occ.event.uid, occ.event.raw
            where = (occ.event.calendar, occ.event.uid)
            if where not in snapshots:
                snapshots[where] = self.backend.snapshot(*where)
            try:
                ops.append(self.backend.plan_save(occ, edited, Scope.THIS if occ.is_instance else Scope.ALL))
            except (KeyError, ValueError, OverflowError):  # a calendar that's gone, or the end of time
                self.toast(failure)
                self.refresh()
                return
            shown.append((occ, self._shown(occ, change)))
        n = len(changes)
        label = (
            ngettext("Move {n} event", "Move {n} events", n)
            if moved
            else ngettext("Change {n} event", "Change {n} events", n)
        )
        self._write(
            ops,
            label.format(n=n),
            list(snapshots.values()),
            lambda _results: self.toast(done, undo=True),
            failure=failure,
            drops=self._drop(shown),
            calendars=[calendar for calendar, _uid in snapshots],
        )

    def _line_up(self, arrange: Callable[[list[Occurrence]], list[Change]], done: str) -> None:
        occs = [o for o in self.selection if not o.is_banner and not o.event.readonly]
        if len(occs) > 1:
            self.apply_changes(arrange(occs), moved=False, done=done.format(n=len(occs)))

    def _spaced(self, occs: list[Occurrence]) -> list[Change]:
        return space_evenly(occs, self.config["snap-minutes"])

    # -- dropped events ---------------------------------------------------------------
    # A drop is written in the background, and the calendar reports the change a
    # moment later. Until then the event is shown where it was dropped, so it doesn't
    # jump back to where it came from.

    def _drop(self, shown: list[tuple[Occurrence | None, Occurrence]]) -> list[Drop]:
        """Show events in place of others (None for a new copy) until they're saved."""
        drops = [Drop(occ.key if occ else None, new) for occ, new in shown]
        self._drops += drops
        new = {d.old_key: d.shown for d in drops if d.old_key}
        self.selection = [new.get(o.key, o) for o in self.selection]  # they stay selected
        self.refresh()
        return drops

    def _with_drops(self, occs: list[Occurrence], start: datetime, end: datetime) -> list[Occurrence]:
        if not self._drops:
            return occs
        hidden = {d.old_key for d in self._drops}
        shown = [o for o in occs if o.key not in hidden]
        # Once the calendar has the change, the event itself is in occs (with another UID,
        # when "this and following" made it an event of its own).
        present = {(o.event.calendar, o.event.title, o.start, o.end) for o in shown}
        for d in self._drops:
            o = d.shown
            if (o.event.calendar, o.event.title, o.start, o.end) not in present and overlaps(
                o.start, o.end, start, end
            ):
                shown.append(o)
        return sort_occurrences(shown)

    def _saved_drops(self, drops: list[Drop]) -> None:
        """The calendar reports the saved change right after the write returns; if it
        doesn't (a slow or remote calendar), stop waiting after a while."""
        for drop in drops:
            drop.saved = True

        def give_up():
            self._forget_drops(drops, refresh=True)
            return GLib.SOURCE_REMOVE

        if drops:
            GLib.timeout_add(DROP_WAIT_MS, give_up)

    def _forget_drops(self, drops: list[Drop], refresh: bool = False) -> None:
        left = [d for d in self._drops if d not in drops]
        if len(left) != len(self._drops):
            self._drops = left
            if refresh:
                self.refresh()

    def _on_backend_changed(self, *_args) -> None:
        self._drops = [d for d in self._drops if not d.saved]  # the calendar shows them now
        self.refresh()
        self._refresh_lists()

    def _save_occurrence(
        self, occ: Occurrence, edited: Event, kind: str, drop: Drop | None = None, done: str | None = None
    ) -> None:
        """kind: "change" or "move". drop: a dragged event, shown in place. done: the toast."""
        ev = occ.event
        snapshots = [self.backend.snapshot(ev.calendar, ev.uid)]
        if edited.calendar and edited.calendar != ev.calendar:
            snapshots.append((edited.calendar, ev.uid, []))  # undo removes the moved copy
        drops = [drop] if drop else []

        def apply(scope: str | None):
            if scope is None:
                self._forget_drops(drops)
                self.refresh()  # put a dragged event back where it was
                return
            try:
                op = self.backend.plan_save(occ, edited, scope)
            except KeyError:
                self._forget_drops(drops, refresh=True)
                self.toast(_("That calendar isn’t available right now"))
                return
            except (ValueError, OverflowError):  # past the end of time, or a rule that makes no sense
                self._forget_drops(drops, refresh=True)
                self.toast(_("Couldn’t save “{title}”").format(title=ev.title))
                return

            def saved(results) -> None:
                # Now in another calendar, or a series of its own ("this and following").
                new = [(edited.calendar or ev.calendar, uid) for uid in (*results, ev.uid) if uid]
                self.countdowns.follow((ev.calendar, ev.uid), new)
                if done:
                    self.toast(done, undo=True)

            label = (_("Move “{title}”") if kind == "move" else _("Change “{title}”")).format(title=ev.title)
            self._write(
                [op],
                label,
                # Undo also removes the event that "this and following" added.
                lambda results: snapshots + [(ev.calendar, uid, []) for uid in results if uid],
                saved,
                failure=_("Couldn’t save “{title}”").format(title=ev.title),
                drops=drops,
            )

        series = self.backend.series(occ)
        if not occ.is_instance or not series.same_rule(edited) or edited.calendar != ev.calendar:
            apply(Scope.ALL)  # changing the rule or calendar only makes sense for the series
        else:
            ask_scope(self, kind, ev.title, apply, following=not self.backend.is_first(occ))

    def move_to_calendar(self, calendar_uid: str) -> None:
        """Move the selected events (whole series) to another calendar, with Undo."""
        seen = set()
        for occ in [o for o in self.selection if not o.event.readonly]:
            if (occ.event.calendar, occ.event.uid) in seen or occ.event.calendar == calendar_uid:
                continue
            seen.add((occ.event.calendar, occ.event.uid))
            draft = self._with_series_rule(occ, occ.event.clone(start=occ.start, end=occ.end))
            draft.calendar = calendar_uid
            draft.uid, draft.raw = occ.event.uid, occ.event.raw
            self._save_occurrence(occ, draft, "change")

    def delete_occurrence(self, occ: Occurrence) -> None:
        """Delete one event; a recurring one asks which occurrences."""
        if occ.event.readonly:
            self.toast(_("This calendar is read-only"))
            return
        if occ.is_instance:
            ask_scope(
                self,
                "delete",
                occ.event.title,
                lambda scope: scope and self._remove([occ], scope, cut=False),
                following=not self.backend.is_first(occ),
            )
        else:
            self._remove([occ], Scope.ALL, cut=False)  # no confirmation: the toast offers Undo

    def delete_selection(self) -> None:
        editable = [o for o in self.selection if not o.event.readonly]
        if len(editable) == 1:
            self.delete_occurrence(editable[0])
        elif editable:
            # Several events: occurrences of recurring ones are deleted on their own.
            self._remove(editable, Scope.THIS, cut=False)

    def _remove(self, occs: list[Occurrence], scope: str, cut: bool) -> None:
        seen, snapshots = set(), []
        for o in occs:
            if (o.event.calendar, o.event.uid) not in seen:
                seen.add((o.event.calendar, o.event.uid))
                snapshots.append(self.backend.snapshot(o.event.calendar, o.event.uid))
        ops = [self.backend.plan_remove(o, scope if o.is_instance else Scope.ALL) for o in occs]
        keeps = [self.backend.plan_keep(o, scope if o.is_instance else Scope.ALL) for o in occs]
        n, title = len(occs), occs[0].event.title
        # One event is named; several are counted.
        if n == 1:
            label = (_("Cut “{title}”") if cut else _("Delete “{title}”")).format(title=title)
            done = (_("“{title}” cut") if cut else _("“{title}” deleted")).format(title=title)
            failure = _("Couldn’t delete “{title}”").format(title=title)
        else:
            label = (
                ngettext("Cut {n} event", "Cut {n} events", n)
                if cut
                else ngettext("Delete {n} event", "Delete {n} events", n)
            ).format(n=n)
            done = (
                ngettext("{n} event cut", "{n} events cut", n)
                if cut
                else ngettext("{n} event deleted", "{n} events deleted", n)
            ).format(n=n)
            failure = _("Couldn’t delete the events")
        self.selection = []

        def removed(_results) -> None:
            if cut:  # pasting them takes them out of Recently Deleted again
                self._cut = tuple(self.history.undo[-1][2])
            self.toast(done, undo=True)

        self._write(
            ops,
            label,
            snapshots,
            removed,
            failure=failure,
            calendars=[o.event.calendar for o in occs],
            keeps=keeps,
        )

    def copy(self, announce: bool = True, occurrences_only: bool = False) -> None:
        """occurrences_only: copy occurrences of recurring events as single events
        (for cut, which removes just those occurrences)."""
        if not self.selection:
            return
        occs = sorted(self.selection, key=lambda o: o.start)
        first = occs[0].start
        self.clipboard, self._cut = [], ()
        for occ in occs:
            source = occ.event
            ev = source.clone(start=occ.start, end=occ.end)
            if occ.is_instance and occurrences_only:
                one_off(ev)
            elif occ.is_instance:
                series = self.backend.series(occ)
                ev = series.clone(start=occ.start, end=occ.end)
            if source.readonly:
                ev.calendar = self.default_calendar()
            self.clipboard.append((ev, occ.start - first))
        self._update_actions()
        if announce:
            n = len(occs)
            self.toast(
                _("“{title}” copied").format(title=occs[0].event.title)
                if n == 1
                else ngettext("{n} event copied", "{n} events copied", n).format(n=n)
            )

    def cut(self) -> None:
        editable = [o for o in self.selection if not o.event.readonly]
        if not editable:
            return
        self.selection = editable
        self.copy(announce=False, occurrences_only=True)  # only these occurrences are removed
        self._remove(editable, Scope.THIS, cut=True)

    def paste(self, target: date | datetime) -> None:
        if not self.clipboard:
            return
        first = self.clipboard[0][0]
        if isinstance(target, datetime) and not first.all_day:
            base = target
        else:
            # Pasting onto a whole day keeps the copied events' time of day.
            base = datetime.combine(as_date(target), first.start.time())
        events = []
        for ev, offset in self.clipboard:
            start = base + offset
            copy = ev.clone(start=start, end=start + ev.duration)
            if copy.until and copy.until < start.date():
                copy.until = None
            events.append(copy)
        n = len(events)
        self._add(
            events,
            _("Paste “{title}”").format(title=events[0].title)
            if n == 1
            else ngettext("Paste {n} event", "Paste {n} events", n).format(n=n),
            toggles=self.trash.active(self._cut),
        )

    def duplicate(self) -> None:
        if len(self.selection) == 1:
            occ = self.selection[0]
            draft = occ.event.clone(start=occ.start, end=occ.end)
            if occ.event.readonly:
                draft.calendar = self.default_calendar()
            self._editor(
                draft,
                _("Duplicate Event"),
                lambda ev: self._add([ev], _("Duplicate “{title}”").format(title=ev.title)),
                new=True,
            )
        elif self.selection:
            self.copy(announce=False)
            events = [ev.clone() for ev, _offset in self.clipboard]
            self._add(
                events,
                ngettext("Duplicate {n} event", "Duplicate {n} events", len(events)).format(n=len(events)),
            )

    # -- tasks --------------------------------------------------------------------

    def default_task_list(self) -> str | None:
        uids = [t.uid for t in self.backend.writable_task_lists()]
        preferred = self.config["default-task-list"]
        return preferred if preferred in uids else (uids[0] if uids else None)

    def _parse_task(self, text: str) -> Task:
        """The task typed in the "New task" field: "Buy milk tomorrow", "Call Sam 5pm"."""
        q = quick_parse(text, datetime.now(), month_first=month_first())
        due = q.start if q.time_given else (q.start.date() if q.date_given else None)
        return Task(title=q.title or text.strip(), due=due, list=self.default_task_list())

    @staticmethod
    def _due_label(task: Task) -> str:
        if isinstance(task.due, datetime):
            return _("Due: {day}, {time}").format(day=relative_day(task.due.date()), time=fmt_time(task.due))
        if task.due:
            return _("Due: {day}").format(day=relative_day(task.due))
        return _("No due date")

    def _update_task_preview(self) -> None:
        text = self._task_entry.get_text().strip()
        self._task_preview.set_visible(bool(text))
        if not text:
            return
        task = self._parse_task(text)
        parts = [self._due_label(task)]
        lists = self.backend.writable_task_lists()
        if len(lists) > 1:  # which list it goes in, when there's a choice
            parts += [t.name for t in lists if t.uid == task.list]
        self._task_preview_label.set_label(" · ".join(parts))

    def _on_task_entry_key(self, _controller, keyval, _keycode, _state) -> bool:
        if keyval != Gdk.KEY_Escape:
            return False
        self._task_entry.set_text("")
        self.view().grab_focus()
        return True

    def _editing_task(self) -> bool:
        """Is the keyboard focus in the "New task" field (or its buttons)?"""
        focus = self.get_focus()
        return focus is not None and (focus is self._task_entry or focus.is_ancestor(self._task_entry))

    def _task_entry_left(self) -> bool:
        # Only when focus moved elsewhere in this window: switching to another app
        # also takes the focus away, and shouldn't throw away what was typed.
        if self.is_active() and not self._editing_task():
            self._task_entry.set_text("")
        return GLib.SOURCE_REMOVE

    def _on_window_pressed(self, _gesture, _n_press, x, y) -> None:
        if not self._editing_task():
            return
        target = self.pick(x, y, Gtk.PickFlags.DEFAULT)
        if target is not None and (target is self._task_entry or target.is_ancestor(self._task_entry)):
            return
        self._task_entry.set_text("")
        self.set_focus(None)  # if what was clicked doesn't take the focus itself

    def _new_task_details(self, text: str | None = None) -> None:
        """⋮ beside "New task": the full task dialog, filled in from what was typed
        (there, or as text)."""
        lists = self._task_list_choices()
        if not lists:
            self.toast(_("There’s no task list you can add tasks to"))
            return
        if text is None:
            text = self._task_entry.get_text().strip()
        draft = self._parse_task(text) if text else Task(title="", due=None, list=self.default_task_list())

        def save(task: Task) -> None:
            list_uid = task.new_list or task.list
            task.list, task.new_list = list_uid, None
            self._create_task(list_uid, task)

        TaskDialog(draft, lists=lists, on_save=save, new=True).present(self)

    def add_task(self, text: str) -> None:
        """From the "New task" field; understands "Buy milk tomorrow" or "Call Sam 5pm"."""
        if not text.strip():
            return
        list_uid = self.default_task_list()
        if list_uid is None:
            self.toast(_("There’s no task list you can add tasks to"))
            return
        self._create_task(list_uid, self._parse_task(text))

    def _task_list_choices(self) -> list[CalendarChoice]:
        return [CalendarChoice(t.uid, t.name, t.color) for t in self.backend.writable_task_lists()]

    def _create_task(self, list_uid: str, task: Task) -> None:
        self._task_entry.set_text("")
        self._write(
            [self.backend.plan_create_task(list_uid, task)],
            _("Add “{title}”").format(title=task.title),
            lambda uids: [(list_uid, uids[0], [])],
            failure=_("Couldn’t add “{title}”").format(title=task.title),
        )

    def toggle_task(self, task: Task, done: bool) -> None:
        if done == task.done:
            return
        changed = finish(task, date.today()) if done else replace(task, done=False)
        label = _("Finish “{title}”") if done else _("Reopen “{title}”")
        text = _("“{title}” done")
        if done and not changed.done:  # it repeats
            text = _("“{title}” done, due again {day}")
        text = text.format(title=task.title, day=relative_day(changed.due_date) if changed.due else "")
        # The Undo toast only once the change is in the history, or it would undo another one.
        self._write(
            [self.backend.plan_save_task(changed)],
            label.format(title=task.title),
            self.backend.task_snapshots(changed),
            (lambda _r: self.toast(text, undo=True)) if done else None,
            failure=_("Couldn’t save “{title}”").format(title=task.title),
        )

    def edit_task(self, task: Task) -> None:
        lists = self._task_list_choices()

        def save(edited: Task):
            if edited.done and not task.done:
                edited = finish(edited, date.today())
            self._write(
                [self.backend.plan_save_task(edited)],
                _("Change “{title}”").format(title=task.title),
                self.backend.task_snapshots(edited),
                failure=_("Couldn’t save “{title}”").format(title=task.title),
            )

        TaskDialog(
            task,
            lists=lists,
            on_save=save,
            on_delete=None if task.readonly else lambda: self.delete_task(task),
            on_set_aside=None if task.done else self._ask_set_aside,
        ).present(self)

    def task_event(self, task: Task, start: datetime, end: datetime, all_day: bool = False) -> Occurrence:
        """A task as an event, while it's dragged over a view or time is set aside for it."""
        calendar = self.default_calendar()
        ev = Event(
            title=task.title,
            start=start,
            end=end,
            all_day=all_day,
            calendar=calendar,
            reminders=self._default_reminders(all_day),
        )
        cal = self.backend.calendar(calendar)
        return Occurrence(ev, start, end, color=TASK_COLOR if all_day or cal is None else cal.color)

    def set_aside(self, task: Task, start: datetime, end: datetime) -> None:
        """An event of its own with the task's name. The task stays as it is."""
        occ = self.task_event(task, start, end)
        if occ.event.calendar is None:
            self.toast(_("There’s no calendar you can add events to"))
            return
        done = _("Time set aside for “{title}”").format(title=task.title)
        shown = Occurrence(replace(occ.event, readonly=True), start, end, color=occ.color)
        label = _("Set time aside for “{title}”").format(title=task.title)
        self._add([occ.event], label, self._drop([(None, shown)]), done)

    def _ask_set_aside(self, task: Task) -> None:
        """From the task's dialog: the event editor, on its day at the next full hour."""
        if self.default_calendar() is None:
            self.toast(_("There’s no calendar you can add events to"))
            return
        soon = datetime.now().replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
        start = soon
        if isinstance(task.due, datetime) and task.due > soon:
            start = task.due
        elif task.due_date and task.due_date > soon.date():
            start = datetime.combine(task.due_date, time(9))
        self._edit_new(self.task_event(task, start, start + self._default_duration()).event)

    def move_task(self, task: Task, day: date) -> None:
        """Due on another day, at the same time if it has one."""
        if task.due_date == day:
            return
        timed = isinstance(task.due, datetime)
        due = datetime.combine(day, task.due.time()) if timed else day
        snapshot = self.backend.snapshot(task.list, task.uid)
        done = _("“{title}” is due {day}").format(title=task.title, day=fmt_day(day))
        self._write(
            [self.backend.plan_save_task(replace(task, due=due))],
            _("Move “{title}”").format(title=task.title),
            [snapshot],
            lambda _r: self.toast(done, undo=True),
            failure=_("Couldn’t save “{title}”").format(title=task.title),
        )

    def delete_task(self, task: Task) -> None:
        snapshot = self.backend.snapshot(task.list, task.uid)
        self._write(
            [self.backend.plan_remove_task(task)],
            _("Delete “{title}”").format(title=task.title),
            [snapshot],
            lambda _r: self.toast(_("“{title}” deleted").format(title=task.title), undo=True),
            failure=_("Couldn’t delete “{title}”").format(title=task.title),
            keeps=[self.backend.plan_keep_task(task)],
        )

    # -- recently deleted ---------------------------------------------------------

    def show_deleted(self) -> None:
        self._deleted_dialog = DeletedDialog(self.trash.shown, self.restore_deleted, self._ask_empty_trash)
        self._deleted_dialog.connect("closed", lambda _d: setattr(self, "_deleted_dialog", None))
        self._deleted_dialog.present(self)

    def _save_trash(self) -> None:
        """Written in the background. The dialog shows what's there now."""

        def saved(_result, error) -> None:
            if error is not None:
                print(f"Din: couldn’t save Recently Deleted: {error.message}", file=sys.stderr)

        self.backend.run(self.trash.save, saved)
        if self._deleted_dialog:
            self._deleted_dialog.refresh()

    def restore_deleted(self, entry: Deleted, title: str) -> None:
        """Back where it was, or in the default calendar if that one was removed."""
        cal, target = self.backend.calendar(entry.calendar), entry.calendar
        if cal is None and not self.backend.starting:
            target = self.default_task_list() if entry.kind == TASK else self.default_calendar()
            cal = self.backend.calendar(target)
        if cal is None or cal.readonly:
            name = cal.name if cal else entry.calendar_name
            self.toast(_("“{calendar}” can’t be changed right now").format(calendar=name))
            return
        try:
            op, snapshots = self.backend.plan_undelete(entry, target)
        except FileExistsError:  # an import or another program brought it back
            self.trash.drop({entry.id})
            self._save_trash()
            self.toast(_("“{title}” is in “{calendar}” already").format(title=title, calendar=cal.name))
            return
        except ValueError:
            self.toast(_("Couldn’t restore “{title}”").format(title=title))
            return
        if target == entry.calendar:
            done = _("“{title}” restored").format(title=title)
        else:
            done = _("“{title}” restored to “{calendar}”").format(title=title, calendar=cal.name)
        self._write(
            [op],
            _("Restore “{title}”").format(title=title),
            snapshots,
            lambda _r: self.toast(done, undo=True),
            failure=_("Couldn’t restore “{title}”").format(title=title),
            toggles=[entry.id],
        )

    def _ask_empty_trash(self) -> None:
        entries = self.trash.shown()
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
                self.trash.drop(ids)
                # Undo would still bring them back.
                self.history.forget({(e.calendar, e.uid) for e in entries if not e.one}, ids)
                self._dismiss_undo()
                self._save_trash()
                self._update_actions()

        dialog.connect("response", answered)
        dialog.present(self)

    # -- undo / redo --------------------------------------------------------------

    def _swap(self, source: list, target: list) -> None:
        """Restore the newest entry of source, saving the current state to target."""
        if not source:
            return
        self._dismiss_undo()
        label, snapshots, deleted = source.pop()

        def restored(before, error) -> None:
            if error is not None:
                print(f"Din: undo failed: {error.message}", file=sys.stderr)
                self.toast(_("Couldn’t undo the change"))
            else:
                target.append((label, before, deleted))
                if deleted:
                    self.trash.toggle(deleted)
                    self._save_trash()
            self.history.save()
            self._update_actions()

        self.backend.run(self.backend.plan_restore_all(snapshots), restored)
        self.selection = []
        self._update_actions()

    def undo(self) -> None:
        self._swap(self.history.undo, self.history.redo)

    def redo(self) -> None:
        self._swap(self.history.redo, self.history.undo)

    def refresh_calendars(self) -> None:
        """Ctrl+R: online calendars sync now (the spinner shows while they do)."""
        if self.config["work-offline"]:
            self.toast(_("You’re working offline"))
            return
        waiting = [2]  # Din's own accounts, and GNOME's

        def done() -> None:
            waiting[0] -= 1
            if waiting[0] <= 0:
                self.spinner.set_visible(self.backend.busy)

        own, gnomes = self.accounts.sync_now(done), self.backend.refresh(done)
        waiting[0] -= (not own) + (not gnomes)
        if own or gnomes:
            self.spinner.set_visible(True)
        else:
            self.toast(_("There are no online calendars to refresh"))

    # -- accounts --------------------------------------------------------------------

    def add_account(self) -> None:
        AddAccountDialog(self.accounts).present(self.get_visible_dialog() or self)

    def sign_in_again(self, account: Account) -> None:
        PasswordDialog(self.accounts, account, lambda: self.toast(_("Signed in"))).present(self)

    def _go_online(self) -> None:
        self.config["work-offline"] = False
        self.online_changed()

    def online_changed(self) -> None:
        """Work Offline was turned on or off."""
        self.weather.refresh()
        self.apply_settings()
        self._update_banner()
        if self.config["work-offline"]:
            self.accounts.pause()
        else:
            self.accounts.sync_now(lambda: None)

    def _on_synced(self, report: Report) -> None:
        """Only what needs the person's attention: syncing itself is silent."""
        if report.conflicts:
            n = report.conflicts
            self.toast(
                ngettext(
                    "{n} event was changed in two places. Your version is in Recently Deleted",
                    "{n} events were changed in two places. Your versions are in Recently Deleted",
                    n,
                ).format(n=n)
            )
        for title in report.refused[:1]:
            self.toast(
                _("The server didn’t accept “{title}”, so it’s only on this computer").format(title=title)
            )

    def _on_drag_value(self, target: Gtk.DropTarget, _param) -> None:
        """Only a drag with calendar files shows the overlay (judged by their names:
        nothing is read until they're dropped)."""
        from .widgets.calendars import looks_like_calendar

        value = target.get_value()
        usable = value is not None and any(looks_like_calendar(f) for f in value.get_files())
        if value is not None and not usable:
            target.reject()
        self.drop_overlay.set_visible(usable)

    def _on_drop(self, _target, files, _x, _y) -> bool:
        self.drop_overlay.set_visible(False)
        return self.open_files(files.get_files())

    # -- the first start ------------------------------------------------------------

    def _show_welcome(self) -> None:
        """Before anything else is there: what to begin with."""
        self._usual = self.get_content()
        self._paused = [
            name for name in self.list_actions() if name != "close" and self.get_action_enabled(name)
        ]
        for name in self._paused:
            self.lookup_action(name).set_enabled(False)
        self._welcome = Welcome(lambda: self.begin([]), self.bring_calendars, self._begin_with_account)
        self.set_content(self._welcome)
        self.set_focus(self._welcome.first)

    def begin(self, bring: list[str]) -> None:
        if self._welcome is None:
            return
        self._welcome = None
        self.set_content(self._usual)
        for name in self._paused:
            self.lookup_action(name).set_enabled(True)
        self.view().grab_focus()
        self.backend.begin(bring)

    def _begin_with_account(self) -> None:
        self.begin([s.get_uid() for s in self.backend.others_calendars()])
        if accounts.available():
            self.add_account()
        else:
            open_online_accounts()

    def bring_calendars(self) -> None:
        """Copy calendars GNOME Calendar and Evolution keep, or choose a file."""

        def copy(uids: list[str]) -> None:
            if self._welcome is not None:
                self.begin(uids)
            else:
                self.backend.bring_over(uids)

        def choose_file() -> None:
            self.begin([])
            self._when(
                self.default_calendar,
                lambda: import_flow(self.backend, self, self.default_calendar(), self.import_events),
            )

        self._when(
            lambda: self.backend.settled,
            lambda: bring_dialog(self.backend.others_calendars(), copy, choose_file).present(self),
        )

    @staticmethod
    def _when(ready: Callable[[], object], then: Callable[[], None]) -> None:
        def look() -> bool:
            if not ready():
                return GLib.SOURCE_CONTINUE
            then()
            return GLib.SOURCE_REMOVE

        if look():
            GLib.timeout_add(50, look)

    def open_files(self, files) -> bool:
        """Add the events in .ics files, one file at a time (an invitation, a backup…)."""
        if self._welcome is not None:  # the file is what to begin with
            self.begin([])
            self._when(self.default_calendar, lambda: self.open_files(files))
            return True
        from .widgets.calendars import import_file, is_calendar_file

        calendars = [f for f in files if is_calendar_file(f)]
        if not calendars:
            if files:
                self.toast(_("Only calendar files (.ics) can be added"))
            return False

        def next_file() -> None:
            if calendars:
                import_file(
                    self.backend,
                    self,
                    calendars.pop(0),
                    self.default_calendar(),
                    lambda plan, name: self.import_events(plan, name, next_file),
                    next_file,
                )

        next_file()
        return True

    def import_events(self, plan, file_name: str, then=None) -> None:
        """Run an import (see Backend.plan_import); Undo removes what it added and
        brings back what it replaced. then: called afterwards, done or not (the next
        dropped file)."""
        big = plan.total > PROGRESS_FROM
        if big:  # a big file: show how it's going, with Stop
            plan.file_name = file_name
            self._big_imports.append(plan)
            plan.progress = lambda n, total: GLib.idle_add(self._import_progress, plan, n, total)
            self._show_import_progress()

        def finished() -> None:
            if big:
                self._big_imports.remove(plan)
                self._show_import_progress()

        def done(results) -> None:
            finished()
            updated = plan.replaced
            added = max(results[0] - updated, 0)  # the count includes the events it replaced
            if updated and not added:  # the same file again, say
                message = ngettext("{n} event updated", "{n} events updated", updated).format(n=updated)
            elif updated:
                message = ngettext(
                    "{n} event imported, {m} updated", "{n} events imported, {m} updated", added
                ).format(n=added, m=updated)
            else:
                message = ngettext("{n} event imported", "{n} events imported", added).format(n=added)
            self.toast(message, undo=True)
            if then:
                then()

        def failed() -> None:
            finished()
            if then:
                then()

        self._write(
            [plan],
            _("Import “{file}”").format(file=file_name),
            plan.snapshots,
            done,
            failure=_("Couldn’t import the events"),
            on_failure=failed,
        )

    def _show_import_progress(self) -> None:
        """The progress row follows the import that's running (they run one at a time)."""
        if not self._big_imports:
            self.progress_revealer.set_reveal_child(False)
            return
        plan = self._big_imports[0]
        self.progress_label.set_label(
            ngettext(
                "Importing {n} event from “{file}”", "Importing {n} events from “{file}”", plan.total
            ).format(n=plan.total, file=plan.file_name)
        )
        self.progress_bar.set_fraction(0)
        self.progress_revealer.set_reveal_child(True)

    def _import_progress(self, plan, done: int, total: int) -> bool:
        if self._big_imports and self._big_imports[0] is plan:
            self.progress_bar.set_fraction(done / total if total else 1)
        return GLib.SOURCE_REMOVE

    def _stop_imports(self) -> None:
        for plan in self._big_imports:
            plan.stop.set()

    def _dismiss_undo(self) -> None:
        if self._undo_toast:
            self._undo_toast.dismiss()
            self._undo_toast = None

    def toast(self, title: str, undo: bool = False) -> None:
        if self.quick_only:  # something went wrong with quick add: say it where it's seen
            self.quick_only = False
            self.present()
        toast = Adw.Toast(title=title, timeout=5, use_markup=False)
        if undo:
            # Undo is for the last change: the toasts about earlier ones make way.
            self._dismiss_undo()
            self._undo_toast = toast
            toast.set_button_label(_("_Undo"))
            toast.set_action_name("win.undo")
        # A dialog covers the window's own toasts.
        (self._deleted_dialog or self).toasts.add_toast(toast)

    # -- printing -------------------------------------------------------------------

    def print_checklist(self, export_to: str | None = None):
        """Ctrl+P: the print dialog, for the period on screen. export_to: print
        straight to that PDF file with the last options (for tests)."""
        options = printing.PrintOptions.from_dict(self.config["print-options"])
        options.period = {"day": "day", "week": "week"}.get(self.mode, "month")

        def occurrences(first: date, last: date) -> list[Occurrence]:
            return self.backend.occurrences(
                datetime.combine(first, time()), datetime.combine(last + timedelta(days=1), time())
            )

        if export_to:
            first, last = printing.period_range(options.period, self.current)
            printout = printing.Printout(options.period, first, last, occurrences(first, last), options)
            return printing.print_out(printout, self, export_to)

        def remember(options: printing.PrintOptions) -> None:
            self.config["print-options"] = options.to_dict()

        PrintDialog(self.current, options, occurrences, on_change=remember, toast=self.toast).present(self)

    # -- lifecycle --------------------------------------------------------------

    def save_state(self) -> None:
        width, height = self.get_default_size()
        self.config["width"], self.config["height"] = width, height
        self.config["maximized"] = self.is_maximized()
