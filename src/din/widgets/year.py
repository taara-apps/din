# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Year view: twelve small months; days with events get a dot."""

from __future__ import annotations

from datetime import date, datetime, timedelta

from gi.repository import GLib, Gtk

from ..i18n import _, ngettext
from ..model.models import Occurrence
from .canvas import Canvas, Groups, Hits, keep_scroll_on_focus
from .draw import fill_rect, focus_ring, line_height, spoken_day, stroke_rect, text, week_start

MIN_MONTH_W = 196
SIDE, GAP_X = 24, 32  # the margin beside the months, and the space between them
DOT = 4  # the dot under a day with events


class YearView(Gtk.ScrolledWindow):
    def __init__(self, host):
        super().__init__(hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True)
        self.host = host
        self.canvas = _YearCanvas(host, self)
        self.set_child(self.canvas)
        keep_scroll_on_focus(self)
        self.anchor = date.today()
        self.target: date = self.anchor
        self.colors: dict[date, list[str]] = {}

    # -- interface shared with the other views --------------------------------

    def set_anchor(self, d: date) -> None:
        self.anchor = d
        self.canvas.queue_draw()

    def set_target(self, target) -> None:
        self.target = target.date() if isinstance(target, datetime) else target
        self.canvas.queue_draw()

    def set_selected(self, keys) -> None:
        pass  # individual events aren't shown

    def set_occurrences(self, occs: list[Occurrence]) -> None:
        pass  # the window gives days with events instead (set_busy_days): much less work

    def set_busy_days(self, colors: dict[date, list[str]]) -> None:
        """Days with events, and the colors of their calendars."""
        self.colors = colors
        self.canvas.queue_draw()

    def visible_range(self) -> tuple[datetime, datetime]:
        return (datetime(self.anchor.year, 1, 1), datetime(self.anchor.year + 1, 1, 1))

    def next_anchor(self, direction: int) -> date:
        year = self.anchor.year + direction
        return date(year, self.anchor.month, min(self.anchor.day, 28))

    def period_title(self) -> str:
        return str(self.anchor.year)

    def page_title(self) -> str:
        return _("Year")

    def tick(self) -> None:
        self.canvas.queue_draw()

    def grab_focus(self) -> bool:
        return self.canvas.grab_focus()

    def reveal(self, target) -> None:
        box = self.canvas.cell_box(target if isinstance(target, date) else target.date())
        if box:
            adj = self.get_vadjustment()
            y, h = box[1], box[3]
            if y < adj.get_value():
                adj.set_value(y)
            elif y + h > adj.get_value() + adj.get_page_size():
                adj.set_value(y + h - adj.get_page_size())


class _YearCanvas(Canvas):
    def __init__(self, host, view: YearView):
        super().__init__(host, _("Year"))
        self.view = view
        self._hits = Hits()
        self._height = 0

    def _metrics(self):
        title_h = line_height(self, self.theme.font("draw-date")) + 4
        names_h = line_height(self, self.theme.font("draw-tiny")) + 6
        cell_h = line_height(self, self.theme.font("caption")) + 12
        return title_h, names_h, cell_h, title_h + names_h + 6 * cell_h

    def draw(self, cr, w, h):
        pal = self.palette()
        caption, heading = self.theme.font("caption"), self.theme.font("draw-date")
        tiny = self.theme.font("draw-tiny")
        title_h, names_h, cell_h, block_h = self._metrics()
        cols = max(1, min(4, int((w - 2 * SIDE + GAP_X) // (MIN_MONTH_W + GAP_X))))
        rows = -(-12 // cols)
        needed = int(rows * (block_h + 8) + 16)
        if needed != self._height:  # grow with large text; resize outside drawing
            self._height = needed
            GLib.idle_add(lambda: self.set_content_height(needed) and False)
        month_w = (w - 2 * SIDE - (cols - 1) * GAP_X) / cols
        cell_w = month_w / 7
        gap_y = max(8, (h - rows * block_h) / (rows + 1))  # the rows spread over the height
        year, today = self.view.anchor.year, date.today()
        self._hits.clear()
        shown = []

        for m in range(12):
            mx = SIDE + (m % cols) * (month_w + GAP_X)
            my = gap_y + (m // cols) * (block_h + gap_y)
            first = date(year, m + 1, 1)
            text(
                cr,
                self,
                first.strftime("%B"),
                mx + 10,
                my,
                month_w - 10,
                title_h,
                pal.fg,
                font=heading,
            )
            shown.append((first, (mx, my, month_w, block_h)))
            start = week_start(first)
            for c in range(7):
                name = (start + timedelta(days=c)).strftime("%a")[:1]
                text(
                    cr,
                    self,
                    name,
                    mx + c * cell_w,
                    my + title_h,
                    cell_w,
                    names_h,
                    pal.dim,
                    font=tiny,
                    align="center",
                )
            for i in range(42):
                d = start + timedelta(days=i)
                if d.month != first.month:
                    continue
                x = mx + (i % 7) * cell_w
                y = my + title_h + names_h + (i // 7) * cell_h
                self._draw_day(cr, pal, d, x, y, cell_w, cell_h, today, caption)
                self._hits.add(x, y, cell_w, cell_h, "day", d)

        colors = self.view.colors

        def describe() -> Groups:
            for first, box in shown:
                busy = [d for d in sorted(colors) if (d.year, d.month) == (first.year, first.month)]
                month = ngettext(
                    "{month}, {n} day with events", "{month}, {n} days with events", len(busy)
                ).format(month=first.strftime("%B %Y"), n=len(busy))
                yield month, box, [spoken_day(d, len(colors[d])) for d in busy]

        self.set_accessible_items(describe)
        if self.show_focus():
            box = self.cell_box(self.view.target)
            if box:
                focus_ring(cr, *box, pal)

    def _draw_day(self, cr, pal, d, x, y, w, h, today, font):
        """The day's number (today in the accent circle), with a dot under it on days
        with events."""
        size = min(w, h, 28 if h < 32 else h)
        cx, cy = x + w / 2, y + h / 2
        color = pal.fg
        if d == today:
            fill_rect(cr, cx - size / 2, cy - size / 2, size, size, pal.accent_bg, size / 2)
            color = pal.accent_fg
        elif d == self.view.target:
            stroke_rect(cr, cx - size / 2, cy - size / 2, size, size, pal.accent_bg, size / 2, 2)
        text(cr, self, str(d.day), x, y, w, h, color, font=font, align="center")
        if self.view.colors.get(d):
            cr.set_source_rgba(*color)
            cr.arc(cx, cy + size / 2 - DOT, DOT / 2, 0, 6.2832)
            cr.fill()

    def cell_box(self, d: date):
        return next(((x, y, w, h) for x, y, w, h, kind, day in self._hits.items if day == d), None)

    # -- input --------------------------------------------------------------

    def on_move(self, direction: str) -> None:
        days = {"left": -1, "right": 1, "up": -7, "down": 7}[direction]
        self.host.move_target(self.view.target + timedelta(days=days))

    def on_press(self, x, y):
        _kind, d, _box = self._hits.find(x, y)
        if d:
            self.host.select(None, d, self.press_mode)

    def on_double(self, x, y):
        _kind, d, _box = self._hits.find(x, y)
        if d:
            self.host.open_day(d)
