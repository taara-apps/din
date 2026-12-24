# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Accounts on calendar servers: adding one (choose a service, sign in, choose the
calendars), the Accounts page of Preferences, and an account's own page."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from urllib.parse import urlsplit

from gi.repository import Adw, Gio, Gtk

from ..i18n import N_, _, ngettext
from ..model import accounts
from ..model.accounts import Account, Accounts, Link, Problem, links_of
from ..model.models import DEFAULT_COLOR
from .calendars import calendar_group, open_online_accounts
from .dialogs import add_row, fit_height, note
from .draw import fmt_time, fmt_when
from .preferences import PreferencesDialog, subpage
from .style import check_css_class, color_css_class


@dataclass(frozen=True)
class Service:
    id: str
    name: str
    subtitle: str
    icon: str
    user: str  # what its user name and password are called
    password: str
    hint: str = ""
    address: str = ""  # "": the person types it


SERVICES = (
    Service(
        accounts.ICLOUD,
        "iCloud",
        N_("Needs an app-specific password"),
        "din-account-icloud-symbolic",
        N_("Apple Account _Email"),
        N_("App-Specific _Password"),
        N_(
            "Make an app-specific password at account.apple.com, under Sign-In and Security. "
            "Your usual password doesn’t work here."
        ),
        accounts.ICLOUD_ADDRESS,
    ),
    Service(
        accounts.NEXTCLOUD,
        "Nextcloud",
        N_("Your server’s address"),
        "din-account-nextcloud-symbolic",
        N_("_User Name"),
        N_("App _Password"),
        N_(
            "In Nextcloud, make an app password under Settings, then Security. "
            "You can turn it off there at any time."
        ),
    ),
    Service(
        accounts.CALDAV,
        N_("Other CalDAV Server"),
        N_("Fastmail, mailbox.org, your own server"),
        "din-account-caldav-symbolic",
        N_("_User Name"),
        N_("_Password"),
        N_("If your provider has app passwords, use one here."),
    ),
)
EVERY = (5, 15, 30, 60, 0)  # minutes; 0: only when asked


def service_of(account: Account) -> Service:
    return next((s for s in SERVICES if s.id == account.service), SERVICES[-1])


def explain(problem: Problem) -> str:
    """What went wrong, and what to do about it."""
    return {
        "password": _("The server didn’t accept this password. Check it, or make a new app password."),
        "address": _("There are no calendars at this address. Check it for mistakes."),
        "offline": _("The server didn’t answer. Check the address and your connection."),
        "certificate": _("The server couldn’t prove who it is, so your password wasn’t sent."),
        "insecure": _("This address isn’t secure (https), so your password wasn’t sent."),
        "server": _("The server gave an answer Din doesn’t understand. Try again later."),
        accounts.STORAGE: _("The calendars couldn’t be saved on this computer. Is the disk full?"),
    }.get(problem.kind, _("Something went wrong. Try again later."))


def status(manager: Accounts, account: Account) -> str:
    """In a few words, for a row."""
    problem = manager.problems.get(account.id)
    if manager.syncing(account.id):
        return _("syncing…")
    if problem and problem.kind == accounts.PASSWORD:
        return _("sign in again")
    if problem and problem.kind == accounts.OFFLINE:
        return _("the server didn’t answer")
    if problem and problem.calendar:
        return _("“{calendar}” didn’t sync").format(calendar=problem.calendar)
    if problem:
        return _("didn’t sync")
    if account.synced:
        at = datetime.fromtimestamp(account.synced)
        if at.date() == datetime.now().date():
            return _("synced at {time}").format(time=fmt_time(at))
        return _("synced {when}").format(when=fmt_when(at))
    return _("not synced yet")


def host(account: Account) -> str:
    return urlsplit(account.address).hostname or account.address


def _icon(name: str) -> Gtk.Image:
    return Gtk.Image(
        icon_name=name,
        valign=Gtk.Align.CENTER,
        css_classes=["account-icon"],
        accessible_role=Gtk.AccessibleRole.PRESENTATION,
    )


class _Page(Adw.NavigationPage):
    """A page of the dialog, with its action at the end of the header (as in FormDialog)."""

    def __init__(self, title: str, action: str = "", on_action=None, closable: bool = False):
        super().__init__(title=title)
        self.box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=20, css_classes=["form"])
        self.bar = header = Adw.HeaderBar(show_start_title_buttons=False, show_end_title_buttons=closable)
        self.action = None
        if action:
            self.busy = Adw.Spinner(visible=False)
            self.action = Gtk.Button(label=action, use_underline=True, css_classes=["suggested-action"])
            self.action.connect("clicked", lambda _b: on_action())
            header.pack_end(self.action)
            header.pack_end(self.busy)
        view = Adw.ToolbarView(
            content=Gtk.ScrolledWindow(
                child=self.box, hscrollbar_policy=Gtk.PolicyType.NEVER, propagate_natural_height=True
            )
        )
        view.add_top_bar(header)
        self.set_child(view)


