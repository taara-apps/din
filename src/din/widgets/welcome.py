# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""The first start: begin with an empty calendar, or bring the ones from other apps over."""

from __future__ import annotations

from collections.abc import Callable

from gi.repository import Adw, Gtk

from .. import desktop
from ..i18n import _
from .dialogs import FormDialog, add_row
from .style import color_css_class


class Welcome(Adw.Bin):
    def __init__(self, on_fresh: Callable[[], None], on_bring: Callable[[], None], on_account: Callable):
        super().__init__()
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, valign=Gtk.Align.CENTER)
        box.append(
            Gtk.Image(
                icon_name=desktop.APP_ID, pixel_size=96, accessible_role=Gtk.AccessibleRole.PRESENTATION
            )
        )
        box.append(Gtk.Label(label=_("Welcome to Din"), wrap=True, justify=Gtk.Justification.CENTER))
        box.get_last_child().add_css_class("welcome-title")
        box.append(
            Gtk.Label(
                label=_("Plan your days. Everything stays on this computer unless you add an account."),
                wrap=True,
                justify=Gtk.Justification.CENTER,
                margin_bottom=16,
                css_classes=["dimmed", "welcome-text"],
            )
        )
        rows = Gtk.ListBox(css_classes=["boxed-list"], selection_mode=Gtk.SelectionMode.NONE)
        for title, subtitle, icon, action in (
            (
                _("Start _Fresh"),
                _("A Personal calendar, on this computer"),
                "din-start-fresh-symbolic",
                on_fresh,
            ),
            (
                _("_Bring Calendars Over"),
                _("From GNOME Calendar, Evolution or a file"),
                "din-bring-over-symbolic",
                on_bring,
            ),
            (
                _("_Add an Account"),
                _("Google, Microsoft 365, iCloud, Nextcloud and others"),
                "contact-new-symbolic",
                on_account,
            ),
        ):
            row = Adw.ActionRow(title=title, subtitle=subtitle, use_underline=True, activatable=True)
            row.add_prefix(
                Gtk.Image(
                    icon_name=icon,
                    css_classes=["icon-tile"],
                    valign=Gtk.Align.CENTER,
                    accessible_role=Gtk.AccessibleRole.PRESENTATION,
                )
            )
            row.add_suffix(
                Gtk.Image(icon_name="go-next-symbolic", accessible_role=Gtk.AccessibleRole.PRESENTATION)
            )
            row.connect("activated", lambda _r, act=action: act())
            rows.append(row)
        box.append(rows)
        self.first = rows.get_row_at_index(0)
        clamp = Adw.Clamp(child=box, maximum_size=440, margin_start=16, margin_end=16, margin_bottom=52)
        view = Adw.ToolbarView(
            content=Gtk.ScrolledWindow(child=clamp, hscrollbar_policy=Gtk.PolicyType.NEVER)
        )
        view.add_top_bar(Adw.HeaderBar(show_title=False))
        self.set_child(view)


def bring_dialog(
    calendars: list, on_copy: Callable[[list[str]], None], on_file: Callable[[], None]
) -> FormDialog:
    """calendars: the ones other apps keep on this computer (E.Sources)."""
    checks: dict[str, Gtk.CheckButton] = {}
    rows: list[Gtk.Widget] = []
    for source in calendars:
        check = Gtk.CheckButton(active=True, valign=Gtk.Align.CENTER)
        row = Adw.ActionRow(title=source.get_display_name(), use_markup=False, activatable_widget=check)
        row.add_prefix(check)
        color = source.get_extension("Calendar").get_color()
        if color:
            row.add_suffix(
                Gtk.Box(
                    valign=Gtk.Align.CENTER,
                    css_classes=["calendar-color-dot", color_css_class(color)],
                    accessible_role=Gtk.AccessibleRole.PRESENTATION,
                )
            )
        checks[source.get_uid()] = check
        rows.append(row)

    def copy() -> None:
        on_copy([uid for uid, check in checks.items() if check.get_active()])

    def choose_file(*_args) -> None:
        dialog.close()
        on_file()

    rows.append(add_row(_("Choose a _File Instead…"), "document-open-symbolic", choose_file))
    note = Gtk.Box(spacing=12, margin_start=4)
    note.append(
        Gtk.Image(
            icon_name="dialog-information-symbolic",
            valign=Gtk.Align.START,
            css_classes=["dimmed"],
            accessible_role=Gtk.AccessibleRole.PRESENTATION,
        )
    )
    note.append(
        Gtk.Label(
            label=_(
                "From Thunderbird or another app, export the calendar there and choose the file here. "
                "Online accounts aren’t copied."
            ),
            xalign=0,
            wrap=True,
            css_classes=["caption", "dimmed"],
        )
    )
    dialog = FormDialog(
        _("Bring Calendars Over"),
        _(
            "GNOME Calendar and Evolution keep these on this computer. Din copies them into its own "
            "files. The originals are kept, but turned off so nothing shows twice."
        )
        if calendars
        else _("There are no calendars of GNOME Calendar or Evolution on this computer left to copy."),
        [*rows, note],
        _("_Copy"),
        copy,
    )

    def ready(*_args) -> None:
        dialog.set_ready(any(check.get_active() for check in checks.values()))

    for check in checks.values():
        check.connect("toggled", ready)
    ready()
    return dialog
