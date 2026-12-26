# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Templates: kept in a file, and used by quick add when the text starts with their name."""

import json
from datetime import datetime, timedelta

import pytest

from din.model.models import Event
from din.model.quickadd import parse
from din.model.templates import FILE, Template, Templates, starts_like, understand, with_name

NOW = datetime(2026, 11, 25, 14, 20)  # a Wednesday
GYM = Template("Gym session", minutes=90, location="Fit Club", reminders=(30,))
SHIFT = Template("Early shift", minutes=480, at=360)
TRIP = Template("Conference", minutes=3 * 1440, all_day=True)
MONDAY = Template("Monday review", minutes=30)
ALL = [Template("Gym"), GYM, SHIFT, TRIP, MONDAY]


def read(text, templates=ALL):
    return understand(text, templates, lambda t, length: parse(t, NOW, length or timedelta(hours=1)))


@pytest.mark.parametrize(
    "text, template, title, start, end, all_day",
    [
        ("gym session friday 6pm", GYM, "Gym session", (27, 18, 0), (27, 19, 30), False),
        ("Gym Session friday 6-7pm", GYM, "Gym session", (27, 18, 0), (27, 19, 0), False),
        ("gym session friday 6pm for 2 hours", GYM, "Gym session", (27, 18, 0), (27, 20, 0), False),
        ("gym session with Sam friday 6pm", GYM, "Gym session with Sam", (27, 18, 0), (27, 19, 30), False),
        ("early shift friday", SHIFT, "Early shift", (27, 6, 0), (27, 14, 0), False),
        ("early shift friday 7am", SHIFT, "Early shift", (27, 7, 0), (27, 15, 0), False),
        ("early shift friday all day", SHIFT, "Early shift", (27, 0, 0), (28, 0, 0), True),
        ("conference friday", TRIP, "Conference", (27, 0, 0), (30, 0, 0), True),
        ("monday review friday 9am", MONDAY, "Monday review", (27, 9, 0), (27, 9, 30), False),
    ],
)
def test_the_text_goes_before_the_template(text, template, title, start, end, all_day):
    quick, found = read(text)
    assert found == template
    assert (quick.title, quick.all_day) == (title, all_day)
    assert (quick.start, quick.end) == (datetime(2026, 11, *start), datetime(2026, 11, *end))


def test_other_text_is_read_as_before():
    for text in ("gymnastics friday 6pm", "lunch at gym session", "", "friday"):
        quick, found = read(text)
        assert found is None and quick == parse(text, NOW)


@pytest.mark.parametrize(
    "text", ["  gym session  friday 6pm with Sam", "early shift friday @ Dock 4", "conference oct 3"]
)
def test_parts_are_in_the_text(text):
    quick, template = read(text)
    assert text[slice(*quick.parts[0][:2])].strip().casefold() == template.name.casefold()
    assert all(0 <= a < b <= len(text) for a, b, _kind in quick.parts)
    assert [p[0] for p in quick.parts] == sorted(p[0] for p in quick.parts)
    if "friday" in text:
        assert "friday" in [text[a:b].strip() for a, b, kind in quick.parts if kind == "date"]


def test_picking_a_name_keeps_the_rest():
    assert with_name("gy", parse("gy", NOW), "Gym session") == "Gym session "
    text = with_name("gy friday 6pm", parse("gy friday 6pm", NOW), "Gym session")
    assert text == "Gym session friday 6pm "


def test_starts_like():
    assert starts_like("Gym with Priya", "gy") and starts_like("Gym with Priya", "pri gym")
    assert not starts_like("Gym with Priya", "ym") and starts_like("Anything", "")


def test_from_an_event_and_back():
    ev = Event("Gym  session", datetime(2026, 11, 2, 7), datetime(2026, 11, 2, 8), location="Fit Club")
    ev.reminders, ev.notes, ev.color, ev.travel_minutes = [30, 60], "Bring a towel", "#e66100", 15
    template = Template.of(ev, at=True)
    assert (template.name, template.minutes, template.at) == ("Gym session", 60, 420)
    new = template.fill(Event("x", NOW, NOW, location="Elsewhere"))
    assert new.location == "Elsewhere" and new.reminders == [30, 60] and new.notes == "Bring a towel"
    new.reminders.append(5)
    assert template.reminders == (30, 60)
    whole_day = Event("x", NOW, NOW, all_day=True)
    assert new.travel_minutes == 15 and template.fill(whole_day).travel_minutes == 0


def test_kept_in_order_and_restored_in_place(tmp_path):
    templates = Templates(tmp_path)
    for t in (GYM, SHIFT, TRIP):
        templates.put(t)
    place = templates.remove(SHIFT)
    templates.put(SHIFT, place)
    templates.save()
    assert Templates(tmp_path).all == [GYM, SHIFT, TRIP]
    assert templates.named("  EARLY   shift") == SHIFT and templates.named("early") is None


@pytest.mark.parametrize("text", ["", "[]", "[" * 9999, '{"templates": 3}', "\x00"])
def test_a_damaged_file_is_set_aside(tmp_path, text):
    (tmp_path / FILE).write_text(text)
    assert Templates(tmp_path).all == []
    assert (tmp_path / FILE).with_suffix(".damaged").read_text() == text


def test_a_bad_template_doesnt_lose_the_others(tmp_path):
    templates = Templates(tmp_path)
    templates.put(GYM)
    templates.save()
    data = json.loads((tmp_path / FILE).read_text())
    good = data["templates"][0]
    data["templates"] += [3, {}, good | {"minutes": 0}, good | {"minutes": True}, good | {"color": "url(x)"}]
    data["templates"] += [good | {"reminders": ["x"]}, good | {"at": 1440}, good | {"name": " "}]
    (tmp_path / FILE).write_text(json.dumps(data))
    assert Templates(tmp_path).all == [GYM]