def _rows(*rows: Gtk.Widget) -> Gtk.ListBox:
    box = Gtk.ListBox(css_classes=["boxed-list"], selection_mode=Gtk.SelectionMode.NONE)
    for row in rows:
        box.append(row)
    return box


class _SignIn(_Page):
    """The address, name and password; on_done(address, user, password, found)."""

    def __init__(self, manager: Accounts, service: Service, on_done, account: Account | None = None):
        super().__init__(
            account.name if account else _(service.name), _("Sign _In"), self._sign_in, account is not None
        )
        self._manager, self._service, self._on_done, self._account = manager, service, on_done, account
        self._looking: Gio.Cancellable | None = None
        self.address = Adw.EntryRow(
            title=_("Server _Address"), use_underline=True, input_purpose=Gtk.InputPurpose.URL
        )
        self.user = Adw.EntryRow(
            title=_(service.user),
            use_underline=True,
            input_purpose=Gtk.InputPurpose.EMAIL if service.address else Gtk.InputPurpose.FREE_FORM,
        )
        self.password = Adw.PasswordEntryRow(title=_(service.password), use_underline=True)
        if account:  # only the password is new
            self._fields = [self.password]
        else:
            self._fields = [*([] if service.address else [self.address]), self.user, self.password]
        for row in self._fields:
            row.set_activates_default(True)
            row.connect("changed", lambda _r: self._changed())
        self.box.append(_rows(*self._fields))
        self._error = Gtk.Label(
            xalign=0, wrap=True, visible=False, css_classes=["caption", "error"], margin_start=16
        )
        self.box.append(self._error)
        if service.hint:
            self.box.append(note(_(service.hint)))
        self.connect("hidden", lambda _p: self.stop())
        self._changed()

    def focus(self) -> None:
        self._fields[0].grab_focus()

    def _changed(self) -> None:
        self._error.set_visible(False)
        self.password.remove_css_class("error")
        filled = all(row.get_text().strip() for row in self._fields)
        self.action.set_sensitive(filled and self._looking is None)

    def stop(self) -> None:
        if self._looking is not None:
            self._looking.cancel()
        self._wait(None)

    def _wait(self, looking: Gio.Cancellable | None) -> None:
        self._looking = looking
        self.busy.set_visible(looking is not None)
        for row in self._fields:
            row.set_sensitive(looking is None)
        self._changed()

    def _sign_in(self) -> None:
        password = self.password.get_text()
        if self._account:
            self._wait(self._manager.change_password(self._account, password, self._password_changed))
            return
        from ..model.caldav import DavError, full_address

        user = self.user.get_text().strip()
        try:
            address = self._service.address or full_address(self.address.get_text())
        except DavError as e:
            self._fail(Problem(e.kind, str(e)))
            return

        def looked(found, problem: Problem | None) -> None:
            self._wait(None)
            if problem is None and not found.calendars:
                problem = Problem("address", "The account has no calendars")
            if problem:
                self._fail(problem)
            else:
                self._on_done(address, user, password, found)

        self._wait(self._manager.look(address, user, password, looked))

    def _password_changed(self, problem: Problem | None) -> None:
        self._wait(None)
        if problem:
            self._fail(problem)
        else:
            self._on_done()

    def _fail(self, problem: Problem) -> None:
        print(f"Din: couldn't sign in: {problem.detail}")
        message = explain(problem)
        self._error.set_label(message)
        self._error.set_visible(True)
        self.action.set_label(_("_Try Again"))
        self.announce(message, Gtk.AccessibleAnnouncementPriority.HIGH)
        if problem.kind == accounts.PASSWORD:
            self.password.add_css_class("error")
            self.password.grab_focus()


