# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Week and day views: an all-day header above a scrollable 24-hour grid."""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from gi.repository import Gdk, GLib, Gtk

from .. import worldclock
from ..i18n import N_, _, ngettext, pgettext
from ..layout import MIN_BLOCK, DragState, assign_lanes, layout_columns
from ..model import ical, otherdates
from ..model.dates import date_format, fmt_day
from ..model.models import Event, Occurrence, TaskMark, days_covered, overlaps
from . import workhours
from .canvas import TOUCH_REACH, Canvas, keep_scroll_on_focus
from .draw import (
    GHOST,
    RADIUS,
    TASK_BOX,
    chip_text_x,
    dashed_rect,
    event_bar,
    event_chip,
    faded,
    fill_rect,
    fmt_hour,
    fmt_length,
    fmt_time,
    fmt_time_range,
    focus_ring,
    handle,
    hline,
    is_weekend,
    lifted_shadow,
    line_height,
    spoken_day,
    stroke_rect,
    symbolic_icon,
    task_bar,
    text,
    text_width,
    vline,
    warning_badge,
    week_number,
    week_start,
)
from .motion import glide_to, heading_to

KEY_STEP = timedelta(minutes=30)  # arrow keys move the focused time by this much
MIN_ZOOM, MAX_ZOOM = 0.5, 4.0  # how short or tall hours can be, times the usual height
NARROW_DAYS = 3  # days the week view shows below 550sp
ZOOM_STEP = 1.25  # one Ctrl+plus or Ctrl+minus
RESIZE_EDGE = 8  # px at the top and bottom of a block that act as the resize handles
HALF_HOURS_FROM = 80  # px an hour needs before half hours get a line
SCROLL_EDGE = 24  # px from the top or bottom where dragging scrolls the hours
SCROLL_STEP = 8  # px a frame
LANE_TOP = 4  # above the first all-day event
LANE_GAP = 2  # between all-day events


@dataclass
class Metrics:
    """Sizes derived from the theme's fonts, so large text gets room to grow."""

    hour_h: int
    gutter: int
    second_w: int  # width of the second time zone's hour labels (0 if off)
    name_h: int  # the days' names, numbers and weather, above the all-day events
    number_h: int  # a day's number, in a circle when it's today
    lane_h: int
    caption_h: int
    weather_h: int = 0  # the weather line under the day numbers (0 if off)
    base_h: int = 56  # an hour's height at zoom 1
    # Narrow windows: the second time zone's labels go under yours, in one column,
    # instead of a column of their own (second_w is then 0).
    stacked: bool = False


