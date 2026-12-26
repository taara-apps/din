#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later
"""How fast Din is with a big calendar, on this machine.

Builds the calendar the README describes (about 8,500 events: ten years of
history, 150 repeating events with edited and skipped occurrences, 300 yearly
birthdays, and some invitations with guests) in a private, throwaway calendar
service, inside a headless GNOME compositor, and times what people feel:
loading, moving between periods, drawing a frame (at 1× and 2× scale), search,
changing an event.
Your own calendars and settings are never touched.

    uv run tools/benchmark.py
    DIN_PROFILE=year uv run tools/benchmark.py        # profile moving between years
    DIN_PROFILE_DRAW=week uv run tools/benchmark.py   # profile drawing a week
    DIN_NO_PREFETCH=1 uv run tools/benchmark.py       # without working ahead while idle
"""

from __future__ import annotations

import os
import resource
import statistics
import sys
import tempfile
import time as clock
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

if not os.environ.get("DIN_BENCHMARK"):
    tmp = tempfile.mkdtemp(prefix="din-benchmark-")
    env = dict(
        os.environ,
        DIN_BENCHMARK="1",
        GSETTINGS_BACKEND="memory",
        GTK_A11Y="none",
        GDK_DEBUG="no-portals",
        ADW_DISABLE_PORTAL="1",
        XDG_CONFIG_HOME=f"{tmp}/config",
        XDG_DATA_HOME=f"{tmp}/data",
        XDG_CACHE_HOME=f"{tmp}/cache",
        XDG_STATE_HOME=f"{tmp}/state",
        XDG_RUNTIME_DIR=tmp,  # not the real desktop's, where its services listen
        PYTHONPATH=str(ROOT / "src"),
    )
    for name in ("DISPLAY", "WAYLAND_DISPLAY"):
        env.pop(name, None)
    os.execvpe(
        "dbus-run-session",
        [
            "dbus-run-session",
            "--",
            "mutter",
            "--headless",
            "--no-x11",
            f"--wayland-display=din-benchmark-{os.getpid()}",
            "--virtual-monitor",
            "1600x1000",
            "--",
            sys.executable,
            *sys.argv,
        ],
        env,
    )

import ctypes
import random
from dataclasses import replace
from datetime import date, datetime, timedelta

import cairo
import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Gio, GLib

from din.application import Application

random.seed(7)
TODAY = date.today()


def stamp(dt: datetime) -> str:
    return dt.strftime("%Y%m%dT%H%M%S")


def big_calendar() -> str:
    """About 8,500 events, as in the README's "Large calendars"."""
    out = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Din//Benchmark//EN"]

    def event(uid, summary, start, end, extra=(), all_day=False):
        fmt = "%Y%m%d" if all_day else "%Y%m%dT%H%M%S"
        kind = ";VALUE=DATE" if all_day else ""
        out.extend(
            [
                "BEGIN:VEVENT",
                f"UID:{uid}",
                f"DTSTAMP:{stamp(datetime(2026, 1, 1))}Z",
                f"DTSTART{kind}:{start.strftime(fmt)}",
                f"DTEND{kind}:{end.strftime(fmt)}",
                f"SUMMARY:{summary}",
                *extra,
                "END:VEVENT",
            ]
        )

    first = datetime.combine(TODAY.replace(year=TODAY.year - 10), datetime.min.time())
    n = 0
    day = first
    while n < 8050:  # ten years of one-off events, two or three a weekday
        if day.weekday() < 5:
            for _ in range(random.choice((2, 3))):
                start = day.replace(hour=random.randint(8, 17), minute=random.choice((0, 30)))
                extra = [f"LOCATION:Room {random.randint(1, 9)}"]
                if n % 10 == 0:  # an invitation with guests
                    extra += ["ORGANIZER;CN=Alex:mailto:alex@example.com"] + [
                        f"ATTENDEE;CN=Person {j};PARTSTAT=ACCEPTED:mailto:p{j}@example.com"
                        for j in range(random.randint(3, 25))
                    ]
                event(
                    f"one-{n}",
                    f"Meeting {n}",
                    start,
                    start + timedelta(minutes=random.choice((30, 60, 90))),
                    extra,
                )
                n += 1
        day += timedelta(days=1)
    for i in range(150):  # repeating events, some edited and skipped
        start = first + timedelta(days=random.randint(0, 3000), hours=9 + i % 8)
        rule = random.choice(
            ("FREQ=WEEKLY;BYDAY=MO,WE,FR", "FREQ=DAILY", "FREQ=MONTHLY;BYDAY=2TU", "FREQ=WEEKLY;INTERVAL=2")
        )
        exdate = start + timedelta(days=14)
        event(
            f"rep-{i}",
            f"Series {i}",
            start,
            start + timedelta(hours=1),
            [f"RRULE:{rule}", f"EXDATE:{stamp(exdate)}"],
        )
        moved = start + timedelta(days=28)  # one occurrence moved by an hour
        out.extend(
            [
                "BEGIN:VEVENT",
                f"UID:rep-{i}",
                f"DTSTAMP:{stamp(datetime(2026, 1, 1))}Z",
                f"RECURRENCE-ID:{stamp(moved)}",
                f"DTSTART:{stamp(moved + timedelta(hours=1))}",
                f"DTEND:{stamp(moved + timedelta(hours=2))}",
                f"SUMMARY:Series {i} (moved)",
                "END:VEVENT",
            ]
        )
    for i in range(300):  # yearly birthdays
        d = date(1980 + i % 30, 1 + i % 12, 1 + i % 28)
        event(f"bday-{i}", f"Birthday {i}", d, d + timedelta(days=1), ["RRULE:FREQ=YEARLY"], all_day=True)
    out.append("END:VCALENDAR")
    return "\r\n".join(out)


