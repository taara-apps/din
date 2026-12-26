#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later
"""Takes the website's screenshots (docs/images/*-light.webp and *-dark.webp).

Din draws itself into images inside a headless GNOME compositor, so nothing
shows on your screen and nothing on your desktop is recorded. It runs against
a private, throwaway calendar service filled with a sample week, with settings
kept in memory and a made-up forecast, so your own calendars, settings and
location never appear and nothing goes online.

    uv run tools/take-screenshots.py            # all of them
    uv run tools/take-screenshots.py week day   # some of them
"""

from __future__ import annotations

import os
import sys
import tempfile
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "images"
STORE = ROOT / "data" / "screenshots"  # for software stores (--store), at twice the size

if not os.environ.get("DIN_SCREENSHOTS"):
    # Start again inside a private D-Bus session with throwaway folders.
    tmp = tempfile.mkdtemp(prefix="din-screenshots-")
    env = dict(
        os.environ,
        DIN_SCREENSHOTS="1",
        GSETTINGS_BACKEND="memory",
        GTK_A11Y="none",
        GDK_DEBUG="no-portals",
        ADW_DISABLE_PORTAL="1",
        LANGUAGE="en",
        LC_ALL="en_US.UTF-8",
        XDG_CONFIG_HOME=f"{tmp}/config",
        XDG_DATA_HOME=f"{tmp}/data",
        XDG_CACHE_HOME=f"{tmp}/cache",
        XDG_STATE_HOME=f"{tmp}/state",
        XDG_RUNTIME_DIR=tmp,  # not the real desktop's, where its services listen
        PYTHONPATH=str(ROOT / "src"),
    )
    for name in ("DISPLAY", "WAYLAND_DISPLAY"):
        env.pop(name, None)
    # A private D-Bus session and a headless GNOME compositor with its own virtual
    # monitor: nothing shows on your screen, and your desktop isn't involved.
    os.execvpe(
        "dbus-run-session",
        [
            "dbus-run-session",
            "--",
            "mutter",
            "--headless",
            "--no-x11",
            f"--wayland-display=din-screenshots-{os.getpid()}",
            "--virtual-monitor",
            "1600x1000",
            "--",
            sys.executable,
            *sys.argv,
        ],
        env,
    )

from datetime import date, datetime, time, timedelta

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("GdkPixbuf", "2.0")
gi.require_version("Graphene", "1.0")
from types import SimpleNamespace

from gi.repository import Adw, GdkPixbuf, Gio, GLib, Graphene, Gtk

from din import online, places, weather
from din.application import Application
from din.model.eds import Backend as _Backend

_init = _Backend.__init__  # these start with sample calendars, not the welcome page
_Backend.__init__ = lambda self, *args, ask=False, **values: _init(self, *args, **values)
from din.model.models import Event, Freq, Task
from din.model.templates import Template
from din.places import PlaceDetails
from din.weather import Conditions, WeatherService
from din.widgets.canvas import ALT
from din.widgets.draw import week_start

# Nothing goes online: every web request fails, and the lookups the screenshots
# show (the forecast, a place's opening hours) get made-up answers instead.
online.get_json = lambda url, params, done, *args, **kwargs: GLib.idle_add(lambda: done(None))
WeatherService.enabled = property(lambda self: True)
GALLERY = SimpleNamespace(name="Art Gallery of Ontario", geo=(43.6536, -79.3925), osm="W29011574")
places.details = lambda osm, done: done(
    PlaceDetails(GALLERY.name, "Art gallery", "317 Dundas Street West, Toronto", "Mo-Su 10:30-21:00")
)
weather.forecast = lambda lat, lon, done: done(
    SimpleNamespace(days={}, at=lambda when: Conditions(2, 14, day=False))
)

# -- the sample week -------------------------------------------------------------

CALENDARS = {"Work": "#9141ac", "Personal": "#3584e4", "Family": "#2ec27e", "Fitness": "#e66100"}
WEEKDAYS = [(d, 0) for d in range(5)]  # Monday to Friday


