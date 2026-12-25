# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Search: what the text in the window's search bar finds, in place of the views, and the
recent searches while nothing is typed yet."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime

from gi.repository import Adw, GLib, Gtk

from ..config import Config
from ..i18n import N_, _, ngettext
from ..model.dates import date_format
from ..model.eds import Backend
from ..model.models import Occurrence
from ..resources import RESOURCE_BASE
from .dialogs import add_row
from .draw import fmt_date_time, relative_day
from .emptypage import EmptyPage
from .style import event_dot

RECENT = 5
FIRST_RESULTS = 20  # rows shown at once, usually more than fit; the rest when Din is idle
RESULTS_STEP = 10
READ_MS = 1000  # results shown this long were looked at, not typed past


def how_far(occ: Occurrence) -> str:
    """ "Past", "Now", "Today" or "In 2 days", for a search result."""
    now = datetime.now()
    if occ.end <= now:
        return _("Past")
    if occ.start <= now:
        return _("Now")
    days = (occ.start.date() - now.date()).days
    if days < 2:
        return relative_day(occ.start.date())
    return ngettext("In {n} day", "In {n} days", days).format(n=days)


@Gtk.Template(resource_path=f"{RESOURCE_BASE}/ui/search.ui")
class SearchPage(Adw.Bin):
    """Follows the search bar and its entry, which stay in the window's header."""

    __gtype_name__ = "DinSearchPage"

    stack: Gtk.Stack = Gtk.Template.Child()
    results: Gtk.ListBox = Gtk.Template.Child()
    recent: Gtk.ListBox = Gtk.Template.Child()
    nothing: Adw.Bin = Gtk.Template.Child()

    def __init__(
        self,
        backend: Backend,
        config: Config,
        bar: Gtk.SearchBar,
        entry: Gtk.SearchEntry,
        on_shown: Callable[[bool], None],
        on_open: Callable[[Occurrence], None],
    ):
        """on_shown: there's something to show here, or no longer. on_open: a result was picked."""
        super().__init__()
        self._backend, self._config = backend, config
        self._bar, self._entry = bar, entry
        self._on_shown, self._on_open = on_shown, on_open
        self._found = ""  # the search on screen, if it found something
        self._found_at = 0  # and since when
        self._read = ""  # the last one that was on screen long enough to be read
        self._results_text = ""  # what the rows of results are for
        self._more = 0  # the idle source adding the rest of them
        self._no_results = EmptyPage("din-no-results-symbolic", _("No Results"), "")
        self.nothing.set_child(self._no_results)
        entry.connect("search-changed", lambda *_args: self.update())
        bar.connect("notify::search-mode-enabled", lambda *_args: self.update())
        self.results.connect("row-activated", self._on_result_activated)

    def refresh(self) -> None:
        """The calendars or the time of day changed."""
        if self._bar.get_search_mode():
            self.update()

    def update(self) -> None:
        if self._more:
            GLib.source_remove(self._more)
            self._more = 0
        text = self._entry.get_text().strip()
        open_ = self._bar.get_search_mode()
        if not (open_ and text):
            self._remember()
        recent = self._config["recent-searches"] if open_ and not text else []
        searching = open_ and bool(text or recent)
        self._on_shown(searching)
        # The same search again (a calendar changed): as many rows as there are now, or
        # the list would jump under someone who scrolled down.
        rows = self.results.observe_children().get_n_items() if text == self._results_text else 0
        self._results_text = text
        self.results.remove_all()
        if not searching:
            return
        if recent:
            self._show_recent(recent)
            return
        results = self._backend.search(text, datetime.now())
        self._add_results(results, max(rows, FIRST_RESULTS))
        self.stack.set_visible_child_name("results" if results else "empty")
        found = text if results else ""
        if found != self._found:  # not the same search again
            self._note_read()
            self._found, self._found_at = found, GLib.get_monotonic_time()
        if not results:
            self._suggest(text)

    # -- what it found -------------------------------------------------------------

    def _add_results(self, results: list[Occurrence], at_once: int) -> None:
        """Rows for the first ones now, and for the rest a few at a time while idle."""
        for occ in results[:at_once]:
            self.results.append(self._result_row(occ))
        rest = results[at_once:]

        def more() -> bool:
            for occ in rest[:RESULTS_STEP]:
                self.results.append(self._result_row(occ))
            del rest[:RESULTS_STEP]
            if rest:
                return GLib.SOURCE_CONTINUE
            self._more = 0
            return GLib.SOURCE_REMOVE

        if rest:
            self._more = GLib.idle_add(more)

    def _result_row(self, occ: Occurrence) -> Adw.ActionRow:
        cal = self._backend.calendar(occ.event.calendar)
        when = occ.start.strftime(date_format(N_("%a, %b %-d, %Y")))
        if not occ.is_banner:
            when = fmt_date_time(when, occ.start)
        parts = [when] + ([occ.event.location] if occ.event.location else [])
        row = Adw.ActionRow(
            title=occ.event.title,
            subtitle=" · ".join(parts),
            use_markup=False,
            activatable=True,
            tooltip_text=cal.name if cal else None,
            css_classes=["result"],
        )
        row.add_prefix(event_dot(occ.color))
        row.add_suffix(Gtk.Label(label=how_far(occ), css_classes=["dimmed", "caption"]))
        row.occurrence = occ
        return row

    def _on_result_activated(self, _list, row) -> None:
        self._read, self._found = self._found, ""  # however quickly it was picked
        self._bar.set_search_mode(False)
        self._on_open(row.occurrence)

    def _suggest(self, text: str) -> None:
        """Nothing was found: a word that would find something, if there's one like it."""
        guess = self._backend.suggest(text)
        quoted = _("Nothing matches “{text}”.").format(text=text)
        self._no_results.set_text(
            _("{nothing} Did you mean this?").format(nothing=quoted)
            if guess
            else _("{nothing} Try a different search.").format(nothing=quoted)
        )
        self._no_results.set_button(
            _("Search for “{text}”").format(text=guess) if guess else None,
            lambda: self._entry.set_text(guess),
        )

    # -- recent searches -----------------------------------------------------------

    def _note_read(self) -> None:
        """Another search follows, or none. Words that are typed or erased letter by letter
        pass too quickly to count."""
        if self._found and GLib.get_monotonic_time() - self._found_at >= READ_MS * 1000:
            self._read = self._found

    def _remember(self) -> None:
        """What was searched for, once the search is over: the last results that were read."""
        self._note_read()
        text, self._read, self._found = self._read, "", ""
        if text:
            others = [t for t in self._config["recent-searches"] if t.casefold() != text.casefold()]
            self._config["recent-searches"] = [text, *others][:RECENT]

    def _show_recent(self, recent: list[str]) -> None:
        self.recent.remove_all()
        for text in recent:
            row = Adw.ActionRow(title=text, use_markup=False, activatable=True)
            row.add_prefix(Gtk.Image(icon_name="din-clock-symbolic"))
            row.connect("activated", lambda _r, t=text: self._search_for(t))
            self.recent.append(row)
        clear = add_row(_("Clear Recent Searches"), "window-close-symbolic", self._clear_recent)
        self.recent.append(clear)
        self.stack.set_visible_child_name("recent")

    def _search_for(self, text: str) -> None:
        self._entry.set_text(text)
        self._entry.set_position(-1)
        self._entry.grab_focus()

    def _clear_recent(self) -> None:
        self._config["recent-searches"] = []
        self.update()
        self._entry.grab_focus()
