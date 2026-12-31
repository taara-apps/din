# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""The Preferences pages: every setting is there, once, and has its own Alt key."""

import gc
import re
from importlib.resources import files
from time import monotonic
from unittest.mock import MagicMock
from weakref import ref

import pytest

import din.application  # noqa: F401  (loads the UI files)
from din.resources import RESOURCE_BASE

from gi.repository import Adw, GLib, Gtk  # isort: skip

if not Gtk.init_check():
    pytest.skip("needs a display", allow_module_level=True)
Adw.init()

from din.application import Application
from din.config import Config
from din.widgets.draw import set_time_format
from din.widgets.letgo import let_go
from din.widgets.preferences import PreferencesDialog, _rows_in

PAGES = {
    "general": "style compact app_icon open_with new_event_calendar default_duration default_reminder "
    "all_day_reminder snap_minutes",
    "views": "first_weekday week_span hide_weekends week_numbers show_tasks tasks_at_time show_year_view "
    "second_calendar time_format time_zone second_timezone shade_work_hours work_hours",
    "notifications": "event_reminders leave_reminders task_reminders morning_summary snooze_minutes "
    "missed_reminders run_in_background autostart",
    "online_extras": "work_offline online show_weather weather_place temperature_unit check_updates",
    "advanced": "app_name quick_add_command share_with_gnome system_search",
}


@pytest.fixture(scope="module")
def builder() -> Gtk.Builder:
    return Gtk.Builder.new_from_resource(f"{RESOURCE_BASE}/ui/preferences.ui")


@pytest.mark.parametrize("name", PAGES)
def test_each_page_has_its_settings_in_order(builder, name):
    rows = list(_rows_in(builder.get_object(name)))
    # Style's switch is the toggle group in its row.
    ids = ["style" if row.get_title() == "Style" else row.get_buildable_id() for row in rows]
    assert ids == PAGES[name].split()


@pytest.mark.parametrize("name", PAGES)
def test_no_two_settings_on_a_page_share_an_alt_key(builder, name):
    titles = [row.get_title() for row in _rows_in(builder.get_object(name)) if row.get_use_underline()]
    keys = [title[title.index("_") + 1].lower() for title in titles if "_" in title]
    assert len(set(keys)) == len(keys), titles


def test_every_setting_does_something(builder):
    """Each is filled in by the app, and the app fills in none that aren't there."""
    source = files("din").joinpath("application.py").read_text("utf-8")
    used = set(re.findall(r'(?:get|combo|switch)\(\s*"(\w+)"', source))
    assert set(" ".join(PAGES.values()).split()) | set(PAGES) <= used
    assert all(builder.get_object(name) for name in used if "_" in name)


def test_every_look_of_the_icon_can_be_chosen():
    from din import desktop
    from din.config import Config
    from din.widgets.iconrow import LOOKS, IconRow

    known = Config().settings.props.settings_schema.get_key("app-icon").get_range().unpack()
    assert known == ("enum", list(LOOKS))
    theme = Gtk.IconTheme()
    theme.add_resource_path(f"{RESOURCE_BASE}/icons")
    assert all(theme.has_icon(f"din-look-{look}") and desktop._icon(look) for look in LOOKS)
    chosen = []
    row = IconRow(title="App Icon")
    row.fill("print", lambda look: chosen.append(look) or ("print" if look == "kde" else look))
    row._buttons["glow"].set_active(True)
    assert chosen == ["glow"] and not row._buttons["print"].get_active()
    row._buttons["kde"].set_active(True)  # can't be: it goes back
    assert row._buttons["print"].get_active() and not row._buttons["kde"].get_active()


@pytest.fixture
def zones():
    config = Config()
    config["time-zone"], config["second-timezone"] = "Europe/Paris", "Asia/Tokyo"
    yield
    for key in ("time-zone", "second-timezone"):
        config.settings.reset(key)


def opened(monkeypatch) -> tuple[PreferencesDialog, MagicMock]:
    """Preferences as the app opens it, not on screen, and the app's stand-in."""
    shown = []
    monkeypatch.setattr(PreferencesDialog, "present", lambda dialog, _window: shown.append(dialog))
    app = MagicMock(config=Config())
    app.window.config = app.config
    app.window.get_width.return_value = 1280
    Application._show_preferences(app)
    return shown.pop(), app