def sample_events(first: date) -> list[tuple[str, Event]]:
    """first: the first day of this week. Days count from it."""

    def at(day: int, hour: int, minute: int = 0) -> datetime:
        return datetime.combine(first + timedelta(days=day), time(hour, minute))

    def timed(cal, title, day, start, end, **kw):
        return cal, Event(title, at(day, *start), at(day, *end), **kw)

    def all_day(cal, title, day, days=1):
        return cal, Event(title, at(day, 0), at(day + days, 0), all_day=True)

    monday = (7 - first.weekday()) % 7  # Monday's column in this week
    next_month = (first.replace(day=1) + timedelta(days=32)).replace(day=1)
    tomorrow = (date.today() - first).days + 1
    m = lambda n: monday + n  # noqa: E731  (the nth weekday after Monday)
    return [
        timed("Work", "Team standup", m(0), (9, 0), (9, 15), freq=Freq.WEEKLY, byday=WEEKDAYS),
        timed("Work", "Design review", m(0), (10, 30), (12, 0), location="Room 4"),
        timed(
            "Personal", "Lunch with Sam", m(0), (12, 30), (13, 30), location="Café Luna", travel_minutes=15
        ),
        timed("Personal", "Dentist", m(1), (8, 0), (8, 45)),
        timed("Work", "Quarterly planning", m(1), (14, 0), (15, 30), location="Main office"),
        timed("Work", "1:1 with Alex", m(2), (11, 0), (12, 0)),
        timed("Family", "Pick up the kids", m(2), (16, 0), (16, 30)),
        timed("Fitness", "Yoga", m(2), (18, 0), (19, 0), freq=Freq.WEEKLY),
        timed("Work", "Client call", m(3), (13, 0), (14, 0)),
        timed("Work", "Team lunch", m(4), (12, 0), (13, 15), location="Noodle bar"),
        timed("Family", "Farmers market", m(5), (9, 30), (11, 30)),
        # Tomorrow, so it's still to come and the editor looks the place up.
        timed(
            "Personal",
            "Evening at the gallery",
            tomorrow,
            (19, 0),
            (22, 0),
            location=GALLERY.name,
            geo=GALLERY.geo,
            place=GALLERY.osm,
        ),
        timed("Family", "Mia’s birthday party", m(5), (15, 0), (18, 0), location="Home"),
        timed("Fitness", "Morning run", m(6) if m(6) < 7 else m(6) - 7, (8, 0), (9, 0), freq=Freq.WEEKLY),
        timed("Personal", "Book club", m(3) + 7, (19, 0), (21, 0), freq=Freq.WEEKLY, interval=2),
        all_day("Work", "Conference", m(2), 2),
        all_day("Family", "Mum’s birthday", m(1) + 7),
        all_day("Personal", "Trip to Montreal", m(4) + 14, 3),
        all_day("Personal", "Pay rent", (next_month - first).days),
    ]


SAMPLE_TASKS = [("Book flights", 0), ("Send slides to Alex", 0), ("Water the plants", 1)]
FORECAST = [(1, 21, 14), (2, 19, 12), (3, 17, 11), (61, 15, 10), (1, 22, 13), (2, 23, 15), (0, 24, 16)]


def seed(app) -> None:
    backend, window = app.backend, app.window
    first = week_start(date.today())
    uids = {}
    for name, color in CALENDARS.items():
        # The calendar service starts with a "Personal" calendar: use it.
        found = next((c for c in backend.calendars.values() if c.name == name), None)
        if found:
            backend.set_color(found, color)
            uids[name] = found.uid
            continue
        uids[name] = backend.add_local_calendar(name, color)
        backend.connect_calendar_sync(uids[name])
    for cal, ev in sample_events(first):
        if cal == "Work" and ev.title == "Design review":
            ev.reminders = [10]
        backend.create(uids[cal], ev)
    tasks = backend.add_local_calendar("To Do", "#3584e4", kind="tasks")
    backend.connect_calendar_sync(tasks)
    for title, days in SAMPLE_TASKS:
        backend.plan_create_task(
            tasks, Task(title=title, due=date.today() + timedelta(days=days), list=tasks)
        )()
    window.config["default-calendar"] = uids["Work"]
    window.config["online"] = False  # no place or weather lookups
    window.config["world-clocks"] = ["Asia/Kolkata", "Europe/London"]
    window.config["dock"] = ["calendars", "next-event", "weather"]

    # A made-up forecast: nothing is looked up online.
    def day(d: date) -> Conditions:
        code, high, low = FORECAST[d.toordinal() % len(FORECAST)]
        return Conditions(code, high, low)

    window.weather.day = day
    window.weather.now = lambda: Conditions(1, 18)
    window.weather.emit("changed")
    window.dock.rebuild()
    window._refresh_clocks()