class TimeGridView(Gtk.Box):
    """kind "day" shows one day; kind "week" shows a week, or 3 or 4 days
    (Preferences), optionally without weekends."""

    def __init__(self, host, kind: str):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.host = host
        self.kind = kind
        self._anchor = date.today()
        self.target: date | datetime | None = None
        self.selected_keys: set = set()
        self.banners: list[Occurrence] = []
        self.timed: list[Occurrence] = []
        self.draft: Occurrence | None = None  # the event being added, while its form is open
        self._metrics: Metrics | None = None
        self._metrics_key = None  # what the metrics were measured with

        name = _("Day") if kind == "day" else _("Week")
        self.header = _Header(host, self, _("{view}, all-day events").format(view=name))
        self.grid = _Grid(host, self, name)
        self.scroller = Gtk.ScrolledWindow(
            hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True, css_classes=["hours"]
        )
        self.scroller.set_child(self.grid)
        # Full height when there's room; on very short windows the all-day events
        # scroll, so the hours stay visible down to 360x294.
        self.header_scroller = Gtk.ScrolledWindow(
            hscrollbar_policy=Gtk.PolicyType.NEVER, propagate_natural_height=True, child=self.header
        )
        keep_scroll_on_focus(self.scroller)
        keep_scroll_on_focus(self.header_scroller)
        self.append(self.header_scroller)
        self.append(Gtk.Separator())
        self.append(self.scroller)

        # Start around the working day (or now, if earlier), and keep the scroll
        # position when switching views: GTK resets it while the view is hidden.
        self._scroll_hours: float = max(0, min(datetime.now().hour - 1, 7))  # the time at the top
        self._restoring = True
        adj = self.scroller.get_vadjustment()
        adj.connect("value-changed", self._remember_scroll)
        self._restore_tick = 0  # runs in each frame until the position is back
        self.scroller.connect("map", lambda *_args: self._begin_restoring())
        self.scroller.connect("unmap", lambda *_args: self._stop_restoring())

    # -- interface shared with MonthView ------------------------------------

    def set_anchor(self, d: date) -> None:
        self._anchor = d
        self._redraw()

    def set_target(self, target) -> None:
        self.target = target
        self._redraw()

    def set_selected(self, keys) -> None:
        self.selected_keys = set(keys)
        self._redraw()

    def set_draft(self, times: tuple[datetime, datetime] | None) -> None:
        self.draft = Occurrence(Event("", *times), *times) if times else None
        self._redraw()

    def set_occurrences(self, occs: list[Occurrence]) -> None:
        self.banners = [o for o in occs if o.is_banner]
        self.timed = [o for o in occs if not o.is_banner]
        page = (*self.dates(), self.host.hour_zoom)
        self.header.motion.change(page, self.banners)
        self.grid.motion.change(page, self.timed)
        self._redraw()

    def visible_range(self) -> tuple[datetime, datetime]:
        dates = self.dates()
        return (datetime.combine(dates[0], time()), datetime.combine(dates[-1] + timedelta(days=1), time()))

    def next_anchor(self, direction: int) -> date:
        """The anchor date one page before or after the current one."""
        if self.kind == "day":
            return self._anchor + timedelta(days=direction)
        if self.span() == 7:
            return self._anchor + timedelta(weeks=direction)
        dates = self.dates()
        d = dates[-1] + timedelta(days=1) if direction > 0 else dates[0] - timedelta(days=1)
        count = 0
        while True:  # step over as many (visible) days as the view shows
            if not (self.hide_weekends() and is_weekend(d)):
                count += 1
                if count == self.span():
                    return d if direction < 0 else dates[-1] + timedelta(days=1)
            d += timedelta(days=direction)

    def period_title(self) -> str:
        dates = self.dates()
        a, b = dates[0], dates[-1]
        if self.kind == "day":
            return a.strftime(date_format(N_("%a, %b %-d"))) if self.host.narrow else fmt_day(a)
        if a.month == b.month:  # "September 20 – 26"; translations may reorder the parts
            return _("{month} {start} – {end}").format(month=a.strftime("%B"), start=a.day, end=b.day)
        return f"{a.strftime(date_format(N_('%b %-d')))} – {b.strftime(date_format(N_('%b %-d')))}"

    def page_title(self) -> str:
        span = self.span()
        if self.kind == "day":
            return _("Day")
        return _("Week") if span == 7 else ngettext("{n} Day", "{n} Days", span).format(n=span)

    def tick(self) -> None:
        self.grid.queue_draw()

    def grab_focus(self) -> bool:
        return self.grid.grab_focus()

    def reveal(self, target) -> None:
        """Scroll so a keyboard-focused time is visible."""
        if not isinstance(target, datetime):
            return
        m = self.metrics()
        adj = self.scroller.get_vadjustment()
        y0 = (target.hour + target.minute / 60) * m.hour_h
        y1 = y0 + m.hour_h * KEY_STEP.total_seconds() / 3600
        top = heading_to(self, adj)
        if y0 < top:
            glide_to(self, adj, y0)
        elif y1 > top + adj.get_page_size():
            glide_to(self, adj, y1 - adj.get_page_size())

    def show_now(self) -> None:
        """Bring the current time into view, a third of the way down."""
        now, adj, hour_h = datetime.now(), self.scroller.get_vadjustment(), self.metrics().hour_h
        y = (now.hour + now.minute / 60) * hour_h
        if not adj.get_value() + hour_h / 2 < y < adj.get_value() + adj.get_page_size() - hour_h:
            glide_to(self, adj, y - adj.get_page_size() / 3)

    def zoom(self, factor: float, focus_y: float | None = None) -> None:
        """Make the hours taller or shorter, keeping the time at focus_y (in the
        visible part; the middle if None) in place: under the fingers or pointer."""
        adj = self.scroller.get_vadjustment()
        if focus_y is None:
            focus_y = adj.get_page_size() / 2
        m = self.metrics()
        at = (adj.get_value() + focus_y) / m.hour_h
        zoom = _clamp_zoom(self.host.hour_zoom * factor)
        # Zooming out stops where the whole day fills the view (see metrics).
        zoom = round(max(zoom, self._fill_hour_h() / m.base_h), 3)  # rounded: resetting gives exactly 1
        if zoom == self.host.hour_zoom or (factor < 1 and m.hour_h <= self._fill_hour_h()):
            return
        self.host.set_hour_zoom(zoom)
        m = self.metrics()
        self.grid.set_content_height(24 * m.hour_h + 1)
        # The scroll range grows at the next layout; allow the new position now.
        adj.set_upper(max(adj.get_upper(), 24 * m.hour_h + 1))
        adj.set_value(at * m.hour_h - focus_y)
        self._redraw()

    def _fill_hour_h(self) -> int:
        """The hour height at which a whole day exactly fills the visible part."""
        return math.ceil(max(0, self.scroller.get_height()) / 24)

    # -- helpers for the child canvases -------------------------------------

    @property
    def drag(self) -> DragState | None:
        """What's being dragged, in the all-day row or the hours: both draw it, since it
        can go from one to the other."""
        for canvas in (self.header, self.grid):
            if canvas._move and canvas._move.active:
                return canvas._move
        return None

    @property
    def dragging(self) -> bool:
        return self.header.dragging or self.grid.dragging

    def finish_nudge(self) -> None:
        self.header.finish_nudge()
        self.grid.finish_nudge()

    def cancel_drag(self) -> bool:
        return self.header.cancel_drag() or self.grid.cancel_drag()

    def show_drag(self) -> None:
        self._redraw()

    def metrics(self) -> Metrics:
        theme, w = self.host.theme, self.grid
        fonts = [theme.font(style) for style in ("caption", "draw-tiny", "draw-day")]
        noon, second_zone = fmt_hour(12), self.host.config["second-timezone"] or None
        # Measuring text is slow and this runs for every drawn frame and hit test,
        # so only measure again when the fonts, clock format or settings change.
        zoom, weather = self.host.hour_zoom, self.host.weather.enabled
        fill = self._fill_hour_h()
        width = self.get_width()
        key = (tuple(f.to_string() for f in fonts), noon, second_zone, zoom, weather, fill, width)
        if key == self._metrics_key and self._metrics:
            return self._metrics
        self._metrics_key = key
        caption_font, tiny_font, day_font = fonts
        caption = line_height(w, caption_font)
        weather_h = caption + 2 if weather else 0
        number_h = max(36, line_height(w, day_font) + 8)  # today's circle
        name_h = caption + 2 + number_h + weather_h + 8
        label_w = text_width(w, noon, tiny_font)
        second_w, stacked = 0, False
        gutter = max(64, label_w + 18)
        if second_zone:
            # Zones half an hour off (India, say) label their hours with minutes.
            on_the_half = any(
                worldclock.time_in(second_zone, datetime(2000, month, 1, 12)).minute for month in (1, 7)
            )
            widest = fmt_time(datetime(2000, 1, 1, 12, 30)) if on_the_half else noon
            second_w = text_width(w, widest, tiny_font) + 18
            # Two columns of hours take too much of a narrow window: stack them.
            if width and gutter + second_w > width / 6:
                stacked = True
                gutter = max(gutter, second_w)
                second_w = 0
            else:
                gutter += second_w
        base_h = max(56, 3 * caption + 12)
        # Never shorter than a day that fills the visible part: zoomed out, the day
        # would end above the bottom of the window, with nothing under 11 PM.
        m = Metrics(
            hour_h=max(round(base_h * zoom), fill),
            gutter=gutter,
            second_w=second_w,
            weather_h=weather_h,
            base_h=base_h,
            stacked=stacked,
            name_h=name_h,
            number_h=number_h,
            lane_h=caption + 8 + LANE_GAP,
            caption_h=caption,
        )
        if m != self._metrics:
            self._metrics = m
            # Heights depend on the fonts; resize outside of drawing.
            GLib.idle_add(self._apply_metrics)
        return m

    def _apply_metrics(self) -> bool:
        self.grid.set_content_height(24 * self._metrics.hour_h + 1)
        self.header.relayout()
        return GLib.SOURCE_REMOVE

    def span(self) -> int:
        if self.kind == "day":
            return 1
        span = self.host.config["week-span"]
        return min(span, NARROW_DAYS) if self.host.narrow else span  # narrow windows: 3 days

    def hide_weekends(self) -> bool:
        return self.kind != "day" and self.host.config["hide-weekends"]

    def dates(self) -> list[date]:
        if self.kind == "day":
            return [self._anchor]
        if self.span() == 7:
            start = week_start(self._anchor)
            days = [start + timedelta(days=i) for i in range(7)]
            return [d for d in days if not is_weekend(d)] if self.hide_weekends() else days
        days, d = [], self._anchor
        if self.hide_weekends():
            while is_weekend(d):
                d += timedelta(days=1)
        while len(days) < self.span():
            if not (self.hide_weekends() and is_weekend(d)):
                days.append(d)
            d += timedelta(days=1)
        return days

    @property
    def days(self) -> int:
        return len(self.dates())

    def col_width(self, width: float) -> float:
        return (width - self.metrics().gutter) / self.days

    def col_at(self, x: float, width: float) -> int:
        gutter = self.metrics().gutter
        return max(0, min(self.days - 1, int((x - gutter) / self.col_width(width))))

    def _redraw(self) -> None:
        self.header.relayout()
        self.header.queue_draw()
        self.grid.queue_draw()

    def _remember_scroll(self, adj) -> None:
        if not self._restoring:
            self._scroll_hours = adj.get_value() / self.metrics().hour_h

    def _begin_restoring(self) -> None:
        self._stop_restoring()
        self._restore_tick = self.scroller.add_tick_callback(self._restore_scroll)

    def _stop_restoring(self) -> None:
        """Hidden, maybe before it was laid out: that wouldn't come, and the callback
        would go on in every frame for as long as the view stays hidden."""
        self._restoring, self._settled = True, 0
        if self._restore_tick:
            self.scroller.remove_tick_callback(self._restore_tick)
            self._restore_tick = 0

    def _restore_scroll(self, _widget, _clock) -> bool:
        """Runs each frame after the view is shown, until the layout has settled.

        GTK resets the scroll position while a view is hidden and re-laid out,
        so re-apply the remembered position (or the start of the working day).
        """
        adj = self.scroller.get_vadjustment()
        hour_h = self.metrics().hour_h
        if adj.get_upper() < 24 * hour_h:
            return GLib.SOURCE_CONTINUE  # not laid out yet
        adj.set_value(self._scroll_hours * hour_h)
        self._settled += 1
        if self._settled < 3:
            return GLib.SOURCE_CONTINUE
        self._settled = self._restore_tick = 0
        self._restoring = False
        return GLib.SOURCE_REMOVE


