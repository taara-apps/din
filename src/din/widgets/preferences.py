# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Preferences: a sidebar of pages with a search field, and the chosen page next to it.
On narrow windows the sidebar comes first, and a page opens over it."""

from __future__ import annotations

from collections.abc import Iterator

from gi.repository import Adw, GLib, Gtk, Pango

from ..i18n import _
from .dialogs import values_first
from .ink import Ink
from .letgo import let_go

WIDTH, HEIGHT = 900, 880
NARROW = "max-width: 640sp"


class PreferencesDialog(Adw.Dialog):
    """Shows Adw.PreferencesPages, each named in the sidebar by its title and icon.
    (Adw.PreferencesDialog puts its pages in a switcher at the top, which has no room
    for this many.)"""

    __gtype_name__ = "DinPreferencesDialog"

    def __init__(self, pages: list[Adw.PreferencesPage], page_name: str | None = None):
        super().__init__(title=_("Preferences"), content_width=WIDTH, content_height=HEIGHT)
        self.set_size_request(320, 294)  # as small as the smallest window
        # A page joins the stack when it's first chosen: GTK would lay all of them out at once.
        self._pages = pages
        self._stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE)
        self._list = Gtk.ListBox(css_classes=["navigation-sidebar", "preferences-sidebar"])
        self._list.update_property([Gtk.AccessibleProperty.LABEL], [_("Pages")])
        for page in pages:
            _widen(page)
            self._list.append(self._sidebar_row(page.get_title(), page.get_icon_name(), page=page))
        self._list.connect("row-selected", self._on_selected)
        self._list.connect("row-activated", lambda _l, row: self._show_page(row.page))

        self._results = Gtk.ListBox(
            css_classes=["navigation-sidebar", "preferences-sidebar"],
            selection_mode=Gtk.SelectionMode.NONE,
        )
        self._results.update_property([Gtk.AccessibleProperty.LABEL], [_("Search results")])
        self._results.set_placeholder(
            Gtk.Label(label=_("No Results Found"), margin_top=12, css_classes=["dimmed"])
        )
        self._results.connect("row-activated", lambda _l, row: self._show_setting(row.page, row.setting))
        self._lists = Gtk.Stack()
        self._pages_list = Ink(self._list)
        self._lists.add_child(self._pages_list)
        self._lists.add_child(self._results)

        self._search = Gtk.SearchEntry(
            placeholder_text=_("Search"), margin_start=12, margin_end=12, margin_bottom=6
        )
        self._search.add_css_class("preferences-search")
        self._search.update_property([Gtk.AccessibleProperty.LABEL], [_("Search Preferences")])
        self._search.connect("search-changed", lambda *_args: self._update_search())
        self._search.connect("activate", lambda *_args: self._open_first_result())
        self._search.connect("stop-search", lambda *_args: self._stop_search())
        self._search.set_key_capture_widget(self)

        side = Adw.ToolbarView(
            content=Gtk.ScrolledWindow(child=self._lists, hscrollbar_policy=Gtk.PolicyType.NEVER)
        )
        side.add_top_bar(
            _title_bar(Gtk.Label(label=_("Preferences"), css_classes=["heading"], margin_start=8))
        )
        side.add_top_bar(self._search)

        self._title = Gtk.Label(css_classes=["dialog-title"], ellipsize=Pango.EllipsizeMode.END)
        root = Adw.ToolbarView(content=self._stack)
        root.add_top_bar(_title_bar(self._title))
        self._page = Adw.NavigationPage(title=_("Preferences"), tag="root", child=root)
        self._nav = Adw.NavigationView()
        self._nav.add(self._page)
        self._split = Adw.NavigationSplitView(
            sidebar=Adw.NavigationPage(title=_("Preferences"), child=side),
            content=Adw.NavigationPage(title=_("Settings"), child=self._nav),
            min_sidebar_width=220,
            max_sidebar_width=240,
        )
        self.set_child(self._split)
        narrow = Adw.Breakpoint.new(Adw.BreakpointCondition.parse(NARROW))
        narrow.add_setter(self._split, "collapsed", True)
        self.add_breakpoint(narrow)

        self._select(page_name or pages[0].get_name())
        self._split.set_show_content(page_name is not None)
        self.set_focus(self._list.get_selected_row())

    def let_go(self) -> None:
        """Closed: the pages that were never opened aren't among its widgets (see letgo.py)."""
        for page in self._pages:
            if page.get_parent() is None:
                let_go(page)

    # -- pages --------------------------------------------------------------------

    @staticmethod
    def _sidebar_row(title: str, icon: str | None, subtitle: str = "", **values) -> Gtk.ListBoxRow:
        box = Gtk.Box(spacing=12)
        if icon:
            box.append(Gtk.Image(icon_name=icon, accessible_role=Gtk.AccessibleRole.PRESENTATION))
        texts = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, valign=Gtk.Align.CENTER)
        texts.append(Gtk.Label(label=title, xalign=0, ellipsize=Pango.EllipsizeMode.END))
        if subtitle:
            texts.append(Gtk.Label(label=subtitle, xalign=0, css_classes=["caption", "dimmed"]))
        box.append(texts)
        row = Gtk.ListBoxRow(child=box)
        for name, value in values.items():
            setattr(row, name, value)
        return row

    def _select(self, page_name: str) -> None:
        for i, page in enumerate(self._pages):
            if page.get_name() == page_name:
                self._list.select_row(self._list.get_row_at_index(i))

    def _show_page(self, page: Adw.PreferencesPage) -> None:
        """Also when it's the chosen page already: it may be behind a calendar's page,
        or the list of pages in front of it."""
        self._select(page.get_name())
        self.pop_subpage()
        self._split.set_show_content(True)

    def _on_selected(self, _list, row: Gtk.ListBoxRow | None) -> None:
        if row is None:
            return
        self.pop_subpage()
        if row.page.get_parent() is None:
            self._stack.add_named(row.page, row.page.get_name())
            values_first(row.page)
        self._stack.set_visible_child(row.page)
        self._title.set_label(row.page.get_title())
        self._page.set_title(row.page.get_title())

    def push_subpage(self, page: Adw.NavigationPage) -> None:
        self._nav.push(page)

    def pop_subpage(self) -> None:
        self._nav.pop_to_tag("root")

    # -- search -------------------------------------------------------------------

    def _settings(self) -> Iterator[tuple[Adw.PreferencesPage, Adw.PreferencesRow]]:
        for page in self._pages:
            for row in _rows_in(page):
                if row.get_title():
                    yield page, row

    def _update_search(self) -> None:
        words = self._search.get_text().casefold().split()
        self._lists.set_visible_child(self._results if words else self._pages_list)
        self._results.remove_all()
        if not words:
            return
        for page, row in self._settings():
            title = _plain(row)
            subtitle = row.get_subtitle() or "" if isinstance(row, Adw.ActionRow) else ""
            text = f"{title} {subtitle} {page.get_title()}".casefold()
            if all(word in text for word in words):
                self._results.append(self._sidebar_row(title, None, page.get_title(), page=page, setting=row))

    def _open_first_result(self) -> None:
        row = self._results.get_row_at_index(0)
        if self._search.get_text().strip() and row is not None:
            self._show_setting(row.page, row.setting)

    def _stop_search(self) -> None:
        if self._search.get_text():
            self._search.set_text("")
        else:
            self.close()

    def _show_setting(self, page: Adw.PreferencesPage, row: Gtk.Widget) -> None:
        self._show_page(page)
        self._search.set_text("")
        GLib.idle_add(lambda: row.grab_focus() and False)  # once its page is shown


