# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""The bar that floats over the calendar while several events are selected: how many,
and what can be done with all of them at once."""

from __future__ import annotations

from gi.repository import Gtk

from ..i18n import N_, _, ngettext

ALIGN = [
    ("din-align-starts-symbolic", N_("Align Start Times"), "win.align-starts"),
    ("din-same-length-symbolic", N_("Make Same Length"), "win.same-length"),
    ("din-space-evenly-symbolic", N_("Space Evenly"), "win.space-evenly"),
]
EDIT = [
    ("edit-copy-symbolic", N_("Duplicate (Ctrl+D)"), "win.duplicate"),
    ("edit-paste-symbolic", N_("Copy (Ctrl+C)"), "win.copy"),
    ("edit-cut-symbolic", N_("Cut (Ctrl+X)"), "win.cut"),
    ("user-trash-symbolic", N_("Delete (Delete)"), "win.delete"),
]
UNDO = ("edit-undo-symbolic", N_("Undo (Ctrl+Z)"), "win.undo")
CLEAR = ("window-close-symbolic", N_("Clear Selection (Esc)"), "win.select-none")


def _button(icon: str, tooltip: str, action: str) -> Gtk.Button:
    return Gtk.Button(
        icon_name=icon, tooltip_text=_(tooltip), action_name=action, css_classes=["flat", "circular"]
    )


class SelectionBar(Gtk.Box):
    def __init__(self):
        super().__init__(
            css_classes=["selection-bar"],
            halign=Gtk.Align.CENTER,
            valign=Gtk.Align.END,
            visible=False,
            accessible_role=Gtk.AccessibleRole.TOOLBAR,
        )
        self.update_property([Gtk.AccessibleProperty.LABEL], [_("Selected events")])
        self._count = Gtk.Label(css_classes=["heading", "numeric"])
        self.append(self._count)
        self._align = Gtk.Box()
        self._align.append(Gtk.Separator(orientation=Gtk.Orientation.VERTICAL))
        for item in ALIGN:
            self._align.append(_button(*item))
        self._align.append(Gtk.Separator(orientation=Gtk.Orientation.VERTICAL))
        self.append(self._align)
        for item in EDIT:
            self.append(_button(*item))
        self._undo = _button(*UNDO)
        self.append(self._undo)
        self._line = Gtk.Separator(orientation=Gtk.Orientation.VERTICAL)
        self.append(self._line)
        self.append(_button(*CLEAR))

    def update(self, count: int, narrow: bool, touched: bool = False) -> None:
        """narrow: a phone, where there's no Ctrl+Z, and no room to line events up.
        touched: picked up with a finger, which has no other way to these: one is enough."""
        self.set_visible(count > (0 if touched else 1))
        self._align.set_visible(not narrow and count > 1)
        self._line.set_visible(not narrow)
        self._undo.set_visible(narrow)
        self._count.set_label(
            str(count) if narrow else ngettext("{n} selected", "{n} selected", count).format(n=count)
        )