class AddAccountDialog(Adw.Dialog):
    def __init__(self, manager: Accounts):
        super().__init__(title=_("Add Account"), content_width=460)
        self._manager = manager
        self._nav = Adw.NavigationView()
        self.set_child(self._nav)
        page = _Page(_("Add Account"), closable=True)
        page.box.append(
            Gtk.Label(
                label=_("Din connects by itself. No other calendar app is needed."),
                xalign=0,
                wrap=True,
                css_classes=["dimmed"],
            )
        )
        rows = []
        for service in SERVICES:
            row = Adw.ActionRow(title=_(service.name), subtitle=_(service.subtitle), activatable=True)
            row.add_prefix(_icon(service.icon))
            row.add_suffix(Gtk.Image(icon_name="go-next-symbolic"))
            row.connect("activated", lambda _r, s=service: self._choose_service(s))
            rows.append(row)
        page.box.append(_rows(*rows))
        page.box.append(
            note(
                _(
                    "Only calendars and tasks are used. Passwords go into your computer’s "
                    "password store, never into Din’s files."
                ),
                "channel-secure-symbolic",
            )
        )
        self._nav.add(page)
        fit_height(self, page.bar, page.box)
        self.connect("closed", lambda _d: self._stop())

    def _stop(self) -> None:
        page = self._nav.get_visible_page()
        if isinstance(page, _SignIn):
            page.stop()

    def _choose_service(self, service: Service) -> None:
        page = _SignIn(self._manager, service, lambda *found: self._choose_calendars(service, *found))
        self._nav.push(page)
        self.set_default_widget(page.action)
        page.focus()

    def _choose_calendars(self, service: Service, address: str, user: str, password: str, found) -> None:
        links = links_of(found)
        checks: list[tuple[Gtk.CheckButton, Link]] = []

        def add() -> None:
            for check, link in checks:
                link.id = str(uuid.uuid4()) if check.get_active() else ""
            name = service.name if service.id != accounts.CALDAV else urlsplit(address).hostname
            self._manager.add(service.id, name, address, user, password, found, links)
            self.close()

        page = _Page(_(service.name), _("_Add"), add)

        def changed(*_args) -> None:
            page.action.set_sensitive(any(check.get_active() for check, _link in checks))

        for kind, title in (("events", _("Calendars")), ("tasks", _("Task Lists"))):
            rows = []
            for link in links:
                if link.kind != kind:
                    continue
                check = Gtk.CheckButton(
                    active=True,
                    valign=Gtk.Align.CENTER,
                    css_classes=["calendar-check", check_css_class(link.color or DEFAULT_COLOR)],
                )
                check.connect("toggled", changed)
                checks.append((check, link))
                row = Adw.ActionRow(title=link.name, use_markup=False, activatable_widget=check)
                if link.readonly:
                    row.set_subtitle(_("Read-only"))
                row.add_prefix(check)
                rows.append(row)
            if rows:
                part = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
                part.append(Gtk.Label(label=title, xalign=0, css_classes=["heading"]))
                part.append(_rows(*rows))
                page.box.append(part)
        if other := self._manager.backend.also_in_gnome(address, user):
            page.box.append(
                note(
                    _(
                        "“{account}” in GNOME’s Online Accounts seems to be the same account. Turn off "
                        "Calendar for it there, or its events show twice."
                    ).format(account=other),
                    "dialog-warning-symbolic",
                )
            )
        page.box.append(note(_("Those you leave out stay on the server. You can add them later.")))
        self._nav.push(page)
        self.set_default_widget(page.action)


class PasswordDialog(Adw.Dialog):
    """Sign in again: only the password."""

    def __init__(self, manager: Accounts, account: Account, on_done: Callable[[], None]):
        super().__init__(title=account.name, content_width=440)

        def done() -> None:
            self.close()
            on_done()

        self._page = _SignIn(manager, service_of(account), done, account)
        nav = Adw.NavigationView()
        nav.add(self._page)
        self.set_child(nav)
        self.set_default_widget(self._page.action)
        self.set_focus(self._page.password)
        self.connect("closed", lambda _d: self._page.stop())


