# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Settings in GSettings (in memory here, see conftest.py)."""

import pytest

from din import config as config_module
from din.config import Config


@pytest.fixture
def config(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    c = Config()
    for key in c.settings.props.settings_schema.list_keys():
        c.settings.reset(key)  # the memory backend lives as long as the test run
    return c


def test_defaults(config):
    assert config["view"] == "month"
    assert (config["width"], config["height"]) == (900, 640)
    assert config["default-calendar"] is None
    assert config["weather-place"] == {}
    assert config["dock"] == ["calendars"]
    assert config["snoozed"] == []
    assert config["hour-zoom"] == 1.0


def test_values_round_trip(config):
    values = {
        "view": "week",
        "default-reminder": -1,
        "hour-zoom": 2,
        "default-calendar": "uid-1",
        "weather-place": {"name": "Montreal", "lat": 45.5, "lon": -73.6},
        "print-options": {"show": "both", "landscape": False},
        "snoozed": [
            {"title": "Lunch", "body": "Today", "day": "2026-11-13", "id": "r1", "at": "2026-11-13T12:00:00"}
        ],
        "world-clocks": ["Asia/Kolkata"],
        "second-timezone": "",
        "time-format": "24h",
        "style": "dark",
    }
    for key, value in values.items():
        config[key] = value
    for key, value in values.items():
        assert config[key] == value, key
    config["default-calendar"] = None
    assert config["default-calendar"] is None


def test_the_name_in_the_window(config):
    assert config.app_name == "Din"
    config["app-name"] = "calendar"
    assert config.app_name == "Calendar"
    config["app-name"] = "din"
    assert config.app_name == "Din"


def test_schema_types_cover_converters(config):
    schema = config.settings.props.settings_schema
    for key in schema.list_keys():
        kind = schema.get_key(key).get_value_type().dup_string()
        assert config_module.to_variant(kind, config[key]).get_type_string() == kind, key