# -- the shots ---------------------------------------------------------------------


def scroll_to_morning(w) -> None:
    """Start the day and week views at 7 AM, as Din does on screen. (It scrolls on
    each frame's tick, and the headless compositor doesn't drive those.)"""
    for name in ("day", "week"):
        view = w.views[name]
        hour_h = view.metrics().hour_h
        adj = view.scroller.get_vadjustment()
        if adj.get_upper() >= 24 * hour_h:
            view._scroll_hours = 7
            adj.set_value(7 * hour_h)


def show_view(name, monday: bool = False):
    """monday: show this week's Monday (a full day) rather than today."""

    def go(w):
        if name == "year":  # off by default: turned on for its own shot only
            w.config["show-year-view"] = True
            w.apply_settings()
        w.stack.set_visible_child_name(name)
        today = date.today()
        w.go_to(today - timedelta(days=today.weekday()) if monday else today)
        GLib.timeout_add(300, lambda: scroll_to_morning(w))  # once laid out

    return go


def search(w):
    w.search_bar.set_search_mode(True)
    w.search_entry.set_text("lunch")


def edit(w):
    """The evening at the gallery: the forecast, and a warning that it closes at 9 PM."""
    show_view("week")(w)
    w.config["online"] = True  # the lookups are made up (above)
    now = datetime.now()
    occ = next(
        o
        for o in w.backend.occurrences(now, now + timedelta(days=3))
        if o.event.title == "Evening at the gallery"
    )
    w.edit_occurrence(occ)


def copy_drag(w):
    """Alt+drag "Design review" to the next day: the original stays, faded."""
    show_view("week")(w)
    grid = w.views["week"].grid

    def drag():  # once the week has been drawn, so its events can be found
        hit = next(
            (
                item
                for item in grid._hits.items
                if item[4] == "occ" and item[5][0].event.title == "Design review"
            ),
            None,
        )
        scrolled = w.views["week"].scroller.get_vadjustment().get_value() > 0
        if hit is None or not scrolled:
            return GLib.SOURCE_CONTINUE
        x, y, bw, bh = hit[:4]
        grid._on_drag_begin(None, x + bw / 2, y + 12)
        grid._held = ALT
        grid._drag_to(bw * 0.9, 36)
        return GLib.SOURCE_REMOVE

    # Once the window has settled and the week is at the working hours (scrolled at
    # 300 ms), as a real drag would be: a copy placed earlier stays behind.
    GLib.timeout_add(600, lambda: GLib.timeout_add(100, drag) and False)


def quick_add(w):
    show_view("week")(w)
    w.new_event()
    w.quick_add.entry.set_text("Lunch with Sam at Café Luna tomorrow 1pm for 2 hours")


def second_calendar(w):
    w.config["second-calendar"] = "hijri"
    w.apply_settings()
    show_view("month")(w)


def countdowns(w):
    now = datetime.now()
    for title in ("Trip to Montreal", "Mum’s birthday", "Mia’s birthday party"):
        occ = next(o for o in w.backend.occurrences(now, now + timedelta(days=40)) if o.event.title == title)
        w.countdowns.set((occ.event.calendar, occ.event.uid), True)
    w._refresh_countdowns()
    w.show_countdowns()


def templates(w):
    for name, minutes, more in (
        ("Yoga", 60, {"at": 18 * 60, "location": "Studio 3"}),
        ("Lunch with Sam", 60, {"location": "Café Luna"}),
        ("Focus time", 120, {}),
        ("Dentist", 45, {"reminders": (60,)}),
    ):
        if not w.templates.named(name):
            w.templates.put(Template(name=name, minutes=minutes, **more))
    w.show_templates()


def preferences(page):
    return lambda w: w.get_application()._show_preferences(page)


