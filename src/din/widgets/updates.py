# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Check for Updates, as in Taara's Raag: one dialog that asks before it connects, looks
once, and says what it found. Download and Install puts the new version in place
(updating.py); a Din that can't do that says how to get it. Once a day it can look by
itself, if that's turned on (it's off until then)."""

from __future__ import annotations

import time
from collections.abc import Callable

from gi.repository import Adw, Gio, GLib, Gtk, Pango

from .. import VERSION, desktop, online, updating
from ..i18n import _
from ..model import updates
from ..model.dates import date_format
from ..model.updates import Update
from .dialogs import fit_height
from .editor import open_uri

WIDTH = 480


def look(config, done: Callable[[Update | None], None], cancellable=None) -> None:
    """Ask GitHub, once, for the latest release. done gets None if that didn't work."""

    def answered(answer) -> None:
        update = updates.read_release(answer, VERSION, desktop.installed_as())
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


class _Step(Gtk.Box):
    """One thing an update does: done, being done, or still to come."""

    def __init__(self, name: str):
        super().__init__(spacing=12)
        self._name = name
        self._state = Gtk.Stack()
        self._state.add_named(_icon("object-select-symbolic", "update-new"), "done")
        self._state.add_named(Adw.Spinner(), "now")
        self._state.add_named(Gtk.Box(), "later")
        self._label = _words(name)
        self.append(self._state)
        self.append(self._label)

    def show_state(self, away: int) -> None:
        """away: how many steps after the one being done; negative if it's done."""
        state = "now" if away == 0 else "done" if away < 0 else "later"
        if state == self._state.get_visible_child_name() and self._label.get_mapped():
            return
        self._state.set_visible_child_name(state)
        (self._label.add_css_class if away > 0 else self._label.remove_css_class)("dimmed")
        if away == 0:
            self.announce(self._name, Gtk.AccessibleAnnouncementPriority.MEDIUM)


class UpdatesDialog(Adw.Dialog):
    __gtype_name__ = "DinUpdatesDialog"

    def __init__(self, config):
        super().__init__(title=_("Check for Updates"), content_width=WIDTH)
        self._config = config
        self.updating: updating.Updating | None = None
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
                _("If there’s a new version, Din tells you what’s new. Nothing downloads by itself."),
            ),
        )
        always = Gtk.CheckButton()
        words = Gtk.Label(label=_("Check _automatically once a day"), use_underline=True, wrap=True, xalign=0)
        always.set_child(words)
        always.update_relation([Gtk.AccessibleRelation.LABELLED_BY], [words])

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
        elif update.version == updating.installed:
            self._ready(update)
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
        itself = updating.possible(update)
        if itself:
            if desktop.installed_as() != "appimage":
                body.append(self._about_password())
            body.append(
                _words(_("Din checks the download against the release’s checksums before installing."))
            )
        elif update.file and desktop.IN_FLATPAK:
            command = desktop.flatpak_install_command(update.file)
            steps = [
                _("Download {file} from the release page").format(file=update.file),
                _("Run the command below in your Downloads folder"),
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
                self._button(_("Download and _Install"), lambda: self._update(update), main=True)
                if itself
                else self._button(_("Open _Release Page"), open_page, main=True),
            ],
        )

    def _about_password(self) -> Gtk.Box:
        """Said before the system's password window opens, so it's no surprise."""
        return _column(
            _heading(_("Why You’ll Be Asked for Your Password"), "heading"),
            _line(
                _icon("din-computer-symbolic", "update-point"),
                _("Din is installed for the whole computer, and your system protects those files."),
            ),
            _line(
                _icon("channel-secure-symbolic", "update-point"),
                _("Your system asks, in its own window. Din never sees your password."),
            ),
            _line(
                _icon("object-select-symbolic", "update-point"),
                _("It’s only used to install this version of Din. If you cancel, nothing changes."),
            ),
        )

    def _update(self, update: Update) -> None:
        """Download and Install, as far as it has come."""
        bar = Gtk.ProgressBar()
        bar.update_property([Gtk.AccessibleProperty.LABEL], [_("Downloading")])
        installing = _("Installing")
        if desktop.installed_as() != "appimage":
            installing = _("Installing, once you’ve given your system your password")
        rows = {
            "download": _Step(_("Downloading")),
            "check": _Step(_("Checking the download")),
            "install": _Step(installing),
        }

        def step(stage: str, part: float) -> None:
            bar.set_fraction(min(part, 1.0))
            order = list(rows)
            for i, row in enumerate(rows.values()):
                row.show_state(i - order.index(stage))
            cancel.set_sensitive(stage != "install")

        def stop() -> None:
            if self.updating.stop():
                window = self.get_root()
                self.force_close()
                window.toast(_("Update stopped. Nothing was changed"))

        def done(error: str | None) -> None:
            self.set_can_close(True)
            if error:
                self.updating = None
                self._not_updated(update, error)
            else:
                self._ready(update)

        cancel = self._button(_("_Cancel"), stop)
        self._show(
            "folder-download-symbolic",
            _("Updating to Din {version}").format(version=update.version),
            _("From github.com"),
            [bar, _column(*rows.values())],
            [cancel],
            closable=False,
        )
        self.set_can_close(False)
        self.updating = updating.Updating(update, step, done)
        self.updating.start()

    def _ready(self, update: Update) -> None:
        self._show(
            "object-select-symbolic",
            _("Din {version} Is Installed").format(version=update.version),
            _("Your calendars and settings stay as they are."),
            [_words(_("Restart Din to use the new version."))],
            [
                self._button(_("Restart _Later"), self.close),
                self._button(_("_Restart Din"), lambda: Gio.Application.get_default().restart(), main=True),
            ],
        )

    def _not_updated(self, update: Update, why: str) -> None:
        self._show(
            "dialog-warning-symbolic",
            _("Couldn’t Update Din"),
            _("You still have {version}").format(version=VERSION),
            [_words(why), _words(_("You can also get it from the release page."))],
            [
                self._button(_("Open _Release Page"), lambda: open_uri(update.page, self.get_root())),
                self._button(_("_Try Again"), lambda: self._update(update), main=True),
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
        self,
        icon: str,
        title: str,
        about: str,
        body: list[Gtk.Widget],
        buttons: list[Gtk.Button],
        closable: bool = True,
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
        bar = Adw.HeaderBar(show_start_title_buttons=closable, show_end_title_buttons=closable)
        view.add_top_bar(bar)
        view.add_bottom_bar(foot)
        self._toasts.set_child(view)
        fit_height(self, bar, page, foot)
        main = next((b for b in buttons if b.main), buttons[-1])
        self.set_default_widget(main)
        self.set_focus(main)