class AccountsPage(Adw.PreferencesPage):
    """Preferences: the accounts, how often they sync, and where else calendars come from."""

    def __init__(self, window):
        super().__init__(title=_("Accounts"), icon_name="avatar-default-symbolic", name="accounts")
        self._window, self._manager, self._backend = window, window.accounts, window.backend
        self._config = window.config
        self._rows: list[Gtk.Widget] = []
        self._own: AccountPage | None = None  # the page of an account, when it's open
        self._handlers: list[tuple[object, int]] = []  # only while shown (see CalendarsPage)
        self.connect("map", lambda *_args: self._follow(True))
        self.connect("unmap", lambda *_args: self._follow(False))

        self._list = Adw.PreferencesGroup(title=_("Accounts"))
        self._list.set_description(
            _("Din connects to these by itself. Passwords are kept in your computer’s password store.")
        )
        self._add = add_row(_("_Add Account…"), "list-add-symbolic", window.add_account)
        self._add.set_visible(accounts.available())
        self.add(self._list)

        self._syncing = Adw.PreferencesGroup(title=_("Syncing"))
        every = Adw.ComboRow(
            title=_("_Check for Changes"),
            use_underline=True,
            model=Gtk.StringList.new([_every(n) for n in EVERY]),
        )
        now = self._config["sync-interval"]
        every.set_selected(EVERY.index(now) if now in EVERY else 1)
        every.connect("notify::selected", lambda r, _p: self._set("sync-interval", EVERY[r.get_selected()]))
        self._syncing.add(every)
        metered = Adw.SwitchRow(
            title=_("Sync on _Mobile Data"),
            subtitle=_("Otherwise it waits when the connection is charged by use"),
            use_underline=True,
            active=self._config["sync-metered"],
        )
        metered.connect("notify::active", lambda r, _p: self._set("sync-metered", r.get_active()))
        self._syncing.add(metered)
        self._syncing.add(add_row(_("_Sync Now"), "view-refresh-symbolic", window.refresh_calendars))
        self.add(self._syncing)

        gnome = Adw.PreferencesGroup(title=_("GNOME’s Online Accounts"))
        gnome.set_description(
            _("Google, Microsoft 365 and Exchange accounts are added in GNOME Settings, and show in Din too.")
        )
        gnome.add(add_row(_("_Online Accounts"), "adw-external-link-symbolic", open_online_accounts))
        self.add(gnome)

        moving = Adw.PreferencesGroup(title=_("Moving From Another App"))
        moving.add(add_row(_("_Bring Calendars Over…"), "din-bring-over-symbolic", window.bring_calendars))
        self.add(moving)
        self._rebuild()

    def _set(self, key: str, value: object) -> None:
        self._config[key] = value

    def _follow(self, follow: bool) -> None:
        for source, handler in self._handlers:
            source.disconnect(handler)
        self._handlers = []
        if follow:
            for source, signal in ((self._manager, "changed"), (self._backend, "calendars-changed")):
                self._handlers.append((source, source.connect(signal, lambda *_args: self._rebuild())))
            self._rebuild()

    def _rebuild(self) -> None:
        for row in self._rows:
            self._list.remove(row)
        self._rows = [self._computer(), *(self._row(a) for a in self._manager.all), self._add]
        for row in self._rows:
            self._list.add(row)
        self._syncing.set_visible(bool(self._manager.all))

    def _computer(self) -> Adw.ActionRow:
        def here(cals) -> int:
            return sum(calendar_group(c)[0] == 0 for c in cals.values())

        n, m = here(self._backend.calendars), here(self._backend.task_lists)
        row = Adw.ActionRow(
            title=_("On This Computer"),
            subtitle=_("{calendars}, {lists}").format(
                calendars=ngettext("{n} calendar", "{n} calendars", n).format(n=n),
                lists=ngettext("{n} task list", "{n} task lists", m).format(n=m),
            ),
        )
        row.add_prefix(_icon("din-computer-symbolic"))
        return row

    def _row(self, account: Account) -> Adw.ActionRow:
        row = Adw.ActionRow(
            title=account.name,
            subtitle=_("{place} · {status}").format(
                place=account.user if account.service == accounts.ICLOUD else host(account),
                status=status(self._manager, account),
            ),
            use_markup=False,
            activatable=True,
        )
        row.add_prefix(_icon(service_of(account).icon))
        if account.id in self._manager.problems:
            row.add_suffix(Gtk.Image(icon_name="dialog-warning-symbolic", css_classes=["warning"]))
        row.add_suffix(Gtk.Image(icon_name="go-next-symbolic"))
        row.connect("activated", lambda _r: self.open(account))
        return row

    def open(self, account: Account) -> None:
        dialog = self.get_ancestor(PreferencesDialog)
        page = AccountPage(self._window, account, dialog.pop_subpage)
        dialog.push_subpage(subpage(account.name, page))


def _every(minutes: int) -> str:
    if not minutes:
        return _("Only when asked")
    if minutes == 60:
        return _("Every hour")
    return ngettext("Every {n} minute", "Every {n} minutes", minutes).format(n=minutes)


