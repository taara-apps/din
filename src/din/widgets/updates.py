# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Check for Updates, as in Taara's Raag: one dialog that asks before it connects, looks
once, and says what it found and how to get it. It never downloads or installs anything.
Once a day it can look by itself, if that's turned on (it's off until then)."""

from __future__ import annotations

import time
from collections.abc import Callable

from gi.repository import Adw, Gio, GLib, Gtk, Pango

from .. import VERSION, desktop, online
from ..i18n import _
from ..model import updates
from ..model.dates import date_format
from ..model.updates import Update
from .editor import open_uri

WIDTH = 480


def look(config, done: Callable[[Update | None], None], cancellable=None) -> None:
    """Ask GitHub, once, for the latest release. done gets None if that didn't work."""

    def answered(answer) -> None:
        update = updates.read_release(answer, VERSION)
        if update is not None:
            config["updates-checked"] = int(time.time())
        done(update)

    online.get_json(updates.LATEST, {}, answered, cancellable)


class DailyCheck:
    """Looks once a day while Din runs, if that's turned on. Each new version is
    mentioned once: in the window, or as a notification when Din isn't in front."""

    def __init__(self, app):
        self._app, self._looking = app, False
        GLib.timeout_add_seconds(60, lambda: self.check() and GLib.SOURCE_REMOVE)
        GLib.timeout_add_seconds(3600, lambda: self.check() or GLib.SOURCE_CONTINUE)

    def check(self) -> None:
        config = self._app.config
        if self._looking or not config["check-updates"] or config["work-offline"] or desktop.DEVEL:
            return
        if updates.due(time.time(), config["updates-checked"]):
            self._looking = True
            look(config, self._found)

    def _found(self, update: Update | None) -> None:
        self._looking = False
        config, window = self._app.config, self._app.window
        # Turned off in the meantime, or old news.
        if not update or not update.newer or not config["check-updates"]:
            return
        if config["update-told"] == update.version:
            return
        config["update-told"] = update.version
        title = _("Din {version} is available").format(version=update.version)
        if window is not None and window.is_active():
            window.toasts.add_toast(
                Adw.Toast(
                    title=title,
                    use_markup=False,
                    button_label=_("_Show"),
                    action_name="app.check-updates",
                    timeout=10,
                )
            )
        else:
            note = Gio.Notification.new(title)
            note.set_body(_("See what’s new and how to get it"))
            note.set_default_action("app.check-updates")
            self._app.send_notification("update", note)


def _words(text: str, *classes: str) -> Gtk.Label:
    return Gtk.Label(
        label=text,
        xalign=0,
        hexpand=True,
        wrap=True,
        wrap_mode=Pango.WrapMode.WORD_CHAR,
        css_classes=list(classes),
    )


def _heading(text: str, *classes: str) -> Gtk.Label:
    label = _words(text, *classes)
    label.set_property("accessible-role", Gtk.AccessibleRole.HEADING)
    return label


def _icon(name: str, *classes: str) -> Gtk.Image:
    return Gtk.Image(
        icon_name=name,
        valign=Gtk.Align.START,
        css_classes=list(classes),
        accessible_role=Gtk.AccessibleRole.PRESENTATION,
    )


def _line(first: Gtk.Widget, text: str) -> Gtk.Box:
    row = Gtk.Box(spacing=12)
    row.append(first)
    label = _words(text)
    label.set_valign(Gtk.Align.CENTER)
    row.append(label)
    return row


def _column(*children: Gtk.Widget, spacing: int = 12) -> Gtk.Box:
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=spacing)
    for child in children:
        box.append(child)
    return box