def fill_the_month(w) -> None:
    """More of the month, so its earlier weeks aren't empty."""
    cals = {c.name: c.uid for c in w.backend.calendars.values()}
    first = date.today().replace(day=1)
    for cal, title, day, hour, minutes in (
        ("Work", "Kickoff", 1, 10, 60),
        ("Fitness", "Swimming", 2, 18, 60),
        ("Personal", "Coffee with Priya", 3, 15, 60),
        ("Family", "Parents’ evening", 4, 18, 90),
        ("Fitness", "Morning run", 6, 8, 60),
        ("Work", "Budget review", 7, 14, 90),
        ("Personal", "Haircut", 8, 17, 45),
        ("Work", "Interviews", 9, 10, 120),
        ("Personal", "Book club", 10, 19, 120),
        ("Family", "Piano recital", 12, 16, 90),
        ("Work", "Product demo", 14, 11, 60),
        ("Fitness", "Climbing", 15, 18, 90),
        ("Personal", "Dinner at Rosa’s", 16, 19, 120),
        ("Work", "Retrospective", 18, 15, 60),
        ("Family", "Ice skating", 19, 13, 120),
    ):
        start = datetime.combine(first + timedelta(days=day - 1), time(hour))
        w.backend.create(cals[cal], Event(title, start, start + timedelta(minutes=minutes)))


# The software stores' pictures, in their order: name: (style, *as in SHOTS)
STORE_SHOTS = {
    "01-week": ("light", 1200, 780, show_view("week"), None),
    "02-quick-add": ("light", 1200, 780, quick_add, None),
    "03-month": ("dark", 1200, 780, show_view("month"), None),
    "04-agenda": ("light", 1200, 780, show_view("agenda"), None),
    "05-event": ("light", 1200, 780, edit, None),
    "06-second-calendar": ("light", 1200, 780, second_calendar, None),
    "07-countdowns": ("light", 1200, 780, countdowns, None),
    "08-templates": ("dark", 1200, 780, templates, None),
    "09-accounts": ("light", 1200, 780, preferences("accounts"), None),
    "10-backups": ("light", 1200, 780, preferences("data"), None),
    "11-free-times": ("light", 1200, 780, lambda w: w.show_free_times(), None),
    "12-print": ("light", 1200, 780, lambda w: w.print_checklist(), None),
    "13-year": ("dark", 1200, 780, show_view("year"), None),
    "14-phone": ("light", 360, 740, show_view("day", monday=True), None),
}


# name: (window width, height, setup, crop: None, "dialog" or (x, y, w, h))
SHOTS = {
    "week": (1280, 800, show_view("week"), None),
    "month": (1280, 800, show_view("month"), None),
    "day": (1280, 800, show_view("day", monday=True), None),
    "year": (1280, 800, show_view("year"), None),
    "agenda": (1280, 800, show_view("agenda"), None),
    "mobile": (360, 740, show_view("day", monday=True), None),
    "search": (980, 640, search, (0, 0, 980, 250)),
    "editor": (1280, 800, edit, "dialog"),
    "prefs": (1280, 860, lambda w: w.get_application()._show_preferences("dock"), "dialog"),
    "print": (1280, 860, lambda w: w.print_checklist(), "dialog"),
    "copydrag": (1280, 800, copy_drag, "copydrag"),
}


def reset(w) -> None:
    w.quick_add.popdown()
    if w.config["second-calendar"]:
        w.config["second-calendar"] = ""
        w.apply_settings()
    if dialog := w.get_visible_dialog():
        dialog.force_close()
    w.config["online"] = False
    if w.config["show-year-view"]:  # the other shots show the views as they come
        w.config["show-year-view"] = False
        w.apply_settings()
    w.search_bar.set_search_mode(False)
    w.views["week"].cancel_drag()
    w.select(None, date.today())


def render(w, scale: int = 1) -> GdkPixbuf.Pixbuf:
    snapshot = Gtk.Snapshot()
    snapshot.scale(scale, scale)
    Gtk.WidgetPaintable.new(w).snapshot(snapshot, w.get_width(), w.get_height())
    popover = w.quick_add
    if popover.get_visible():  # a surface of its own, above the window's
        at, (left, top) = popover.get_surface(), w.get_surface_transform()
        point = Graphene.Point()
        point.x, point.y = at.get_position_x() - left, at.get_position_y() - top
        snapshot.translate(point)
        Gtk.WidgetPaintable.new(popover).snapshot(snapshot, popover.get_width(), popover.get_height())
    whole = Graphene.Rect().init(0, 0, w.get_width() * scale, w.get_height() * scale)
    png = w.get_renderer().render_texture(snapshot.to_node(), whole).save_to_png_bytes()
    loader = GdkPixbuf.PixbufLoader.new_with_type("png")
    loader.write_bytes(png)
    loader.close()
    return loader.get_pixbuf()


