# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Month grid: the weeks of a month as day cells with event chips."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable
from datetime import date, datetime, time, timedelta

from ..i18n import N_, _, ngettext
from ..layout import DragState
from ..model import otherdates
from ..model.dates import date_format
from ..model.models import Occurrence, TaskMark, days_covered
from .canvas import Canvas
from .draw import (
    GHOST,
    RADIUS,
    event_bar,
    faded,
    fill_rect,
    fmt_time_short,
    focus_ring,
    hex_rgb,
    hline,
    is_weekend,
    lifted_shadow,
    line_height,
    month_weeks,
    row_week_number,
    spoken_day,
    stroke_rect,
    symbolic_icon,
    task_bar,
    text,
    text_width,
    vline,
    week_start,
)

GAP = 2  # between chips
BAR_INSET = 5  # of the color bar in a chip
PAD = 4  # around a cell's contents


class MonthView(Canvas):
    def __init__(self, host):
        super().__init__(host, _("Month"))
        self._anchor = date.today()
        self._target: date = self._anchor
        self._occs: list[Occurrence] = []
        self._selected_keys: set = set()
        self._lifted: list[Occurrence] = []  # events being dragged, where they'd land
        self._ghosts: set = set()  # the keys of where they were
        self._drop_day: date | None = None

    # -- interface shared with TimeGridView ---------------------------------

    def set_anchor(self, d: date) -> None:
        self._anchor = d
        self.queue_draw()

    def set_target(self, target) -> None:
        self._target = target.date() if isinstance(target, datetime) else target
        self.queue_draw()

    def set_selected(self, keys) -> None:
        self._selected_keys = set(keys)
        self.queue_draw()

    def set_occurrences(self, occs: list[Occurrence]) -> None:
        self._occs = occs
        self.motion.change((self._grid_start(), self._anchor.month), occs)
        self.queue_draw()

    def visible_range(self) -> tuple[datetime, datetime]:
        start = datetime.combine(self._grid_start(), time())
        return start, start + timedelta(weeks=self._weeks())

    def tick(self) -> None:
        self.queue_draw()

    def next_anchor(self, direction: int) -> date:
        month = self._anchor.month - 1 + direction
        return date(self._anchor.year + month // 12, month % 12 + 1, 1)

    def period_title(self) -> str:
        return self._anchor.strftime("%B")

    def page_title(self) -> str:
        return _("Month")

    def _columns(self, start: date) -> list[int]:
        """Weekday columns shown (0–6 from the week start), without weekends if hidden."""
        hide = self.host.config["hide-weekends"]
        return [c for c in range(7) if not (hide and is_weekend(start + timedelta(days=c)))]

    # -- drawing ------------------------------------------------------------

    def _grid_start(self) -> date:
        return week_start(self._anchor.replace(day=1))

    def _weeks(self) -> int:
        return month_weeks(self._anchor)

    def _bucket(self, start: date) -> dict[date, list[Occurrence]]:
        end = start + timedelta(weeks=self._weeks())
        by_day: dict[date, list[Occurrence]] = defaultdict(list)
        m = self._move if self._move and self._move.active else None
        self._lifted = m.previews() if m else []
        self._ghosts = {o.key for o in m.lifted} if m else set()
        resizing = m is not None and m.mode != "move"
        still = [o for o in self._occs if o.key not in self._ghosts] if resizing else self._occs
        first_timed = next((i for i, o in enumerate(still) if not o.is_banner), len(still))
        bars = [o for o in self._lifted if o.is_banner]
        # Bars first, then by time.
        timed = [o for o in still[first_timed:] + self._lifted if not o.is_banner]
        timed.sort(key=lambda o: o.start)
        for occ in bars + still[:first_timed] + timed:
            for d in days_covered(occ.start, occ.end):
                if start <= d < end:
                    by_day[d].append(occ)
        return by_day

    def draw(self, cr, w, h):
        pal = self.palette()
        date_font, tiny = self.theme.font("draw-date"), self.theme.font("draw-tiny")
        caption = self.theme.font("caption")
        header_h = line_height(self, caption) + 12
        circle = max(28, line_height(self, date_font) + 8)  # today's circle, and the room for a number
        daynum_h = PAD + circle + PAD
        chip_h = line_height(self, caption) + 6
        rows = self._weeks()
        start = self._grid_start()
        cols = self._columns(start)
        numbers_w = text_width(self, "53", tiny) + 16 if self.host.config["week-numbers"] else 0
        cw, ch = (w - numbers_w) / len(cols), (h - header_h) / rows
        today = date.today()
        by_day = self._bucket(start)
        self._hits.clear()
        self.motion.begin()
        self._gliding: list[Callable[[], None]] = []  # drawn over the cells they pass

        if not self.host.narrow:
            fill_rect(cr, 0, header_h, w, h - header_h, pal.view)
        for ci, c in enumerate(cols):
            name = (start + timedelta(days=c)).strftime("%a")
            text(
                cr,
                self,
                name,
                numbers_w + ci * cw,
                0,
                cw,
                header_h,
                pal.dim,
                font=caption,
                align="center",
            )

        slots = max(0, int((ch - daynum_h - GAP) // (chip_h + GAP)))
        # Too short for chips, or a narrow window: colored dots instead (the window
        # lists the focused day's events under the grid).
        compact = slots == 0 or self.host.narrow
        accessible = []
        for r in range(rows):
            if numbers_w:
                week = row_week_number(start + timedelta(days=7 * r))
                text(
                    cr,
                    self,
                    str(week),
                    0,
                    header_h + r * ch + PAD,
                    numbers_w,
                    circle,
                    pal.dim,
                    font=tiny,
                    align="center",
                )
            for ci, c in enumerate(cols):
                d = start + timedelta(days=7 * r + c)
                x, y = numbers_w + ci * cw, header_h + r * ch
                day_occs = by_day.get(d, [])
                accessible.append(
                    (
                        spoken_day(d, len(day_occs)),
                        (x, y, cw, ch),
                        [self.host.spoken_event(o) for o in day_occs],
                    )
                )
                self._draw_cell(
                    cr,
                    pal,
                    d,
                    x,
                    y,
                    cw,
                    ch,
                    by_day.get(d, []),
                    today,
                    slots,
                    compact,
                    circle,
                    chip_h,
                )

        if not self.host.narrow:  # on narrow windows only the numbers and dots, no table
            for ci in range(1, len(cols)):
                vline(cr, numbers_w + ci * cw, header_h, h, pal.line)
            if numbers_w:
                vline(cr, numbers_w, header_h, h, pal.line)
            for r in range(rows):
                hline(cr, 0, w, header_h + r * ch, pal.line)

        for draw in self._gliding:
            draw()
        for occ, box, opacity in self.motion.leaving():
            self._draw_chip_at(cr, pal, *box, occ, occ.start.date(), opacity)
        self.draw_box(cr, pal)
        self.set_accessible_items(accessible)
        if self.show_focus():
            offset = (self._target - start).days
            if 0 <= offset < 7 * rows and offset % 7 in cols:
                r, ci = offset // 7, cols.index(offset % 7)
                focus_ring(cr, numbers_w + ci * cw, header_h + r * ch, cw, ch, pal)

    def _draw_cell(
        self,
        cr,
        pal,
        d,
        x,
        y,
        cw,
        ch,
        occs,
        today,
        slots,
        compact,
        circle,
        chip_h,
    ):
        date_font, tiny = self.theme.font("draw-date"), self.theme.font("draw-tiny")
        caption_heading = self.theme.font("caption-heading")
        in_month = d.month == self._anchor.month
        cr.save()
        cr.rectangle(x, y, cw, ch)
        cr.clip()
        narrow = self.host.narrow
        if not narrow and (not in_month or is_weekend(d)):
            fill_rect(cr, x, y, cw, ch, pal.off)
        if d == self._drop_day and compact:  # too small to show the event itself there
            fill_rect(cr, x, y, cw, ch, pal.accent_alpha(0.14))
        elif d == self._target and d != today and not self._selected_keys:
            # The chosen day: where New Event and Paste put things. (Today has its circle.)
            stroke_rect(cr, x + 1, y + 1, cw - 1, ch - 1, pal.accent_bg, RADIUS, 2)

        label = (
            d.strftime(date_format(N_("%b %-d")))
            if d.day == 1 and not in_month and not narrow
            else str(d.day)
        )
        num_h = min(circle, ch - 2)
        label_w = text_width(self, label, date_font)
        num_w = max(num_h, label_w + 6)
        num_x, num_y = x + (cw - num_w) / 2 if narrow else x + PAD, y + min(PAD, (ch - num_h) / 2)
        if d == today:
            fill_rect(cr, num_x, num_y, num_w, num_h, pal.accent_bg, num_h / 2)
        color = pal.accent_fg if d == today else pal.fg if in_month else pal.dim
        text(cr, self, label, num_x, num_y, num_w, num_h, color, font=date_font, align="center")
        num_right = num_x + num_w
        kind = "" if compact or narrow else self.host.config["second-calendar"]
        if kind:  # small, after the date
            other = otherdates.label(kind, d, month=d.day == 1 and in_month)
            other_w = text_width(self, other, tiny)
            if other and num_right + PAD + other_w < x + cw - PAD:
                text(cr, self, other, num_right + PAD, num_y, other_w + 1, num_h, pal.dim, font=tiny)
                num_right += PAD + other_w
        cond = None if compact else self.host.weather.day(d)
        if cond:  # the day's forecast high, on the date's line at the right
            icon = line_height(self, tiny)
            tw = text_width(self, cond.temperature_text, tiny)
            right = x + cw - 2 * PAD
            if right - tw - icon - 4 > num_right:
                text(cr, self, cond.temperature_text, right - tw, num_y, tw + 1, num_h, pal.dim, font=tiny)
                symbolic_icon(
                    cr, self, cond.icon, right - tw - icon - 4, num_y + (num_h - icon) / 2, icon, pal.dim
                )

        if compact:
            self._draw_dots(cr, x, y, cw, ch, occs, num_x + num_w, num_y + num_h)
        else:
            shown = occs if len(occs) <= slots else occs[: max(slots - 1, 0)]
            up = [o for o in occs if any(o is p for p in self._lifted)]
            if shown and any(not any(o is s for s in shown) for o in up):  # never under "more"
                shown = shown[: -len(up[: len(shown)])] + up[: len(shown)]
            cy = y + 2 * PAD + circle
            for occ in shown:
                self._draw_chip(cr, pal, x + PAD, cy, cw - 2 * PAD, chip_h, occ, d)
                if not any(occ is o for o in self._lifted):
                    self._hits.add(x + PAD, cy, cw - 2 * PAD, chip_h, "occ", (occ, d))
                cy += chip_h + GAP
            if len(shown) < len(occs):
                more = len(occs) - len(shown)
                text(
                    cr,
                    self,
                    ngettext("+{n} more", "+{n} more", more).format(n=more),
                    x + 3 * PAD,
                    cy,
                    cw - 4 * PAD,
                    chip_h,
                    pal.dim,
                    font=caption_heading,
                )
                self._hits.add(x + PAD, cy, cw - 2 * PAD, chip_h, "more", d)
        self._hits.add(x, y, cw, ch, "day", d)
        cr.restore()

    def _draw_dots(self, cr, x, y, w, h, occs: list[Occurrence], num_right: float, num_bottom: float):
        """Small screens: a dot in the event's color for each event, up to what fits, in
        a row under the day's number (or beside it, in a very low cell)."""
        if not occs:
            return
        size, gap = 5, 3
        if h - (num_bottom - y) >= size + 3:
            room = max(1, int((w - 4) // (size + gap)))
            shown = occs[:room]
            dot_x = x + (w - len(shown) * (size + gap) + gap) / 2
            cy = num_bottom + size / 2 + 1
        else:
            shown = occs[: max(0, int((x + w - num_right - 4) // (size + gap)))]
            dot_x, cy = num_right + 4, y + h / 2
        for occ in shown:
            cr.set_source_rgba(*hex_rgb(occ.color))
            cr.arc(dot_x + size / 2, cy, size / 2, 0, 6.2832)
            cr.fill()
            dot_x += size + gap

    def _bar(self, cr, x, y, w, h, occ: Occurrence, d: date, selected: bool, look="") -> None:
        timed = not occ.is_banner and occ.start.date() == d
        event_bar(
            cr,
            self,
            x,
            y,
            w,
            h,
            occ.color,
            occ.event.title,
            selected,
            self.theme.font("caption"),
            lead=fmt_time_short(occ.start) if timed else "",
            warning=bool(self.host.place_warning(occ)),  # its place won't be open
            look=look,
            inset=BAR_INSET,
        )

    def _draw_chip(self, cr, pal, x, y, w, h, occ: Occurrence, d: date):
        target, opacity = (x, y, w, h), 1.0
        if any(occ is o for o in self._lifted):
            self.motion.lifted(occ, target)
        else:
            box, opacity = self.motion.place(occ, target)
            if self.motion.moving(box, target) or opacity < 1:
                self._gliding.append(lambda: self._draw_chip_at(cr, pal, *box, occ, d, opacity))
                return
        self._draw_chip_at(cr, pal, *target, occ, d, opacity)

    def _draw_chip_at(self, cr, pal, x, y, w, h, occ: Occurrence, d: date, opacity: float):
        if isinstance(occ, TaskMark):
            with faded(cr, opacity < 1, opacity):
                task_bar(cr, self, x, y, w, h, occ.event.title, self.theme.font("caption"))
            return
        up = any(occ is o for o in self._lifted)
        ghost = not up and occ.key in self._ghosts
        look = self.host.look(occ)
        if up:
            lifted_shadow(cr, x, y, w, h, pal)
        opacity *= GHOST if ghost else 0.6 if look == "declined" else 1
        with faded(cr, opacity < 1, opacity):
            self._bar(cr, x, y, w, h, occ, d, up or (occ.key in self._selected_keys and not ghost), look)

    # -- keyboard -----------------------------------------------------------

    def on_move(self, direction: str) -> None:
        days = {"left": -1, "right": 1, "up": -7, "down": 7}[direction]
        target = self._target + timedelta(days=days)
        while self.host.config["hide-weekends"] and is_weekend(target):
            target += timedelta(days=-1 if days < 0 else 1)
        self.host.move_target(target)

    # -- pointer ------------------------------------------------------------

    def on_press(self, x, y):
        kind, payload, _box = self._hits.find(x, y)
        if kind is None:
            return
        occ, d = payload if kind == "occ" else (None, payload)
        self.host.select(occ, d, self.press_mode)
        if kind == "more":
            self.host.show_day_events(self, d, _box)

    def on_click(self, x, y):
        kind, payload, box = self._hits.find(x, y)
        if kind == "occ":
            self.open_occurrence(payload[0], x, box)

    def on_double(self, x, y):
        kind, payload, _box = self._hits.find(x, y)
        self._move = None
        if kind == "occ":
            if not isinstance(payload[0], TaskMark):  # its first click opened it already
                self.host.edit_occurrence(payload[0])
        elif kind == "day":
            start = datetime.combine(payload, time(9))
            self.host.create_event(start, None, False)

    def day_at(self, x, y) -> date | None:
        return self._hits.find(x, y, "day")[1]

    def on_drag_begin(self, x, y):
        kind, payload, _box = self._hits.find(x, y)
        self._move = None
        if kind == "occ" and not isinstance(payload[0], TaskMark):
            self._move = DragState(*payload)

    def on_drag_update(self, x, y, dx, dy):
        m = self._move
        if not m:
            return
        _kind, day, _box = self._hits.find(x, y, "day")
        if day:
            m.days = (day - m.anchor).days
            self._drop_day = day
        self.set_cursor_from_name(self.drag_cursor())
        self.queue_draw()

    def on_drag_end(self, x, y):
        self._drop_day = None
        self.drop()

    def on_drag_stopped(self) -> None:
        self._drop_day = None

    def nudge_step(self, direction: str, resize: bool, more: bool) -> tuple[int, timedelta] | None:
        days = {"left": -1, "right": 1, "up": -7, "down": 7}[direction]
        if resize and (abs(days) != 1 or not self.host.selected.event.all_day):
            return None
        return days, timedelta()
