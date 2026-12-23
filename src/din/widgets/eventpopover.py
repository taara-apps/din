# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""EventPopover: what clicking an event shows. The details at a glance, read-only,
with a trash button and Edit… (see design/din/components/EventPopover.md)."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass

from gi.repository import GLib, Gtk

from ..i18n import _
from .style import color_css_class

NOTES_LINES = 3  # the notes' first lines; Edit… shows the rest
URL = re.compile(r"\b(?:https?|mailto):[^\s<>\"']+[^\s<>\"'.,;:!?)\]]", re.IGNORECASE)


@dataclass
class EventDetails:
    """What the popover shows; the window works it out from the event."""

    title: str
    color: str
    when: str  # "Tuesday 10 November, 12:30 to 13:30"
    repeats: str = ""  # "Repeats every Tuesday", or nothing
    location: str = ""
    reminder: str = ""  # "10 minutes before"
    calendar: str = ""
    notes: str = ""
    readonly: bool = False


def linkify(text: str, address: bool = False) -> str:
    """Pango markup for text, with its web and email links clickable. With address,
    a plain address (no link in it) becomes a link to a map."""
    if address and not URL.search(text):
        query = GLib.Uri.escape_string(text, None, False)
        return f'<a href="maps:q={query}">{GLib.markup_escape_text(text)}</a>'
    out, last = [], 0
    for match in URL.finditer(text):
        out.append(GLib.markup_escape_text(text[last : match.start()]))
        link = GLib.markup_escape_text(match.group(0))
        out.append(f'<a href="{link}">{link}</a>')
        last = match.end()
    out.append(GLib.markup_escape_text(text[last:]))
    return "".join(out)


def first_lines(text: str, n: int = NOTES_LINES) -> str:
    lines = [line for line in text.strip().splitlines()]
    shown = "\n".join(lines[:n])
    return shown + ("…" if len(lines) > n else "")


class EventPopover(Gtk.Popover):
    """Read-only. Changes happen in the event dialog, opened by Edit… (or Enter)."""

    def __init__(
        self,
        details: EventDetails,
        on_edit: Callable[[], None],
        on_delete: Callable[[], None] | None,
        on_duplicate: Callable[[], None] | None,
        on_join: Callable[[], None] | None,
        open_link: Callable[[str], None],
    ):
        super().__init__(css_classes=["event-popover"], has_arrow=False)
        self._open_link = open_link
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, width_request=352)

        # The calendar's color dot, the title, and when.
        head = Gtk.Box(spacing=12)
        head.append(
            Gtk.Box(
                valign=Gtk.Align.START,
                margin_top=9,
                margin_start=3,
                margin_end=3,
                css_classes=["event-dot", color_css_class(details.color)],
            )
        )
        texts = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        title = Gtk.Label(
            label=details.title or _("Untitled Event"), xalign=0, wrap=True, css_classes=["title-2"]
        )
        texts.append(title)
        texts.append(Gtk.Label(label=details.when, xalign=0, wrap=True, css_classes=["dimmed"]))
        head.append(texts)
        box.append(head)

        # Only the details that exist, one per line.
        rows = [
            ("media-playlist-repeat-symbolic", _("Repeats"), details.repeats, False),
            ("mark-location-symbolic", _("Location"), details.location, True),
            ("alarm-symbolic", _("Reminder"), details.reminder, False),
            ("x-office-calendar-symbolic", _("Calendar"), details.calendar, False),
            ("text-x-generic-symbolic", _("Notes"), first_lines(details.notes), False),
        ]
        shown = [row for row in rows if row[2]]
        if shown:
            lines = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            for icon, name, text, address in shown:
                line = Gtk.Box(spacing=12)
                image = Gtk.Image(
                    icon_name=icon, valign=Gtk.Align.START, margin_top=2, css_classes=["dimmed"]
                )
                image.update_property([Gtk.AccessibleProperty.LABEL], [name])
                line.append(image)
                label = Gtk.Label(
                    label=linkify(text, address), use_markup=True, xalign=0, wrap=True, hexpand=True
                )
                label.connect("activate-link", self._on_link)
                line.append(label)
                lines.append(line)
            box.append(lines)

        footer = Gtk.Box(spacing=4)
        if on_delete is not None:
            trash = Gtk.Button(
                icon_name="user-trash-symbolic",
                tooltip_text=_("Delete Event"),
                css_classes=["flat", "circular"],
            )
            trash.connect("clicked", lambda _b: (self.popdown(), on_delete()))
            footer.append(trash)
        if on_duplicate is not None:
            duplicate = Gtk.Button(
                icon_name="edit-copy-symbolic", tooltip_text=_("Duplicate"), css_classes=["flat", "circular"]
            )
            duplicate.connect("clicked", lambda _b: (self.popdown(), on_duplicate()))
            footer.append(duplicate)
        footer.append(Gtk.Box(hexpand=True))
        if on_join is not None:
            join = Gtk.Button(label=_("_Join"), use_underline=True, css_classes=["suggested-action"])
            join.connect("clicked", lambda _b: (self.popdown(), on_join()))
            footer.append(join)
        edit = Gtk.Button(
            label=_("_Details") if details.readonly else _("_Edit…"),
            use_underline=True,
        )
        edit.connect("clicked", lambda _b: (self.popdown(), on_edit()))
        footer.append(edit)
        box.append(footer)

        self.set_child(box)
        self.set_default_widget(edit)  # Enter opens the event dialog
        self._edit = edit

    def _on_link(self, _label, uri: str) -> bool:
        self.popdown()
        self._open_link(uri)
        return True  # handled: opened (or asked about) by the window