def subpage(title: str, content: Gtk.Widget) -> Adw.NavigationPage:
    """A page to push on a preferences page, laid out like it."""
    if isinstance(content, Adw.PreferencesPage):
        _widen(content)
    view = Adw.ToolbarView(content=content)
    view.add_top_bar(
        _title_bar(Gtk.Label(label=title, css_classes=["dialog-title"], ellipsize=Pango.EllipsizeMode.END))
    )
    return Adw.NavigationPage(title=title, child=view)


def _title_bar(title: Gtk.Label) -> Adw.HeaderBar:
    """A header bar with its title at the start (after the back button, when there is one)."""
    bar = Adw.HeaderBar(title_widget=Gtk.Box())
    bar.pack_start(title)
    return bar


def _widen(page: Adw.PreferencesPage) -> None:
    """Let the page fill its side of the dialog; libadwaita keeps pages narrow."""
    widget = page
    while widget is not None and not isinstance(widget, Adw.Clamp):
        widget = widget.get_first_child()
    if widget is not None:
        widget.set_maximum_size(720)
        widget.set_tightening_threshold(720)


def _plain(row: Adw.PreferencesRow) -> str:
    """The row's title without its mnemonic's underscore."""
    title = row.get_title()
    return title.replace("_", "", 1) if row.get_use_underline() else title


def _rows_in(widget: Gtk.Widget) -> Iterator[Adw.PreferencesRow]:
    """Those that can be seen: a whole group can be hidden, too."""
    child = widget.get_first_child()
    while child is not None:
        if not child.get_visible():
            pass
        elif isinstance(child, Adw.PreferencesRow):
            yield child
        else:
            yield from _rows_in(child)
        child = child.get_next_sibling()
