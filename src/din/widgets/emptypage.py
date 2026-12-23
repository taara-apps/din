# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""EmptyPage: what a view says when it has nothing to show, in the middle of it:
an icon, what's true now, and what to do next (as text, steps or one button)."""

from __future__ import annotations

from collections.abc import Callable, Sequence

from gi.repository import Adw, Gtk


class EmptyPage(Adw.Bin):
    def __init__(self, icon: str, title: str, text: str, steps: Sequence[str] = ()):
        super().__init__(vexpand=True, hexpand=True)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, css_classes=["empty-page"])
        box.append(
            Gtk.Image(
                icon_name=icon,
                pixel_size=48,
                halign=Gtk.Align.START,
                css_classes=["dimmed"],
                accessible_role=Gtk.AccessibleRole.PRESENTATION,
            )
        )
        box.append(
            Gtk.Label(
                label=title,
                xalign=0,
                wrap=True,
                css_classes=["title-2"],
                accessible_role=Gtk.AccessibleRole.HEADING,
            )
        )
        self._text = Gtk.Label(label=text, xalign=0, wrap=True, css_classes=["dimmed", "lead"])
        box.append(self._text)
        for number, step in enumerate(steps, 1):
            line = Gtk.Box(spacing=12)
            line.append(
                Gtk.Label(
                    label=str(number),
                    valign=Gtk.Align.START,
                    css_classes=["step", "first"] if number == 1 else ["step"],
                )
            )
            line.append(Gtk.Label(label=step, xalign=0, yalign=0, wrap=True, margin_top=2))
            box.append(line)
        self._button = Gtk.Button(halign=Gtk.Align.START, margin_top=4, visible=False)
        self._button.connect("clicked", lambda _b: self._on_button())
        self._on_button: Callable[[], None] = lambda: None
        box.append(self._button)
        self.set_child(Adw.Clamp(child=box, maximum_size=380, valign=Gtk.Align.CENTER))

    def set_text(self, text: str) -> None:
        self._text.set_label(text)

    def set_button(
        self, label: str | None, on_click: Callable[[], None] = lambda: None, icon: str = ""
    ) -> None:
        """One button; None takes it away."""
        self._button.set_visible(label is not None)
        self._on_button = on_click
        if label is None:
            return
        if icon:
            self._button.set_child(Adw.ButtonContent(label=label, icon_name=icon, use_underline=True))
            self._button.add_css_class("suggested-action")
        else:
            self._button.set_label(label)
