# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Keyboard Shortcuts: every shortcut, in sections side by side, with a search."""

from __future__ import annotations

from gi.repository import Adw, Gtk

from ..i18n import N_, _

SECTIONS = [  # title, [(what it does, its keys)]
    (
        N_("General"),
        [
            (N_("Show or Hide the Sidebar"), ["F9"]),
            (N_("Main Menu"), ["F10"]),
            (N_("Preferences"), [N_("Ctrl"), ","]),
            (N_("Keyboard Shortcuts"), [N_("Ctrl"), "?"]),
            (N_("Help"), ["F1"]),
            (N_("Search"), [N_("Ctrl"), "F"]),
            (N_("Sync Now"), [N_("Ctrl"), "R"]),
            (N_("Print"), [N_("Ctrl"), "P"]),
            (N_("Close Window"), [N_("Ctrl"), "W"]),
            (N_("Quit"), [N_("Ctrl"), "Q"]),
        ],
    ),
    (
        N_("Moving Around"),
        [
            (N_("Go to Today"), ["T"]),
            (N_("Go to Date"), [N_("Ctrl"), "G"]),
            (N_("Previous"), [N_("Page Up")]),
            (N_("Next"), [N_("Page Down")]),
            (N_("Day, Week or Month View"), [N_("Ctrl"), N_("1 to 3")]),
            (N_("Year View, If Turned On"), [N_("Ctrl"), "4"]),
            (N_("Agenda View"), [N_("Ctrl"), "5"]),
            (N_("Zoom In or Out"), [N_("Ctrl"), "±"]),
            (N_("Reset Zoom"), [N_("Ctrl"), "0"]),
            (N_("Another Day or Time"), [N_("Arrows")]),
            (N_("Next Event on This Day"), [N_("Space")]),
        ],
    ),
    (
        N_("Events"),
        [
            (N_("New Event"), [N_("Ctrl"), "N"]),
            (N_("Open or Create"), [N_("Enter")]),
            (N_("Quick Add Window: Add Another"), [N_("Shift"), N_("Enter")]),
            (N_("Copy"), [N_("Ctrl"), "C"]),
            (N_("Cut"), [N_("Ctrl"), "X"]),
            (N_("Paste"), [N_("Ctrl"), "V"]),
            (N_("Duplicate"), [N_("Ctrl"), "D"]),
            (N_("Delete"), [N_("Delete")]),
            (N_("Undo"), [N_("Ctrl"), "Z"]),
            (N_("Redo"), [N_("Ctrl"), N_("Shift"), "Z"]),
            (N_("Event Menu"), [N_("Shift"), "F10"]),
        ],
    ),
    (
        N_("Move and Resize"),
        [
            (N_("Move the Selected Events"), [N_("Arrows")]),
            (N_("Move an Hour"), [N_("Shift"), N_("Arrows")]),
            (N_("Resize"), [N_("Ctrl"), N_("Arrows")]),
            (N_("Copy While Dragging"), [N_("Alt")]),
            (N_("Keep the Day or Time"), [N_("Shift")]),
            (N_("Resize Both Ends"), [N_("Alt")]),
            (N_("Add to Selection"), [N_("Ctrl"), N_("Click")]),
            (N_("Select in a Box"), [N_("Ctrl"), N_("Drag")]),
            (N_("Select All"), [N_("Ctrl"), "A"]),
            (N_("Clear or Stop Dragging"), [N_("Esc")]),
        ],
    ),
]


class ShortcutsDialog(Adw.Dialog):
    def __init__(self):
        super().__init__(title=_("Keyboard Shortcuts"), content_width=860, content_height=900)
        self._entry = Gtk.SearchEntry(
            placeholder_text=_("Search shortcuts"), halign=Gtk.Align.CENTER, width_request=320
        )
        self._entry.connect("search-changed", lambda _e: self._filter())
        self._entry.connect("stop-search", lambda _e: self._stop())
        self._sections = Gtk.FlowBox(
            selection_mode=Gtk.SelectionMode.NONE,
            homogeneous=False,
            max_children_per_line=2,
            column_spacing=24,
            row_spacing=20,
            valign=Gtk.Align.START,
        )
        for title, rows in SECTIONS:
            self._sections.append(self._section(_(title), rows))
        self._sections.set_filter_func(lambda child: child.any_shown)
        self._none = Gtk.Label(label=_("No shortcuts found"), css_classes=["dimmed"], visible=False)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=20, css_classes=["form"])
        box.append(self._entry)
        box.append(self._none)
        box.append(self._sections)
        view = Adw.ToolbarView(content=Gtk.ScrolledWindow(child=box, hscrollbar_policy=Gtk.PolicyType.NEVER))
        view.add_top_bar(Adw.HeaderBar())
        self.set_child(view)
        self.set_focus(self._entry)

    def _section(self, title: str, shortcuts: list) -> Gtk.FlowBoxChild:
        rows = Gtk.ListBox(
            css_classes=["boxed-list", "shortcuts"],
            selection_mode=Gtk.SelectionMode.NONE,
            valign=Gtk.Align.START,
        )
        for name, keys in shortcuts:
            name, keys = _(name), [_(key) for key in keys]
            line = Gtk.Box(spacing=12)
            line.append(Gtk.Label(label=name, xalign=0, hexpand=True, wrap=True))
            caps = Gtk.Box(spacing=4, valign=Gtk.Align.CENTER)
            for key in keys:
                caps.append(Gtk.Label(label=key, css_classes=["key"]))
            line.append(caps)
            row = Gtk.ListBoxRow(child=line, activatable=False)
            row.update_property([Gtk.AccessibleProperty.LABEL], [f"{name}, {' + '.join(keys)}"])
            row.words = f"{name} {' '.join(keys)} {'+'.join(keys)}".casefold()
            rows.append(row)
        rows.update_property([Gtk.AccessibleProperty.LABEL], [title])
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, width_request=300)
        heading = Gtk.Label(
            label=title,
            xalign=0,
            margin_start=4,
            css_classes=["heading"],
            accessible_role=Gtk.AccessibleRole.HEADING,
        )
        box.append(heading)
        box.append(rows)
        child = Gtk.FlowBoxChild(child=box, focusable=False)
        child.rows, child.any_shown = rows, True
        return child

    def _filter(self) -> None:
        words = self._entry.get_text().casefold().split()
        found = False
        child = self._sections.get_first_child()
        while child is not None:
            child.any_shown = False
            for row in list(child.rows):
                shown = all(word in row.words for word in words)
                row.set_visible(shown)
                child.any_shown |= shown
            found |= child.any_shown
            child = child.get_next_sibling()
        self._sections.invalidate_filter()
        self._sections.set_visible(found)
        self._none.set_visible(not found)

    def _stop(self) -> None:
        if self._entry.get_text():
            self._entry.set_text("")
        else:
            self.close()