def page_of(dialog: PreferencesDialog, name: str) -> Adw.PreferencesPage:
    return next(page for page in dialog._pages if page.get_name() == name)


def test_a_page_is_laid_out_only_once_it_is_opened(monkeypatch):
    dialog, _app = opened(monkeypatch)
    there = lambda: [page.get_name() for page in dialog._pages if page.get_parent()]  # noqa: E731
    assert there() == ["general"]
    dialog._select("data")
    dialog._select("general")
    dialog._select("data")
    assert there() == ["general", "data"] and dialog._stack.get_visible_child_name() == "data"


def test_search_finds_the_settings_of_pages_not_opened_yet(monkeypatch):
    dialog, _app = opened(monkeypatch)
    dialog._search.set_text("second time zone")
    dialog._update_search()
    assert dialog._results.get_row_at_index(0).setting.get_buildable_id() == "second_timezone"
    dialog._open_first_result()
    assert dialog._stack.get_visible_child_name() == "views"


def test_search_leaves_out_a_hidden_group(monkeypatch):
    dialog, _app = opened(monkeypatch)
    found = lambda: [row.get_title() for _page, row in dialog._settings()]  # noqa: E731
    row = next(row for _page, row in dialog._settings() if row.get_title() == "_Morning Summary")
    row.get_ancestor(Adw.PreferencesGroup).set_visible(False)
    assert "_Morning Summary" not in found() and "_Tasks Due" not in found() and "Snoo_ze For" in found()


def test_the_morning_summarys_time_follows_the_time_format(monkeypatch):
    dialog, app = opened(monkeypatch)
    app.window.apply_settings.side_effect = lambda: set_time_format(app.config["time-format"])
    rows = {row.get_buildable_id(): row for _page, row in dialog._settings()}
    try:
        rows["time_format"].set_selected(1)
        assert "AM" in rows["morning_summary"].get_subtitle()
        rows["time_format"].set_selected(2)
        assert "AM" not in rows["morning_summary"].get_subtitle()
    finally:
        app.config.settings.reset("time-format")
        set_time_format(app.config["time-format"])


def test_looking_at_the_time_zones_changes_nothing(monkeypatch, zones):
    dialog, app = opened(monkeypatch)
    rows = {row.get_buildable_id(): row for row in _rows_in(page_of(dialog, "views"))}
    dialog._select("views")
    page = page_of(dialog, "views")
    window = Adw.Window(default_width=1200, default_height=900)
    window.present()
    Adw.Dialog.present(dialog, window)  # the zones are filled in once the page really shows
    end = monotonic() + 5
    while not page.get_mapped():
        assert monotonic() < end
        GLib.MainContext.default().iteration(False)
    zones = [rows[name].get_selected_item().get_string() for name in ("time_zone", "second_timezone")]
    assert zones == ["Europe/Paris", "Asia/Tokyo"]
    assert (app.config["time-zone"], app.config["second-timezone"]) == ("Europe/Paris", "Asia/Tokyo")
    app.window.apply_settings.assert_not_called()
    rows["second_timezone"].set_selected(0)  # and choosing one still does
    assert app.config["second-timezone"] == ""
    app.window.apply_settings.assert_called_once()
    window.destroy()


@pytest.mark.parametrize("gnome", [True, False])
def test_pages_never_opened_are_freed_with_the_dialog(monkeypatch, gnome):
    """Also if the answer whether GNOME Settings is there comes after it's closed."""
    ask = lambda then: GLib.idle_add(lambda: then(gnome) and False)  # noqa: E731
    monkeypatch.setattr("din.widgets.accounts.when_gnome_settings_known", ask)
    dialog = opened(monkeypatch)[0]
    them = [ref(dialog), *map(ref, dialog._pages)]
    let_go(dialog)
    del dialog
    for _ in range(3):
        while GLib.MainContext.default().iteration(False):
            pass
        gc.collect()
    assert not [it for it in them if it() is not None]