def ms(seconds: float) -> str:
    return f"{seconds * 1000:7.1f} ms"


def summary(times: list[float]) -> str:
    times = sorted(times)
    return f"median {ms(statistics.median(times))}, slowest {ms(times[-1])}"


def main() -> None:
    app = Application()
    app.set_flags(app.get_flags() | Gio.ApplicationFlags.NON_UNIQUE)
    started: list[int] = []
    report: list[str] = []

    def run():
        w, b = app.window, app.backend
        w.set_default_size(1280, 800)
        w.begin([])  # past the welcome page, which would be there instead of the calendar
        w.config["show-year-view"] = True
        w.apply_settings()
        if os.environ.get("DIN_NO_PREFETCH"):  # to compare with working ahead turned off
            b.prefetch = lambda years, busy_days=False: None
        uid = b.add_local_calendar("Benchmark", "#3584e4")
        cal = b.connect_calendar_sync(uid)
        text = big_calendar()
        t = clock.perf_counter()
        count = b.plan_import(uid, text)()
        report.append(f"import {count} events ({len(text) / 1e6:.1f} MB): {ms(clock.perf_counter() - t)}")

        # Loading: what happens at every start, and whenever the calendar service
        # sends everything again (a sync): store and index all the components.
        def wait_loaded():
            if len(cal.items) < count:
                return GLib.SOURCE_CONTINUE
            comps = [c for group in cal.items.values() for c, _ev in group.values()]
            t = clock.perf_counter()
            cal.items.clear()
            cal.expansions.clear()
            cal.event_days.clear()
            cal.index = None
            b._store(cal, comps)
            report.append(f"load {len(comps)} stored items (startup, sync): {ms(clock.perf_counter() - t)}")
            GLib.timeout_add(500, navigate)
            return GLib.SOURCE_REMOVE

        def navigate():
            if os.environ.get("DIN_PROFILE"):
                import cProfile
                import pstats

                name = os.environ["DIN_PROFILE"]
                w.stack.set_visible_child_name(name)
                w.go_to(TODAY)
                profile = cProfile.Profile()
                profile.enable()
                for step in (1, 1, 1, -1, -1, -1):
                    w.step(step)
                profile.disable()
                pstats.Stats(profile).sort_stats("cumulative").print_stats(22)
                app.quit()
                return GLib.SOURCE_REMOVE
            # At a person's pace (a click every 150 ms), so Din has idle moments to
            # work ahead, as it does in real use.
            plan = [
                (name, step)
                for name in ("day", "week", "month", "year", "agenda")
                for step in (None,) + (1, 1, 1, 1, 1, -1, -1, -1, -1, -1) * 2
            ]
            times: dict = {}

            def next_step():
                if not plan:
                    for name, ts in times.items():
                        report.append(f"{name:>6}: next/previous period: {summary(ts)}")
                    GLib.timeout_add(800, draw)
                    return GLib.SOURCE_REMOVE
                name, step = plan.pop(0)
                if step is None:  # switch to the view, starting today
                    w.stack.set_visible_child_name(name)
                    w.go_to(TODAY)
                else:
                    t = clock.perf_counter()
                    w.step(step)
                    times.setdefault(name, []).append(clock.perf_counter() - t)
                GLib.timeout_add(150, next_step)
                return GLib.SOURCE_REMOVE

            GLib.timeout_add(150, next_step)
            return GLib.SOURCE_REMOVE

        drawn = ["week", "month", "year", "day"]

        def draw():
            """A frame of each view, drawn the way GTK does, at 1× and 2× (HiDPI)."""
            if not drawn:
                return change()
            name = drawn[0]
            if w.stack.get_visible_child_name() != name:  # show it, and measure once laid out
                w.stack.set_visible_child_name(name)
                w.go_to(TODAY)
                GLib.timeout_add(600, draw)
                return GLib.SOURCE_REMOVE
            drawn.pop(0)
            view = w.views[name]
            canvas = getattr(view, "grid", None) or getattr(view, "canvas", None) or view
            width, height = canvas.get_width(), canvas.get_height()
            if not width or not height:
                sys.exit(f"The {name} view isn't on screen, so its times would mean nothing.")
            if os.environ.get("DIN_PROFILE_DRAW") == name:  # where a frame's time goes
                import cProfile
                import pstats

                surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, width, height)
                profile = cProfile.Profile()
                profile.enable()
                for _ in range(10):
                    canvas.draw(cairo.Context(surface), width, height)
                profile.disable()
                pstats.Stats(profile).sort_stats("tottime").print_stats(16)
            for scale in (1, 2):
                times = []
                for _ in range(15):
                    surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, width * scale, height * scale)
                    cr = cairo.Context(surface)
                    cr.scale(scale, scale)
                    t = clock.perf_counter()
                    canvas.draw(cr, width, height)
                    surface.flush()
                    times.append(clock.perf_counter() - t)
                report.append(f"{name:>6}: draw a frame {width}×{height} at {scale}×: {summary(times)}")
            GLib.idle_add(draw)
            return GLib.SOURCE_REMOVE

        def change():
            """From saving a changed event until every view and list has it."""
            w.stack.set_visible_child_name("week")
            w.go_to(TODAY)
            times: list[float] = []
            since = [0.0]

            def save():
                week = datetime.combine(TODAY, datetime.min.time())
                occ = next(
                    o for o in b.occurrences(week, week + timedelta(days=7)) if o.event.uid.startswith("one-")
                )
                op = b.plan_save(occ, replace(occ.event, title=f"Changed {len(times)}"), "all")
                since[0] = clock.perf_counter()
                b.run(op, lambda *_args: None)
                return GLib.SOURCE_REMOVE

            def shown(*_args):  # after the window's own handler
                if not since[0]:
                    return
                times.append(clock.perf_counter() - since[0])
                since[0] = 0.0
                if len(times) < 12:
                    GLib.timeout_add(300, save)
                else:
                    b.disconnect(handler)
                    report.append(f"change an event until it shows: {summary(times)}")
                    GLib.timeout_add(300, type_search)

            handler = b.connect_after("changed", shown)
            GLib.timeout_add(1500, save)
            return GLib.SOURCE_REMOVE

        def type_search():
            """From the last letter until the results are there."""
            words = ["me", "mee", "meeting", "meeting 7", "series", "m", "birthday", "metings"]
            times: list[float] = []
            w.search_bar.set_search_mode(True)

            def next_word():
                if not words:
                    w.search_bar.set_search_mode(False)
                    report.append(f"search from typing until the results show: {summary(times)}")
                    GLib.timeout_add(300, finish)
                    return GLib.SOURCE_REMOVE
                word, before = words.pop(0), w.search_page.results.get_first_child()
                t = clock.perf_counter()
                w.search_entry.set_text(word)

                def look():
                    first = w.search_page.results.get_first_child()
                    empty = w.search_page.stack.get_visible_child_name() == "empty"
                    if first in (None, before) and not empty:
                        return GLib.SOURCE_CONTINUE
                    times.append(clock.perf_counter() - t)
                    GLib.timeout_add(500, next_word)
                    return GLib.SOURCE_REMOVE

                GLib.timeout_add(1, look)
                return GLib.SOURCE_REMOVE

            GLib.timeout_add(500, next_word)
            return GLib.SOURCE_REMOVE

        def finish():
            t = clock.perf_counter()
            results = b.search("Meeting 77", datetime.now())
            report.append(f'search ("Meeting 77", {len(results)} found): {ms(clock.perf_counter() - t)}')
            rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024
            report.append(f"memory (peak): {rss:.0f} MB")

            def now_mb() -> float:
                with open("/proc/self/statm") as f:
                    return int(f.read().split()[1]) * os.sysconf("SC_PAGE_SIZE") / 2**20

            import gc

            def tidy() -> None:  # freed memory goes back to the system, so it isn't counted
                gc.collect()
                ctypes.CDLL(None).malloc_trim(0)

            tidy()
            before = now_mb()
            instances = sum(
                len(e.instances)
                for c in b.calendars.values()
                for years in c.expansions.values()
                for e in years.values()
            )
            for c in b.calendars.values():
                c.expansions.clear()
                c.event_days.clear()
                c.busy.clear()
            tidy()
            report.append(
                f"memory now: {before:.0f} MB, of which repeating events worked out "
                f"({instances} instances kept): {before - now_mb():.0f} MB"
            )
            print("\n".join(report), flush=True)
            app.quit()
            return GLib.SOURCE_REMOVE

        GLib.timeout_add(200, wait_loaded)
        return GLib.SOURCE_REMOVE

    def once(*_args):
        if not started:  # opening dialogs activates the app again
            started.append(1)
            GLib.idle_add(run)

    app.connect("activate", once)
    app.run([])


main()