class AccountPage(Adw.PreferencesPage):
    """One account: which of its calendars are used, when it synced, signing in again,
    and removing it."""

    def __init__(self, window, account: Account, close: Callable[[], None]):
        super().__init__()
        self._window, self._manager, self._account, self._close = window, window.accounts, account, close
        self._handler: int | None = None
        self.connect("map", lambda *_args: self._follow(True))
        self.connect("unmap", lambda *_args: self._follow(False))

        self._groups: dict[str, tuple[Adw.PreferencesGroup, list]] = {}
        for kind, title in (("events", _("Calendars")), ("tasks", _("Task Lists"))):
            group = Adw.PreferencesGroup(title=title)
            self._groups[kind] = (group, [])
            self.add(group)
        self._shown: list | None = None

        syncing = Adw.PreferencesGroup(title=_("Syncing"))
        self._last = Adw.ActionRow(title=_("Last Synced"))
        self._warning = Gtk.Image(icon_name="dialog-warning-symbolic", css_classes=["warning"])
        self._last.add_suffix(self._warning)
        syncing.add(self._last)
        syncing.add(add_row(_("_Sync Now"), "view-refresh-symbolic", self._sync))
        self.add(syncing)

        signing = Adw.PreferencesGroup(title=_("Sign-In"))
        address = Adw.ActionRow(title=_("Server Address"), use_markup=False, subtitle_selectable=True)
        address.set_subtitle(account.address)
        signing.add(address)
        user = Adw.ActionRow(title=_("User Name"), use_markup=False, subtitle_selectable=True)
        user.set_subtitle(account.user)
        signing.add(user)
        signing.add(add_row(_("Change _Password…"), "din-password-symbolic", self._change_password))
        self.add(signing)

        remove = Adw.ButtonRow(title=_("_Remove Account…"), use_underline=True)
        remove.add_css_class("destructive-action")
        remove.connect("activated", lambda _r: self._remove())
        danger = Adw.PreferencesGroup()
        danger.add(remove)
        self.add(danger)
        self._update()

    def _follow(self, follow: bool) -> None:
        if self._handler is not None:
            self._manager.disconnect(self._handler)
            self._handler = None
        if follow:
            self._handler = self._manager.connect("changed", lambda *_args: self._update())
            self._update()

    def _update(self) -> None:
        account, manager = self._account, self._manager
        problem = manager.problems.get(account.id)
        self._warning.set_visible(problem is not None)
        when = fmt_when(datetime.fromtimestamp(account.synced)) if account.synced else _("Not yet")
        if manager.syncing(account.id):
            when = _("Syncing…")
        elif problem and problem.calendar:
            when += "\n" + _(
                "“{calendar}” isn’t on the server any more, or can’t be read. Its copy stays here."
            ).format(calendar=problem.calendar)
        elif problem:
            when += "\n" + explain(problem)
        self._last.set_subtitle(when)
        # The switches are made anew only when there's something else to show: a switch
        # just pressed keeps the keyboard's focus.
        shown = [(link.url, link.kind, link.name, link.readonly, bool(link.id)) for link in account.links]
        if shown == self._shown:
            return
        self._shown = shown
        for kind, (group, rows) in self._groups.items():
            for row in rows:
                group.remove(row)
            rows[:] = [self._switch(link) for link in account.links if link.kind == kind]
            for row in rows:
                group.add(row)
            group.set_visible(bool(rows))

    def _switch(self, link: Link) -> Adw.SwitchRow:
        row = Adw.SwitchRow(title=link.name, use_markup=False, active=bool(link.id))
        if link.readonly:
            row.set_subtitle(_("Read-only"))
        row.add_prefix(
            Gtk.Box(
                valign=Gtk.Align.CENTER,
                css_classes=["calendar-color-dot", color_css_class(link.color or DEFAULT_COLOR)],
                accessible_role=Gtk.AccessibleRole.PRESENTATION,
            )
        )

        def changed(row: Adw.SwitchRow, _pspec) -> None:
            entry = next(i for i, link_ in enumerate(self._account.links) if link_ is link)
            url, kind, name, readonly, _on = self._shown[entry]
            self._shown[entry] = (url, kind, name, readonly, row.get_active())
            self._manager.use(self._account, link, row.get_active())

        row.connect("notify::active", changed)
        return row

    def _sync(self) -> None:
        if self._window.config["work-offline"]:
            self._window.toast(_("You’re working offline"))
        else:
            self._manager.sync(self._account.id, asked=True)

    def _change_password(self) -> None:
        PasswordDialog(self._manager, self._account, lambda: self._window.toast(_("Signed in"))).present(self)

    def _remove(self) -> None:
        dialog = Adw.AlertDialog(
            heading=_("Remove Account?"),
            body=_(
                "“{name}” and its calendars will no longer show in Din. Nothing changes on the server."
            ).format(name=self._account.name),
        )
        dialog.add_response("cancel", _("_Cancel"))
        dialog.add_response("remove", _("_Remove"))
        dialog.set_response_appearance("remove", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_close_response("cancel")

        def answered(_dialog, response: str) -> None:
            if response == "remove":
                self._close()
                self._manager.remove(self._account)

        dialog.connect("response", answered)
        dialog.present(self)