def crop_box(w, crop):
    if crop == "dialog":
        ok, bounds = w.get_visible_dialog().get_child().compute_bounds(w)
        return (bounds.get_x(), bounds.get_y(), bounds.get_width(), bounds.get_height())
    if crop == "copydrag":  # around the dragged event
        grid = w.views["week"].grid
        point = Graphene.Point()
        point.x, point.y = grid._origin
        ok, at = grid.compute_point(w, point)  # through the scrolled time grid
        x = min(max(0, at.x - 330), w.get_width() - 800)
        y = min(max(0, at.y - 150), w.get_height() - 360)
        return (x, y, 800, 360)
    return crop


def main() -> None:
    store = "--store" in sys.argv
    wanted = [a for a in sys.argv[1:] if a != "--store"] or list(STORE_SHOTS if store else SHOTS)
    Gtk.Settings.get_default().props.gtk_decoration_layout = ":close"
    # Settings are in memory here: a 12-hour clock, as on the old screenshots.
    Gio.Settings.new("org.gnome.desktop.interface").set_string("clock-format", "12h")
    app = Application()
    app.set_flags(app.get_flags() | Gio.ApplicationFlags.NON_UNIQUE)
    queue = [(style, name) for style in ("light", "dark") for name in wanted]
    if store:
        queue = [(STORE_SHOTS[name][0], name) for name in wanted]
        STORE.mkdir(exist_ok=True)

    def step():
        w = app.window
        if not queue:
            app.quit()
            return GLib.SOURCE_REMOVE
        style, name = queue.pop(0)
        Adw.StyleManager.get_default().set_color_scheme(
            Adw.ColorScheme.FORCE_DARK if style == "dark" else Adw.ColorScheme.FORCE_LIGHT
        )
        width, height, setup, crop = STORE_SHOTS[name][1:] if store else SHOTS[name]
        reset(w)
        # A window shown again takes its default size; resizing a shown one may not.
        w.set_visible(False)
        w.unmaximize()
        w.set_default_size(width, height)
        w.present()

        def shoot():
            try:
                save()
            except Exception:  # report it and go on with the next shot
                print(f"{name}-{style} failed:")
                traceback.print_exc(file=sys.stdout)
            GLib.timeout_add(100, step)
            return GLib.SOURCE_REMOVE

        def save():
            if store:
                pixbuf = render(w, 2)
                pixbuf.savev(str(STORE / f"{name}.png"), "png", [], [])
                print(f"{name}  {pixbuf.get_width()}×{pixbuf.get_height()}")
                return
            box = crop_box(w, crop)
            pixbuf = render(w)
            if box:
                x, y, cw, ch = (round(v) for v in box)
                cw, ch = min(cw, pixbuf.get_width() - x), min(ch, pixbuf.get_height() - y)
                pixbuf = pixbuf.new_subpixbuf(x, y, cw, ch)
            path = OUT / f"{name}-{style}.webp"
            pixbuf.savev(str(path), "webp", ["quality"], ["88"])
            print(f"{path.relative_to(ROOT)}  {pixbuf.get_width()}×{pixbuf.get_height()}")

        tries = [0]

        def after_resize():
            # Wait until the window really has the new size (growing can take a moment).
            if (w.get_width(), w.get_height()) != (width, height) and tries[0] < 30:
                tries[0] += 1
                return GLib.SOURCE_CONTINUE
            if tries[0] == 30:
                print(f"{name}-{style}: window is {w.get_width()}×{w.get_height()}, not {width}×{height}")
            try:
                setup(w)
            except Exception:
                print(f"{name}-{style}: setting up failed:")
                traceback.print_exc(file=sys.stdout)
            # Dialogs open with an animation: let it finish.
            GLib.timeout_add(2200 if store or crop == "dialog" else 1200, shoot)
            return GLib.SOURCE_REMOVE

        GLib.timeout_add(100, after_resize)
        return GLib.SOURCE_REMOVE

    def started(*_args):
        # Opening Preferences activates the app again: start only once.
        if getattr(app, "_screenshots_started", False):
            return
        app._screenshots_started = True

        def go():
            if app.backend.starting:  # Din's own calendars aren't read yet
                return GLib.SOURCE_CONTINUE
            seed(app)
            if "--store" in sys.argv:
                fill_the_month(app.window)
            GLib.timeout_add(3000, step)
            return GLib.SOURCE_REMOVE

        GLib.timeout_add(100, go)

    app.connect("activate", started)
    app.run([])


if __name__ == "__main__":
    main()