def _clamp_zoom(zoom: float) -> float:
    return min(MAX_ZOOM, max(MIN_ZOOM, zoom))


def _key_target(view: TimeGridView, direction: str) -> datetime:
    """The next keyboard-focused time slot."""
    target = view.target
    dates = view.dates()
    if not isinstance(target, datetime):
        day = target if isinstance(target, date) and target in dates else dates[0]
        return datetime.combine(day, time(9))
    if direction in ("left", "right"):
        day = target.date() + timedelta(days=-1 if direction == "left" else 1)
        while view.hide_weekends() and is_weekend(day):
            day += timedelta(days=-1 if direction == "left" else 1)
        return datetime.combine(day, target.time())
    moved = target + (KEY_STEP if direction == "down" else -KEY_STEP)
    return target if moved.date() != target.date() else moved  # stay within the day


class _Header(Canvas):
    """Day names plus lanes of all-day and multi-day events."""

    def __init__(self, host, view: TimeGridView, name: str):
        super().__init__(host, name)
        self.view = view
        self.set_vexpand(False)
        self._items: list[tuple[Occurrence, int, int, int]] = []
        self._lifted: list[Occurrence] = []  # events being dragged, where they'd land
        self._lanes = 1

    def relayout(self) -> None:
        dates = self.view.dates()
        column = {d: i for i, d in enumerate(dates)}
        drag = self.view.drag
        self._lifted = [o for o in drag.previews() if o.is_banner] if drag else []
        banners = self.view.banners + self._lifted
        if drag and drag.mode != "move":  # resized in place
            keys = {o.key for o in drag.lifted}
            banners = [o for o in self.view.banners if o.key not in keys] + self._lifted
        spans = []
        for occ in banners:
            cols = [column[d] for d in days_covered(occ.start, occ.end) if d in column]
            if cols:
                spans.append((occ, min(cols), max(cols)))
        self._items, lanes = assign_lanes(spans)
        self._lanes = max(lanes, 1)
        if self.view._metrics:
            m = self.view._metrics
            self.set_content_height(m.name_h + self._lanes * m.lane_h + LANE_TOP + 2)

    def draw(self, cr, w, h):
        pal, m = self.palette(), self.view.metrics()
        caption, caption_heading = self.theme.font("caption"), self.theme.font("caption-heading")
        title, tiny = self.theme.font("draw-day"), self.theme.font("draw-tiny")
        cw = self.view.col_width(w)
        today = date.today()
        target = self.view.target
        target_day = target if type(target) is date else None
        day_name_h, num_h = m.caption_h, m.number_h
        fill_rect(cr, 0, m.name_h, w, h - m.name_h, pal.view)  # the all-day row
        hline(cr, 0, w, m.name_h, pal.line)

        # Translators: the label of the all-day row, in a narrow column; keep it short.
        text(
            cr,
            self,
            pgettext("all-day row", "All day"),
            0,
            m.name_h + LANE_TOP,
            m.gutter - 8,
            m.lane_h - LANE_GAP,
            pal.dim,
            font=tiny,
            align="right",
        )
        second = self.host.config["second-timezone"]
        if second:  # which column (or line, when stacked) of hours is which
            here = worldclock.abbreviation(ical.local_tzid())
            there = worldclock.abbreviation(second)
            y = m.name_h - m.caption_h - 6
            if m.stacked:  # yours above, the other zone's under it, like the hours
                text(
                    cr,
                    self,
                    here,
                    0,
                    y - m.caption_h,
                    m.gutter - 8,
                    m.caption_h,
                    pal.dim,
                    font=tiny,
                    align="right",
                )
                text(
                    cr,
                    self,
                    there,
                    0,
                    y,
                    m.gutter - 8,
                    m.caption_h,
                    pal.dim,
                    font=tiny,
                    align="right",
                )
            else:
                text(
                    cr,
                    self,
                    here,
                    m.second_w,
                    y,
                    m.gutter - m.second_w - 8,
                    m.caption_h,
                    pal.dim,
                    font=tiny,
                    align="right",
                )
                text(
                    cr,
                    self,
                    there,
                    0,
                    y,
                    m.second_w - 8,
                    m.caption_h,
                    pal.dim,
                    font=tiny,
                    align="right",
                )
        if self.host.config["week-numbers"]:
            dates = self.view.dates()
            weeks = sorted({week_number(d) for d in dates})
            label = (
                _("Week {n}").format(n=weeks[0])
                if len(weeks) == 1
                else _("Weeks {first}–{last}").format(first=weeks[0], last=weeks[-1])
            )
            text(
                cr,
                self,
                label,
                4,
                0,
                m.gutter - 12,
                day_name_h * 2 + 6,
                pal.dim,
                font=tiny,
                align="right",
                valign="top",
            )
        for c, d in enumerate(self.view.dates()):
            x = m.gutter + c * cw
            if d == target_day and self.has_focus():
                fill_rect(cr, x, m.name_h, cw, h - m.name_h, pal.accent_alpha(0.07))
            is_today = d == today
            text(
                cr,
                self,
                d.strftime("%a"),
                x,
                0,
                cw,
                day_name_h,
                pal.fg if is_today else pal.dim,
                font=caption_heading if is_today else caption,
                align="center",
            )
            num_y = day_name_h + 2
            if is_today:
                pill_w = max(num_h, text_width(self, str(d.day), title) + 12)
                fill_rect(cr, x + (cw - pill_w) / 2, num_y, pill_w, num_h, pal.accent_bg, num_h / 2)
            text(
                cr,
                self,
                str(d.day),
                x,
                num_y,
                cw,
                num_h,
                pal.accent_fg if is_today else pal.fg,
                font=title,
                align="center",
            )
            if kind := self.host.config["second-calendar"]:  # small, after the date
                tiny = self.theme.font("draw-tiny")
                other = otherdates.label(kind, d, month=d == self.view.dates()[0])
                number = max(num_h, text_width(self, str(d.day), title) + 12)
                other_x = x + (cw + number) / 2 + 4
                if text_width(self, other, tiny) > x + cw - other_x:
                    other = otherdates.label(kind, d).split(" ")[0]
                text(cr, self, other, other_x, num_y, x + cw - other_x, num_h, pal.dim, font=tiny)
            cond = self.host.weather.day(d) if m.weather_h else None
            if cond:  # the day's forecast: icon, high and low, centered under the date
                icon = m.caption_h
                label = cond.range_text
                tw = text_width(self, label, caption)
                if icon + 4 + tw > cw - 8:  # a narrow column: just the high
                    label = cond.temperature_text
                    tw = text_width(self, label, caption)
                wx = x + (cw - icon - 4 - tw) / 2
                wy = num_y + num_h + 2
                symbolic_icon(cr, self, cond.icon, wx, wy + (m.caption_h - icon) / 2, icon, pal.dim)
                text(cr, self, label, wx + icon + 4, wy, tw + 2, m.caption_h, pal.dim, font=caption)

        self._hits.clear()
        self.motion.begin()
        self.draw_box(cr, pal)
        drag = self.view.drag
        ghosts = {o.key for o in drag.lifted} if drag else set()
        days = self.view.dates()
        # What's being dragged goes over the rest.
        for occ, c0, c1, lane in sorted(
            self._items, key=lambda item: any(item[0] is o for o in self._lifted)
        ):
            x0 = m.gutter + c0 * cw + 2
            bw = (c1 - c0 + 1) * cw - 6
            y = m.name_h + LANE_TOP + lane * m.lane_h
            bh = m.lane_h - LANE_GAP
            up = any(occ is o for o in self._lifted)
            ghost = not up and occ.key in ghosts
            if not up:
                self._hits.add(x0, y, bw, bh, "occ", occ)
                (x0, y, bw, bh), opacity = self.motion.place(occ, (x0, y, bw, bh))
            else:
                opacity = 1.0
                self.motion.lifted(occ, (x0, y, bw, bh))
            if isinstance(occ, TaskMark):
                with faded(cr, opacity < 1, opacity):
                    task_bar(cr, self, x0, y, bw, bh, occ.event.title, caption_heading)
                continue
            selected = up or (occ.key in self.view.selected_keys and not ghost)
            look = self.host.look(occ)
            if up:
                lifted_shadow(cr, x0, y, bw, bh, pal)
            opacity *= GHOST if ghost else 0.6 if look == "declined" else 1
            with faded(cr, opacity < 1, opacity):
                event_bar(
                    cr,
                    self,
                    x0,
                    y,
                    bw,
                    bh,
                    occ.color,
                    occ.event.title,
                    selected,
                    caption_heading,
                    look=look,
                )
            if selected and not up and occ.event.all_day and not occ.event.readonly:
                if days[c0] == occ.start.date():
                    handle(cr, x0, y + bh / 2, pal)
                if days[c1] == (occ.end - timedelta(days=1)).date():
                    handle(cr, x0 + bw, y + bh / 2, pal)

        for occ, box, opacity in self.motion.leaving():
            with faded(cr, True, opacity):
                if isinstance(occ, TaskMark):
                    task_bar(cr, self, *box, occ.event.title, caption_heading)
                else:
                    event_bar(cr, self, *box, occ.color, occ.event.title, False, caption_heading)

        banners = [occ for occ, *_rest in self._items if not any(occ is o for o in self._lifted)]
        self.set_accessible_items(
            lambda: [
                (
                    ngettext("{n} all-day event", "{n} all-day events", len(banners)).format(n=len(banners)),
                    (0, m.name_h, w, h - m.name_h),
                    [self.host.spoken_event(o) for o in banners],
                )
            ]
        )
        if self.show_focus() and target_day in self.view.dates() and not self.view.selected_keys:
            c = self.view.dates().index(target_day)
            focus_ring(cr, m.gutter + c * cw, m.name_h, cw, h - m.name_h, pal)

    def _day_at(self, x) -> date | None:
        if x < self.view.metrics().gutter:
            return None
        return self.view.dates()[self.view.col_at(x, self.get_width())]

    def on_move(self, direction: str) -> None:
        dates = self.view.dates()
        target = self.view.target
        day = (
            target
            if type(target) is date and target in dates
            else (target.date() if isinstance(target, datetime) else dates[0])
        )
        if direction == "down":  # into the time grid
            self.view.grid.grab_focus()
            self.host.move_target(datetime.combine(day, time(9)))
            return
        if direction in ("left", "right"):
            day += timedelta(days=-1 if direction == "left" else 1)
        self.host.move_target(day)

    def on_press(self, x, y):
        d = self._day_at(x)
        if d is None:
            return
        if y < self.view.metrics().name_h:
            if self.view.kind != "day":
                self.host.select(None, d, self.press_mode)
                self.host.open_day(d)
            return
        _kind, occ, _box = self._hits.find(x, y)
        self.host.select(occ, d, self.press_mode)

    def on_click(self, x, y):
        if y < self.view.metrics().name_h:
            return
        _kind, occ, box = self._hits.find(x, y)
        if occ:
            self.open_occurrence(occ, x, box, Gtk.PositionType.BOTTOM)

    def on_double(self, x, y):
        self._move = None
        if y < self.view.metrics().name_h:
            return
        _kind, occ, _box = self._hits.find(x, y)
        if isinstance(occ, TaskMark):
            return  # its first click opened it already
        if occ:
            self.host.edit_occurrence(occ)
        elif d := self._day_at(x):
            start = datetime.combine(d, time())
            self.host.create_event(start, start + timedelta(days=1), True)

    def _edge(self, x, y) -> str | None:
        """Which end of a selected all-day event is under the pointer."""
        _kind, occ, box = self._hits.find(x, y)
        if not occ or not occ.event.all_day or occ.event.readonly or occ.key not in self.view.selected_keys:
            return None
        edge = min(TOUCH_REACH if self._touch else RESIZE_EDGE, box[2] / 4)
        dates = self.view.dates()
        if x < box[0] + edge and occ.start.date() >= dates[0]:
            return "start"
        if x >= box[0] + box[2] - edge and (occ.end - timedelta(days=1)).date() <= dates[-1]:
            return "end"
        return None

    def on_hover(self, x, y):
        if not self._move:
            self.set_cursor_from_name("ew-resize" if self._edge(x, y) else None)

    def day_at(self, x, y) -> date | None:
        return self._day_at(x)

    def day_anchor(self, x, day):
        return self.view.col_at(x, self.get_width())

    def on_drag_begin(self, x, y):
        occ, edge = self.occurrence_at(x, y), self._edge(x, y)
        self._move = None
        if occ and not isinstance(occ, TaskMark):
            column = self.view.col_at(x, self.get_width())
            self._move = DragState(occ, column, f"resize-{edge}" if edge else "move")

    def on_drag_update(self, x, y, dx, dy):
        m = self._move
        if not m:
            return
        dates = self.view.dates()  # columns may skip weekends
        m.days = (dates[self.view.col_at(x, self.get_width())] - dates[m.anchor]).days
        m.crossed = None
        if m.mode == "move":
            if y > self.get_height() and len(m.group) == 1:  # into the hours: it gets a time there
                adj, grid = self.view.scroller.get_vadjustment(), self.view.grid
                slot = grid._slot_at(x, y - self.get_height() + adj.get_value())
                if m.occ.event.all_day:
                    duration = self.host.default_duration()
                else:
                    duration = min(m.occ.end - m.occ.start, timedelta(hours=23))
                m.crossed = (slot, slot + duration)
            self.set_cursor_from_name(self.drag_cursor())
        self.drag_moved()

    def on_drag_end(self, x, y):
        self.drop()

    def show_drag(self) -> None:
        self.view.show_drag()

    def nudge_step(self, direction: str, resize: bool, more: bool) -> tuple[int, timedelta] | None:
        if direction in ("left", "right"):
            return (-1 if direction == "left" else 1), timedelta()
        return None


