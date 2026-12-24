# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

from datetime import date

import pytest

from din.model import holidays, ical

pytest.importorskip("holidays")
TODAY = date(2026, 12, 24)


def days(place):
    comps, _zones = ical.parse_calendar(holidays.calendar_text(place, TODAY))
    return {(c.get_dtstart().as_ical_string(), c.get_summary()) for c in comps}


def test_a_country_and_its_region(monkeypatch):
    monkeypatch.setattr(holidays.GLib, "get_language_names", lambda: ["en_CA.UTF-8", "en_CA", "en", "C"])
    canada, quebec = days("CA"), days("CA-QC")
    assert ("20261225", "Christmas Day") in canada and ("20271225", "Christmas Day") in canada
    assert "20260624" in {d for d, _n in quebec} - {d for d, _n in canada}
    years = {d[:4] for d, _n in canada}
    assert years == {str(y) for y in range(2025, 2032)}


def test_in_your_language_if_it_is_there(monkeypatch):
    monkeypatch.setattr(holidays.GLib, "get_language_names", lambda: ["fr_FR.UTF-8", "fr_FR", "fr", "C"])
    assert ("20260101", "Jour de l'an") in days("CA")
    monkeypatch.setattr(holidays.GLib, "get_language_names", lambda: ["xx", "C"])
    assert ("20261225", "Christmas Day") in days("US")


def test_every_country_has_a_name_and_makes_a_calendar():
    places = holidays.countries()
    assert len(places) > 240 and all(name and len(name) > 2 for _code, name in places)
    for code, _name in places:
        text = holidays.calendar_text(code, TODAY)
        comps, _zones = ical.parse_calendar(text)
        assert len(comps) == text.count("BEGIN:VEVENT")


def test_regions():
    assert dict(holidays.regions("CA"))["QC"] in ("Quebec", "Québec")
    assert holidays.regions("MC") == []
    assert holidays.place_name("CA-QC").endswith(", Canada")


@pytest.mark.parametrize("place", ["XX", "CA-XX", "", "../x", "__class__", "ca"])
def test_unknown_places(place):
    with pytest.raises(ValueError):
        holidays.calendar_text(place, TODAY)


def test_text_is_escaped():
    assert holidays._escape("a, b; c\\d\ne") == "a\\, b\\; c\\\\d\\ne"
