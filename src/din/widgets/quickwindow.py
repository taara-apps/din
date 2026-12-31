# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Quick add in a small window of its own, for a shortcut that works from any app
(`din --quick-add`)."""

from __future__ import annotations

import os
from collections.abc import Callable

from gi.repository import Adw, Gdk, Gtk

from ..i18n import _
from .ink import Ink

ENTER = (Gdk.KEY_Return, Gdk.KEY_KP_Enter, Gdk.KEY_ISO_Enter)


class QuickAddWindow(Adw.ApplicationWindow):
    """Holds quick add's form while it's open. Enter adds and closes it, Shift+Enter adds
    and keeps it open for the next one, Escape closes it."""

    def __init__(
        self,
        app: Gtk.Application,
        form: Gtk.Widget,
        button: Gtk.Widget,
        kind: str,
        on_kind: Callable[[str], None],
        on_add_more: Callable[[], None],
    ):
        super().__init__(application=app, title=_("Quick Add"), default_width=440, resizable=False)
        self._on_add_more = on_add_more
        self._kinds = Adw.ToggleGroup(css_classes=["round"], valign=Gtk.Align.CENTER)
        self._kinds.add(Adw.Toggle(name="event", label=_("Event")))
        self._kinds.add(Adw.Toggle(name="task", label=_("Task")))
        self._kinds.update_property([Gtk.AccessibleProperty.LABEL], [_("What to Add")])
        self._kinds.set_active_name(kind)
        self._kinds.connect("notify::active-name", lambda group, _p: on_kind(group.get_active_name()))

        self._place = Adw.Bin(
            child=form, margin_top=6, margin_bottom=16, margin_start=16, margin_end=16, vexpand=True
        )
        more = Gtk.Label(
            label=_("Shift+Enter adds it and keeps this open"),
            wrap=True,
            margin_bottom=12,
            css_classes=["caption", "dimmed"],
        )
        page = Adw.ToolbarView(content=self._place)
        page.add_top_bar(Adw.HeaderBar(title_widget=Ink(self._kinds)))
        page.add_bottom_bar(more)
        self.set_content(page)
        self.set_default_widget(button)

        keys = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", self._on_key)
        self.add_controller(keys)

    def do_realize(self) -> None:
        """When this is Din's first window, GTK picks how to draw here, for as long as Din
        runs. OpenGL starts in half the time of GTK's own choice, Vulkan, which is most of
        the wait for this window. Someone's own GSK_RENDERER is left as it is."""
        choose = "GSK_RENDERER" not in os.environ
        if choose:
            os.environ["GSK_RENDERER"] = "gl"
        try:
            Adw.ApplicationWindow.do_realize(self)
        finally:
            if choose:  # not for the programs Din opens
                del os.environ["GSK_RENDERER"]

    def _on_key(self, _controller, keyval: int, _code, state: Gdk.ModifierType) -> bool:
        if keyval == Gdk.KEY_Escape:
            self.close()
            return True
        if keyval in ENTER and state & Gdk.ModifierType.SHIFT_MASK:
            self._on_add_more()
            return True
        return False

    def set_tasks_possible(self, possible: bool) -> None:
        self._kinds.set_sensitive(possible)

    def give_back(self) -> Gtk.Widget:
        """The form, for the popover to have again."""
        # GTK asks the desktop about typing when the first text field shows. If that field is
        # gone before the answer comes, GTK 4.20 and 4.22 crash on it (gtkimcontextwayland.c).
        self.get_display().sync()
        form = self._place.get_child()
        self._place.set_child(None)
        self.set_default_widget(None)
        return form