class _Grid(Canvas):
    """The 24-hour grid with timed events."""

    def __init__(self, host, view: TimeGridView, name: str):
        super().__init__(host, name)
        self.view = view
        self.set_content_height(24 * 56 + 1)
        # Hits carry (occurrence, whether its real start and end are in this block).
        self._create: list[datetime] | None = None  # drag-to-create: [anchor slot, current slot]
        self._scrolling = 0  # the frame clock's callback while dragging near the top or bottom
        self._pointer_y: float | None = None

        # Zoom: pinch (touchpad or screen), or Ctrl+scroll.
        pinch = Gtk.GestureZoom(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        pinch.connect("begin", lambda *_args: setattr(self, "_pinch_zoom", host.hour_zoom))
        pinch.connect("scale-changed", self._on_pinch)
        self.add_controller(pinch)
        scroll = Gtk.EventControllerScroll(flags=Gtk.EventControllerScrollFlags.VERTICAL)
        scroll.connect("scroll", self._on_scroll)
        self.add_controller(scroll)

    def _slot_at(self, x, y, day: date | None = None) -> datetime:
        if day is None:
            day = self.view.dates()[self.view.col_at(x, self.get_width())]
        snap = self.host.config["snap-minutes"]
        minutes = int(y / self.view.metrics().hour_h * 60) // snap * snap
        minutes = max(0, min(minutes, 24 * 60 - snap))
        return datetime.combine(day, time()) + timedelta(minutes=minutes)

    @staticmethod
    def _y(dt: datetime, day_start: datetime, m: Metrics) -> float:
        return (dt - day_start).total_seconds() / 3600 * m.hour_h

    def draw(self, cr, w, h):
        pal, m = self.palette(), self.view.metrics()
        caption, bold = self.theme.font("caption"), self.theme.font("caption-heading")
        tiny = self.theme.font("draw-tiny")
        cw = self.view.col_width(w)
        dates = self.view.dates()
        now = datetime.now()
        fill_rect(cr, 0, 0, w, h, pal.view)

        config = self.host.config
        if config["shade-work-hours"]:
            week = workhours.of(config)
            for c, d in enumerate(dates):
                x = m.gutter + c * cw
                if (hours := week[d.weekday()]) is None:
                    fill_rect(cr, x, 0, cw, h, pal.off)
                    continue
                start, end = (minutes / 60 for minutes in hours)
                fill_rect(cr, x, 0, cw, start * m.hour_h, pal.off)
                fill_rect(cr, x, end * m.hour_h, cw, (24 - end) * m.hour_h, pal.off)
        for hour in range(24):
            y = hour * m.hour_h
            if hour:
                hline(cr, m.gutter, w, y, pal.line)
            if m.hour_h >= HALF_HOURS_FROM:
                cr.save()
                cr.set_dash([1, 2])
                hline(cr, m.gutter, w, y + m.hour_h / 2, pal.line)
                cr.restore()
            if hour:
                text(
                    cr,
                    self,
                    fmt_hour(hour),
                    m.second_w,
                    y - m.caption_h / 2,
                    m.gutter - m.second_w - 8,
                    m.caption_h,
                    pal.dim,
                    font=tiny,
                    align="right",
                )
                second = self.host.config["second-timezone"]
                # Stacked under yours only when an hour has room for two lines.
                room = m.second_w or (m.stacked and m.hour_h >= 2 * m.caption_h + 4)
                if second and room:
                    other = worldclock.time_in(second, datetime.combine(dates[0], time(hour)))
                    label = fmt_hour(other.hour) if other.minute == 0 else fmt_time(other)
                    if m.stacked:
                        x, top, width = 0, y + m.caption_h / 2, m.gutter - 8
                    else:
                        x, top, width = 0, y - m.caption_h / 2, m.second_w - 8
                    text(
                        cr,
                        self,
                        label,
                        x,
                        top,
                        width,
                        m.caption_h,
                        pal.dim,
                        font=tiny,
                        align="right",
                    )
        for c in range(self.view.days):
            vline(cr, m.gutter + c * cw, 0, h, pal.line)

        target = self.view.target
        draft = self.view.draft  # stands where it was dragged, as long as its form is open
        free = not self.view.selected_keys and not draft
        if isinstance(target, datetime) and target.date() in dates and free:
            # The chosen time: where New Event and Paste put things.
            c = dates.index(target.date())
            y = self._y(target, datetime.combine(target.date(), time()), m)
            slot_h = m.hour_h * KEY_STEP.total_seconds() / 3600
            stroke_rect(cr, m.gutter + c * cw + 2, y, cw - 6, slot_h, pal.accent_bg, RADIUS, 2)

        timed = self.view.timed
        drag = self.view.drag
        lifted = [o for o in drag.previews() if not o.is_banner] if drag else []
        gone = {o.key for o in drag.lifted} if drag else set()  # from where they're drawn faded
        resizing = bool(drag) and drag.mode != "move"
        self.draw_box(cr, pal)
        landing = lifted[0] if lifted and lifted[0].event.uid == drag.occ.event.uid else None
        if self._create:
            first, last = sorted(self._create)
            landing = Occurrence(Event("", first, last), first, last + self._snap())
        if landing:
            self._draw_guides(cr, pal, w, landing, gone, m)

        self._hits.clear()
        self.motion.begin()
        handles = []  # of the selected events, drawn over everything
        min_h = MIN_BLOCK.total_seconds() / 3600 * m.hour_h
        shown = []
        for c, d in enumerate(dates):
            day_start = datetime.combine(d, time())
            day_end = day_start + timedelta(days=1)
            segs = [
                (o, max(o.start, day_start), min(o.end, day_end))
                for o in timed
                if o.start < day_end and (o.end > day_start or o.start >= day_start)
            ]
            shown.append((d, (m.gutter + c * cw, 0, cw, h), [o for o, _s, _e in segs]))
            for occ, s, e, col, ncols in layout_columns(segs):
                ghost = occ.key in gone  # its place, while it's being dragged
                if ghost and resizing:
                    continue
                sub_w = cw / ncols
                x, bw = m.gutter + c * cw + col * sub_w + 2, sub_w - (6 if ncols == 1 else 4)
                if occ.event.travel_minutes and s == occ.start:
                    self._draw_travel(cr, pal, occ, x, bw, day_start, tiny, m)
                y0 = self._y(s, day_start, m)
                y1 = max(self._y(e, day_start, m), y0 + min_h)
                box = (x, y0 + 1, bw, y1 - y0 - 2)
                if isinstance(occ, TaskMark):
                    self._draw_task(cr, box, occ, bold, m)
                    continue
                target_box = box
                box, opacity = self.motion.place(occ, box)
                look = self.host.look(occ)
                opacity *= GHOST if ghost else 0.6 if look == "declined" else 1
                with faded(cr, opacity < 1, opacity):
                    self._draw_block(
                        cr,
                        *box,
                        occ,
                        caption,
                        bold,
                        m.caption_h,
                        selected=occ.key in self.view.selected_keys and not ghost,
                        look=look,
                        alone=ncols == 1,
                    )
                self._hits.add(*target_box, "occ", (occ, s == occ.start, e == occ.end))
                if ghost:
                    continue
                if occ.key in self.view.selected_keys and not occ.event.readonly:
                    if s == occ.start:
                        handles.append((box[0] + box[2] / 2, box[1]))
                    if e == occ.end:
                        handles.append((box[0] + box[2] / 2, box[1] + box[3]))
        for hx, hy in handles:
            handle(cr, hx, hy, pal)

        self.set_accessible_items(
            lambda: [
                (
                    spoken_day(d, sum(not isinstance(o, TaskMark) for o in occs)),
                    box,
                    [self.host.spoken_event(o) for o in occs],
                )
                for d, box, occs in shown
            ]
        )
        for c, d in enumerate(dates):  # what's being dragged, over everything
            day_start = datetime.combine(d, time())
            day_end = day_start + timedelta(days=1)
            segs = [
                (o, max(o.start, day_start), min(o.end, day_end))
                for o in lifted
                if overlaps(o.start, o.end, day_start, day_end)
            ]
            for occ, s, e, col, ncols in layout_columns(segs):
                sub_w = cw / ncols
                y0 = self._y(s, day_start, m)
                y1 = max(self._y(e, day_start, m), y0 + min_h)
                box = (m.gutter + c * cw + col * sub_w + 2, y0 + 1, sub_w - 6, y1 - y0 - 2)
                self.motion.lifted(occ, box)
                lifted_shadow(cr, *box, pal)
                self._draw_block(cr, *box, occ, caption, bold, m.caption_h, selected=True)
        for occ, box, opacity in self.motion.leaving():
            with faded(cr, True, opacity):
                if isinstance(occ, TaskMark):
                    task_bar(cr, self, *box, occ.event.title, bold)
                else:
                    self._draw_block(cr, *box, occ, caption, bold, m.caption_h)
        new = landing if self._create else draft
        for c, d in enumerate(dates if new else []):
            day_start = datetime.combine(d, time())
            day_end = day_start + timedelta(days=1)
            if overlaps(new.start, new.end, day_start, day_end):
                y0 = self._y(max(new.start, day_start), day_start, m)
                y1 = max(self._y(min(new.end, day_end), day_start, m), y0 + min_h)
                fill_rect(cr, m.gutter + c * cw + 2, y0 + 1, cw - 6, y1 - y0 - 2, pal.accent_bg, RADIUS)

        if now.date() in dates:
            c = dates.index(now.date())
            y = self._y(now, datetime.combine(now.date(), time()), m)
            cr.set_source_rgba(*pal.error)
            cr.rectangle(m.gutter + c * cw, y - 1, cw, 2)
            cr.fill()
            cr.arc(m.gutter + c * cw, y, 4, 0, 6.2832)
            cr.fill()

        if self.show_focus() and isinstance(target, datetime) and target.date() in dates and free:
            # Not while an event is selected: the arrow keys move that event then.
            c = dates.index(target.date())
            y = self._y(target, datetime.combine(target.date(), time()), m)
            focus_ring(cr, m.gutter + c * cw, y, cw, m.hour_h * KEY_STEP.total_seconds() / 3600, pal)

        if (badge := landing or draft) and badge.start.date() in dates:
            self._draw_badge(cr, pal, badge, w, m, len(lifted), caption)

    def _draw_guides(self, cr, pal, w, landing: Occurrence, moving: set, m: Metrics) -> None:
        """A line across the days where it would begin and end: solid where another event
        begins or ends at the same time."""
        others = {
            edge.time()
            for o in self.view.timed
            if o.key not in moving and not isinstance(o, TaskMark)
            for edge in (o.start, o.end)
        }
        for edge in (landing.start, landing.end):
            y = (edge.hour * 60 + edge.minute) / 60 * m.hour_h
            if edge == landing.end and not y:
                y = 24 * m.hour_h  # midnight
            cr.save()
            meets = edge.time() in others
            if not meets:
                cr.set_dash([4, 3])
            cr.set_line_width(2 if meets else 1)
            cr.set_source_rgba(*pal.accent_bg)
            cr.move_to(m.gutter, round(y) + (0 if meets else 0.5))
            cr.line_to(w, round(y) + (0 if meets else 0.5))
            cr.stroke()
            cr.restore()

    def _draw_badge(self, cr, pal, landing: Occurrence, w, m: Metrics, count: int, font) -> None:
        """When it would be, above it: "Copy · Fri · 4:00 – 5:00 PM · 2 events"."""
        drag = self.view.drag
        parts = [_("Copy")] if drag and drag.copy and not drag.new else []
        if self.view.days > 1:
            parts.append(landing.start.strftime("%a"))
        parts.append(fmt_time_range(landing.start, landing.end))
        if not drag or drag.new or drag.mode != "move":
            parts.append(fmt_length(landing.end - landing.start))
        if count > 1:
            parts.append(ngettext("{n} event", "{n} events", count).format(n=count))
        label = " · ".join(parts)
        bw, bh = text_width(self, label, font) + 25, m.caption_h + 10
        dates = self.view.dates()
        x = m.gutter + dates.index(landing.start.date()) * self.view.col_width(w) + 2
        x = min(x, w - bw - 4)
        top = self.view.scroller.get_vadjustment().get_value() + 4
        start = datetime.combine(landing.start, time())
        y = max(top, self._y(landing.start, start, m) - bh - 6)
        fill_rect(cr, x - 1, y - 1, bw + 2, bh + 2, pal.view, bh / 2 + 1)  # apart from what it covers
        fill_rect(cr, x, y, bw, bh, pal.accent_bg, bh / 2)
        text(cr, self, label, x, y, bw, bh, pal.accent_fg, font=font, align="center")

    def _snap(self) -> timedelta:
        return timedelta(minutes=self.host.config["snap-minutes"])

    def _draw_travel(self, cr, pal, occ: Occurrence, x, w, day_start, font, m: Metrics) -> None:
        """A dashed outline for the travel time before an event, with how long it
        takes where there's room."""
        travel = timedelta(minutes=occ.event.travel_minutes)
        y0 = max(0.0, self._y(occ.start - travel, day_start, m))
        y1 = self._y(occ.start, day_start, m) + 1
        if y1 - y0 < 2:
            return
        cr.save()  # open at the bottom, where the event begins
        cr.rectangle(x - 1, y0 - 1, w + 2, y1 - y0 + 1)
        cr.clip()
        dashed_rect(cr, x, y0, w, y1 - y0 + 2 * RADIUS, pal.edge)
        cr.restore()
        lh = m.caption_h
        if y1 - y0 >= lh + 2:
            minutes = occ.event.travel_minutes
            label = (
                ngettext("Travel · {n} min", "Travel · {n} min", minutes).format(n=minutes)
                if minutes < 60
                else _("Travel · {n} h").format(n=f"{minutes / 60:g}")
            )
            text(cr, self, label, chip_text_x(x), y0, w - 21, y1 - y0, pal.dim, font=font)

    def _draw_task(self, cr, box, occ: TaskMark, font, m: Metrics) -> None:
        """A task at the time it's due: as tall as an all-day one, however tall the hours are."""
        x, y, w, h = box
        box = (x, y, w, min(h, m.lane_h - LANE_GAP))
        self._hits.add(*box, "occ", (occ, False, False))  # it has no edges to drag
        box, opacity = self.motion.place(occ, box)
        label = _("{title}, {time}").format(title=occ.event.title, time=fmt_time(occ.start))
        if text_width(self, label, font) > w - TASK_BOX - 17:  # the title alone, rather than half a time
            label = occ.event.title
        with faded(cr, opacity < 1, opacity):
            task_bar(cr, self, *box, label, font)

    def _draw_block(
        self, cr, x, y, w, h, occ: Occurrence, font, bold, lh, selected=False, look="", alone=False
    ):
        """alone: nothing beside it, so there's room for the repeat sign."""
        fg = event_chip(cr, self, x, y, w, h, occ.color, selected, look)
        declined = look == "declined"
        left, right = chip_text_x(x), x + w - 7
        one_line = h < 2 * lh + 8
        top = y + 5
        # Its place won't be open: a warning sign at the top right, and why, if there's room.
        badge = 0
        warning = self.host.place_warning(occ)
        if warning:
            badge = warning_badge(cr, self, x + w - 4, y if one_line else top, min(h, lh), fg)
        elif occ.is_instance and alone and not one_line:
            symbolic_icon(cr, self, "media-playlist-repeat-symbolic", x + w - 18, y + 6, 12, (*fg[:3], 0.7))
            badge = 14
        if one_line:
            title_w = min(text_width(self, occ.event.title, bold), right - left - badge)
            text(cr, self, occ.event.title, left, y, title_w, h, fg, font=bold, strike=declined)
            rest = right - badge - left - title_w
            if rest > 24:
                text(cr, self, f", {fmt_time(occ.start)}", left + title_w, y, rest, h, fg, font=font)
            return
        # Title, then as many detail lines as fit, each ellipsized on its own.
        narrow = self.host.narrow and self.view.days > 1  # just when it starts
        when = fmt_time(occ.start) if narrow else fmt_time_range(occ.start, occ.end)
        lines = [(occ.event.title, bold), (when, font)]
        if occ.event.location:
            lines.append((occ.event.location, font))
        if warning:
            lines.append((warning, bold))
        for n, (line, line_font) in enumerate(lines):
            if top + lh > y + h - 2:
                break
            width = right - left - (badge if n == 0 else 0)
            text(cr, self, line, left, top, width, lh, fg, font=line_font, valign="top", strike=declined)
            top += lh

    # -- keyboard -----------------------------------------------------------

    def on_move(self, direction: str) -> None:
        self.host.move_target(_key_target(self.view, direction))

    # -- pointer ------------------------------------------------------------

    def _hit(self, x, y) -> tuple[Occurrence | None, str | None]:
        """The event under the pointer, and which of its edges can be dragged there:
        "start", "end" or None."""
        if self._touch:  # a finger takes hold of a picked-up event's handles from around them
            for bx, by, bw, bh, _kind, (occ, starts, ends) in reversed(self._hits.items):
                if occ.key not in self.view.selected_keys or not bx <= x < bx + bw:
                    continue
                inside = min(TOUCH_REACH, bh / 4)
                if ends and by + bh - inside <= y < by + bh + TOUCH_REACH:
                    return occ, "end"
                if starts and by - TOUCH_REACH <= y < by + inside:
                    return occ, "start"
        _kind, payload, box = self._hits.find(x, y, reverse=True)  # topmost first
        if not payload:
            return None, None
        occ, starts, ends = payload
        # A short event keeps its middle for moving it.
        edge = min(RESIZE_EDGE, box[3] / 4)
        if ends and y >= box[1] + box[3] - edge:
            return occ, "end"
        if starts and y < box[1] + edge:
            return occ, "start"
        return occ, None

    def picked_at(self, x, y) -> bool:
        occ, _edge = self._hit(x, y)
        return occ is not None and occ.key in self.view.selected_keys

    def on_press(self, x, y):
        if x < self.view.metrics().gutter:
            return
        occ, _edge = self._hit(x, y)
        self.host.select(occ, self._slot_at(x, y), self.press_mode)

    def on_click(self, x, y):
        if x < self.view.metrics().gutter:
            return
        _kind, payload, box = self._hits.find(x, y, reverse=True)
        if payload:
            self.open_occurrence(payload[0], x, box)

    def on_double(self, x, y):
        self._create = self._move = None
        if x < self.view.metrics().gutter:
            return
        occ, _edge = self._hit(x, y)
        if isinstance(occ, TaskMark):
            return  # its first click opened it already
        if occ:
            self.host.edit_occurrence(occ)
        else:
            slot = self._slot_at(x, y)
            self.host.create_event(slot, None, False)

    def _visible_y(self, y: float) -> float:
        return y - self.view.scroller.get_vadjustment().get_value()

    def _on_pinch(self, gesture, scale) -> None:
        ok, _x, y = gesture.get_bounding_box_center()
        factor = _clamp_zoom(self._pinch_zoom * scale) / self.host.hour_zoom
        self.view.zoom(factor, self._visible_y(y) if ok else None)

    def _on_scroll(self, controller, _dx, dy) -> bool:
        if not controller.get_current_event_state() & Gdk.ModifierType.CONTROL_MASK:
            return False  # an ordinary scroll
        focus = None if self._pointer_y is None else self._visible_y(self._pointer_y)
        self.view.zoom(1.1**-dy, focus)
        return True

    def on_hover(self, x, y):
        self._pointer_y = y
        if self._move or self._create:
            return
        occ, edge = self._hit(x, y)
        self.set_cursor_from_name("ns-resize" if edge and not occ.event.readonly else None)

    def task_drag(self, task, x, y) -> DragState | None:
        slot = self._slot_at(max(x, self.view.metrics().gutter), y)
        occ = self.host.task_event(task, slot, slot + self.host.default_duration())
        return DragState(occ, slot, group=[occ], active=True, copy=True, new=True)

    def on_drag_begin(self, x, y):
        self._move = self._create = None
        if x < self.view.metrics().gutter:
            return
        occ, edge = self._hit(x, y)
        if isinstance(occ, TaskMark):
            return  # dragged as a task (see Canvas)
        slot = self._slot_at(x, y)
        if occ:
            mode = f"resize-{edge}" if edge and not occ.event.readonly else "move"
            if self._touch and mode != "move":  # taken hold of beside the edge: count from the edge
                box = next(
                    item
                    for item in self._hits.items
                    if item[5][0].key == occ.key and item[5][1 + (edge == "end")]
                )
                y = box[1] + box[3] - 1 if edge == "end" else box[1] + 1
                self._origin = (x, y)
            self._move = DragState(occ, slot, mode, least=self._snap())
        else:
            self._create = [slot, slot]

    def on_drag_update(self, x, y, dx, dy):
        if self._create:
            self._create[1] = self._slot_at(x, y, self._create[0].date())
            self.drag_moved(self._create[1], self.view.scroller.get_vadjustment().get_value())
            return
        m = self._move
        if not m:
            return
        if m.mode == "resize-end":
            m.shift = self._slot_at(x, y, m.anchor.date()) + self._snap() - m.occ.end
        elif m.mode == "resize-start":
            m.shift = self._slot_at(x, y, m.anchor.date()) - m.occ.start
        else:
            slot = self._slot_at(max(x, self.view.metrics().gutter), y)
            anchor = m.anchor
            m.days = (slot.date() - anchor.date()).days
            m.shift = datetime.combine(anchor, slot.time()) - anchor
            if self._held & Gdk.ModifierType.SHIFT_MASK:  # the same time, or the same day
                if abs(dx) > abs(dy):
                    m.shift = timedelta()
                else:
                    m.days = 0
            # Above the scrolled grid means over the all-day row: becomes all-day.
            m.crossed = None
            if y < self.view.scroller.get_vadjustment().get_value():
                m.shift = timedelta()
                if len(m.group) == 1:
                    day = datetime.combine(slot, time())
                    m.crossed = (day, day + timedelta(days=1))
            self.set_cursor_from_name(self.drag_cursor())
        self.drag_moved(self.view.scroller.get_vadjustment().get_value())  # its times stay in sight

    def on_drag_end(self, x, y):
        create, self._create = self._create, None
        self.drop()
        if create and create[0] != create[1]:
            a, b = sorted(create)
            self.host.create_event(a, b + self._snap(), False)

    def on_drag_stopped(self) -> None:
        self._create = None

    def show_drag(self) -> None:
        self.view.show_drag()

    def on_dragging(self) -> None:
        """Near the top or bottom of what's visible, the hours scroll along."""
        if not self._scrolling:
            self._scrolling = self.add_tick_callback(self._scroll_along)

    def _scroll_along(self, *_args) -> bool:
        if self._drag_offset is None:
            self._scrolling = 0
            return GLib.SOURCE_REMOVE
        adj = self.view.scroller.get_vadjustment()
        dx, dy = self._drag_offset
        before = adj.get_value()
        y = self._origin[1] + dy - before
        if y > adj.get_page_size() - SCROLL_EDGE:
            adj.set_value(before + SCROLL_STEP)
        elif 0 <= y < SCROLL_EDGE:
            adj.set_value(before - SCROLL_STEP)
        if adj.get_value() != before:
            self._drag_to(dx, dy + adj.get_value() - before)
        return GLib.SOURCE_CONTINUE

    def nudge_step(self, direction: str, resize: bool, more: bool) -> tuple[int, timedelta] | None:
        if direction in ("left", "right"):
            days = -1 if direction == "left" else 1
            return None if resize and not self.host.selected.event.all_day else (days, timedelta())
        step = timedelta(hours=1) if more else self._snap()
        return 0, -step if direction == "up" else step
