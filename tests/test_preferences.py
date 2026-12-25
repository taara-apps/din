# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""The Preferences pages: every setting is there, once, and has its own Alt key."""

import re
from importlib.resources import files

import pytest

import din.application  # noqa: F401  (loads the UI files)
from din.resources import RESOURCE_BASE

from gi.repository import Adw, Gtk  # isort: skip

if not Gtk.init_check():
    pytest.skip("needs a display", allow_module_level=True)
Adw.init()

from din.widgets.preferences import _rows_in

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