class UpdatesDialog(Adw.Dialog):
    __gtype_name__ = "DinUpdatesDialog"

    def __init__(self, config, room: int):
        """room: the window's width, which a phone's dialog can't be wider than."""
        super().__init__(title=_("Check for Updates"), content_width=WIDTH)
        self._config, self._width = config, min(WIDTH, room)
        self._cancellable = Gio.Cancellable()
        self.connect("closed", lambda _d: self._cancellable.cancel())
        self._toasts = Adw.ToastOverlay()
        self.set_child(self._toasts)
        if config["check-updates"]:
            self.look()  # asked and answered before
        else:
            self.ask()

    # -- the pages -------------------------------------------------------------------

    def ask(self) -> None:
        points = _column(
            _line(
                _icon("network-wireless-symbolic", "update-point"),
                _("Din connects to github.com once, to see what the newest version is."),
            ),
            _line(
                _icon("channel-secure-symbolic", "update-point"),
                _(
                    "It sends nothing about you or your calendars. Like any website, GitHub sees "
                    "your IP address."
                ),
            ),
            _line(
                _icon("folder-download-symbolic", "update-point"),
                _("If there’s a new version, Din tells you how to get it. Nothing downloads by itself."),
            ),
        )
        always = Gtk.CheckButton(label=_("Check _automatically once a day"), use_underline=True)

        def go() -> None:
            if always.get_active():
                self._config["check-updates"] = True
            self.look()

        self._show(
            "software-update-available-symbolic",
            _("Check Online for Updates?"),
            _("Nothing is looked up until you say so"),
            [points, always],
            [self._button(_("_Cancel"), self.close), self._button(_("Check _Now"), go, main=True)],
        )

    def look(self) -> None:
        spinner = Adw.Spinner(width_request=32, height_request=32)
        self._show(
            "network-wireless-symbolic",
            _("Checking for Updates…"),
            _("Asking github.com"),
            [spinner],
            [self._button(_("_Cancel"), self.close)],
        )
        look(self._config, self.found, self._cancellable)

    def found(self, update: Update | None) -> None:
        if self._cancellable.is_cancelled():
            return
        if update is None:
            self._failed()
        elif update.newer:
            self._config["update-told"] = update.version
            self._newer(update)
        else:
            self._current(update)

    def _failed(self) -> None:
        self._show(
            "dialog-warning-symbolic",
            _("Couldn’t Check for Updates"),
            _("You have Din {version}").format(version=VERSION),
            [_words(_("GitHub didn’t give an answer Din could use. Check your connection and try again."))],
            [self._button(_("_Close"), self.close), self._button(_("_Try Again"), self.look, main=True)],
        )

    def _current(self, update: Update) -> None:
        if updates.parse_version(update.version) == updates.parse_version(VERSION):
            about = _("You have {version}, the newest version").format(version=VERSION)
        else:
            about = _("You have {version}, newer than the last release ({latest})").format(
                version=VERSION, latest=update.version
            )
        daily = Adw.SwitchRow(
            title=_("Check _Automatically"),
            use_underline=True,
            subtitle=_("Once a day while Din is running. It tells you when there’s a new version."),
            active=self._config["check-updates"],
        )
        daily.connect(
            "notify::active", lambda row, _p: self._config.__setitem__("check-updates", row.get_active())
        )
        group = Gtk.ListBox(css_classes=["boxed-list"], selection_mode=Gtk.SelectionMode.NONE)
        group.append(daily)
        self._show(
            "object-select-symbolic",
            _("Din Is Up to Date"),
            about,
            [group],
            [self._button(_("_Done"), self.close, main=True)],
        )

    def _newer(self, update: Update) -> None:
        about = [_("You have {version}").format(version=VERSION)]
        if update.released:
            day = update.released.strftime(date_format("%B %-d, %Y"))
            about.append(_("Released {date}").format(date=day))
        if update.size:
            about.append(GLib.format_size(update.size))
        body = []
        if update.new:
            body.append(
                _column(
                    _heading(_("What’s New"), "heading"),
                    *(_line(_icon("object-select-symbolic", "update-new"), text) for text in update.new),
                    spacing=8,
                )
            )
        if update.file and desktop.IN_FLATPAK:
            command = f"flatpak install ./{update.file}"
            steps = [
                _("Download {file} from the release page").format(file=update.file),
                _("Open it with your software app, or use the command below in your Downloads folder"),
                _("Quit Din and open it again"),
            ]
            body.append(_column(*(_line(self._number(i), text) for i, text in enumerate(steps, 1))))
            body.append(self._command(command))
        else:
            body.append(_words(_("The release page has the new version and says how to install it.")))
        body.append(_words(_("Your calendars and settings stay as they are."), "caption", "dimmed"))

        def open_page() -> None:
            open_uri(update.page, self.get_root())
            self.close()

        self._show(
            "software-update-available-symbolic",
            _("Din {version} Is Available").format(version=update.version),
            " · ".join(about),
            body,
            [
                self._button(_("_Later"), self.close),
                self._button(_("Open _Release Page"), open_page, main=True),
            ],
        )

    # -- their parts -----------------------------------------------------------------

    def _number(self, n: int) -> Gtk.Label:
        return Gtk.Label(label=str(n), valign=Gtk.Align.START, css_classes=["update-number", "numeric"])

    def _command(self, command: str) -> Gtk.Box:
        text = _words(command, "monospace")
        text.set_selectable(True)
        text.set_can_focus(False)  # it would take the focus and select itself
        copy = Gtk.Button(
            icon_name="edit-copy-symbolic",
            tooltip_text=_("Copy Command"),
            valign=Gtk.Align.CENTER,
            css_classes=["flat", "circular"],
        )

        def copied(button: Gtk.Button) -> None:
            button.get_clipboard().set(command)
            self._toasts.add_toast(Adw.Toast(title=_("Command copied"), timeout=3))

        copy.connect("clicked", copied)
        line = Gtk.Box(spacing=8, css_classes=["update-command"])
        line.append(text)
        line.append(copy)
        return line

    def _button(self, label: str, on_click: Callable[[], None], main: bool = False) -> Gtk.Button:
        button = Gtk.Button(label=label, use_underline=True, css_classes=["suggested-action"] if main else [])
        button.connect("clicked", lambda _b: on_click())
        button.main = main
        return button

    def _show(
        self, icon: str, title: str, about: str, body: list[Gtk.Widget], buttons: list[Gtk.Button]
    ) -> None:
        tile = _icon(icon, "update-tile")
        tile.set_valign(Gtk.Align.CENTER)
        words = _column(_heading(title, "update-title"), _words(about, "caption", "dimmed"), spacing=2)
        words.set_valign(Gtk.Align.CENTER)
        head = Gtk.Box(spacing=16)
        head.append(tile)
        head.append(words)
        page = _column(head, *body, spacing=20)
        page.add_css_class("update-page")
        scroller = Gtk.ScrolledWindow(
            child=page, hscrollbar_policy=Gtk.PolicyType.NEVER, propagate_natural_height=True
        )
        foot = Gtk.Box(spacing=8, halign=Gtk.Align.END, css_classes=["update-buttons"])
        for button in buttons:
            foot.append(button)
        view = Adw.ToolbarView(content=scroller)
        view.add_top_bar(Adw.HeaderBar())
        view.add_bottom_bar(foot)
        self._toasts.set_child(view)

        # Text that wraps needs more height than a scroller asks for: without this the
        # page would scroll although there's room. (Once shown, when its fonts are known.)
        def fit(*_args) -> None:
            height = page.measure(Gtk.Orientation.VERTICAL, self._width)[1]
            self.set_content_height(height + view.get_top_bar_height() + view.get_bottom_bar_height())

        fit()
        view.connect("notify::top-bar-height", fit)
        view.connect("notify::bottom-bar-height", fit)
        main = next((b for b in buttons if b.main), buttons[-1])
        self.set_default_widget(main)
        self.set_focus(main)
