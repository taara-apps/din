# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Quick add's entry: marks the phrases Din understood while you type."""

from __future__ import annotations

from gi.repository import Graphene, Gsk, Gtk

RADIUS = 5
PADDING = 1.5  # around a phrase's highlight; less than half a space
DROP = 3  # below the line of text, for the dots
DOT = 1.6
DOT_GAP = 3.6  # from one dot to the next


class QuickEntry(Gtk.Entry):
    """Every understood phrase gets a dotted underline; the date, time, repeat and place
    also a soft highlight, which sets them apart from the title. (Pango has no dotted
    underline, so both are drawn here, in the text's color.)"""

    __gtype_name__ = "DinQuickEntry"

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self._parts: list[tuple[int, int, str]] = []
        self.get_delegate().connect("notify::scroll-offset", lambda *_args: self.queue_draw())

    def set_parts(self, parts: list[tuple[int, int, str]]) -> None:
        """(start, end, kind) of each phrase, as in QuickEvent.parts."""
        self._parts = parts
        self.queue_draw()

    def _phrase_rect(self, text: Gtk.Text, start: int, end: int) -> Graphene.Rect | None:
        a, b = text.compute_cursor_extents(start)[0], text.compute_cursor_extents(end)[0]
        ok, origin = text.compute_point(self, Graphene.Point())
        if not ok:
            return None
        left, right = sorted((a.origin.x, b.origin.x))
        return Graphene.Rect().init(
            origin.x + left - PADDING, origin.y + a.origin.y, right - left + 2 * PADDING, a.size.height + DROP
        )

    def do_snapshot(self, snapshot: Gtk.Snapshot) -> None:
        text = self.get_delegate()
        ok, area = text.compute_bounds(self)
        length = self.get_text_length()
        if ok and self._parts:
            area.inset(-PADDING, -DROP)
            snapshot.push_clip(area)
            for start, end, kind in self._parts:
                if end <= length and (rect := self._phrase_rect(text, start, end)):
                    self._draw_phrase(snapshot, rect, kind)
            snapshot.pop()
        Gtk.Entry.do_snapshot(self, snapshot)

    def _draw_phrase(self, snapshot: Gtk.Snapshot, rect: Graphene.Rect, kind: str) -> None:
        color = self.get_color()
        if kind != "title":
            fill = color.copy()
            fill.alpha *= 0.13
            box = Gsk.RoundedRect()
            box.init_from_rect(rect, RADIUS)
            snapshot.push_rounded_clip(box)
            snapshot.append_color(fill, rect)
            snapshot.pop()
        y = rect.origin.y + rect.size.height - DOT
        path = Gsk.PathBuilder()
        path.move_to(rect.origin.x + PADDING + DOT, y)
        path.line_to(rect.origin.x + rect.size.width - PADDING - DOT / 2, y)
        stroke = Gsk.Stroke(DOT)
        stroke.set_line_cap(Gsk.LineCap.ROUND)
        stroke.set_dash([0, DOT_GAP])
        snapshot.append_stroke(path.to_path(), stroke, color)
