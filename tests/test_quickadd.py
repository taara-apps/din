# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

import json
import os
import random
import shutil
import subprocess
from datetime import date, datetime, time, timedelta
from pathlib import Path

import pytest

from din.model.models import Freq
from din.model.quickadd import parse

NOW = datetime(2026, 9, 24, 10, 17)  # a Thursday


def p(text, **kw):
    return parse(text, NOW, **kw)


def test_title_date_time():
    ev = p("Lunch with Sam tomorrow 1pm")
    assert (ev.title, ev.start, ev.end, ev.all_day) == (
        "Lunch with Sam",
        datetime(2026, 9, 25, 13),
        datetime(2026, 9, 25, 14),
        False,
    )


def test_place_with_at_capitalized():
    ev = p("Coffee with Ana at Café Luna friday 9:30am")
    assert (ev.title, ev.location, ev.start) == ("Coffee with Ana", "Café Luna", datetime(2026, 9, 25, 9, 30))


def test_at_lowercase_is_not_a_place():
    ev = p("Look at the report at 3")
    assert (ev.title, ev.location, ev.start.time()) == ("Look at the report", "", time(15))


def test_place_with_at_sign():
    ev = p("Standup @ Room 4 9am")
    assert (ev.title, ev.location, ev.start.time()) == ("Standup", "Room 4", time(9))


@pytest.mark.parametrize(
    "text,start,end",
    [
        ("Meeting 1-2pm", time(13), time(14)),
        ("Workshop 9-5pm", time(9), time(17)),
        ("Party from 10pm to 1am", time(22), time(1)),
        ("Call 14:00", time(14), time(15)),
        ("Lunch noon", time(12), time(13)),
        ("Lunch 1 p.m.", time(13), time(14)),
        ("Lunch 11 a.m. - 1 p.m. with Bo", time(11), time(13)),
    ],
)
def test_times(text, start, end):
    ev = p(text)
    assert (ev.start.time(), ev.end.time()) == (start, end)


def test_duration():
    ev = p("Run tomorrow 7am for 45 min")
    assert (ev.title, ev.end - ev.start) == ("Run", timedelta(minutes=45))


def test_date_only_is_all_day():
    ev = p("Mom's birthday oct 3")
    assert (ev.title, ev.all_day, ev.start, ev.end) == (
        "Mom's birthday",
        True,
        datetime(2026, 10, 3),
        datetime(2026, 10, 4),
    )


def test_past_date_means_next_year():
    assert p("Trip march 1").start.year == 2027


def test_weekdays():
    assert p("Gym friday 6pm").start == datetime(2026, 9, 25, 18)
    assert p("Gym next friday 6pm").start == datetime(2026, 10, 2, 18)
    assert p("Gym thursday 6pm").start == datetime(2026, 9, 24, 18)  # today


def test_numeric_dates_follow_locale_order():
    assert p("Dentist 10/3 2pm").start == datetime(2026, 10, 3, 14)
    assert p("Dentist 10/3 2pm", month_first=False).start == datetime(2026, 3, 10, 14) + timedelta(days=365)


def test_repeats():
    ev = p("Standup every weekday 9am")
    assert (ev.title, ev.freq, ev.byday) == ("Standup", Freq.WEEKLY, [(d, 0) for d in range(5)])
    ev = p("Guitar every tuesday and thursday 5pm")
    assert (ev.freq, ev.byday, ev.start) == (Freq.WEEKLY, [(1, 0), (3, 0)], datetime(2026, 9, 24, 17))
    ev = p("Rent monthly on the 1st of october")
    assert (ev.freq, ev.start.date().day) == (Freq.MONTHLY, 1)
    ev = p("Review every other week friday 3pm")
    assert (ev.freq, ev.interval) == (Freq.WEEKLY, 2)


def test_no_date_or_time_is_next_hour():
    ev = p("Call the bank")
    assert (ev.title, ev.start, ev.all_day) == ("Call the bank", datetime(2026, 9, 24, 11), False)


def test_tonight_and_in_n_days():
    assert p("Movie tonight").start == datetime(2026, 9, 24, 19)
    assert p("Follow up in 3 days 10am").start == datetime(2026, 9, 27, 10)


def test_focused_day_and_slot_are_defaults():
    from datetime import date

    ev = parse("Call the bank", NOW, default_day=date(2026, 9, 30))
    assert ev.all_day and ev.start == datetime(2026, 9, 30)
    ev = parse("Call the bank", NOW, default_day=date(2026, 9, 30), default_time=time(15))
    assert ev.start == datetime(2026, 9, 30, 15)
    ev = parse("Call the bank 4pm", NOW, default_day=date(2026, 9, 30))
    assert ev.start == datetime(2026, 9, 30, 16)


@pytest.mark.parametrize(
    ("text", "title", "parts"),
    [
        (
            "dinner with Sam around 10 p.m. tomorrow",
            "dinner with Sam",
            {"dinner with Sam": "title", "around 10 p.m.": "time", "tomorrow": "date"},
        ),
        (
            "Lunch  tomorrow, 1pm at Café Luna every week",
            "Lunch",
            {
                "Lunch": "title",
                "tomorrow": "date",
                "1pm": "time",
                "at Café Luna": "place",
                "every week": "repeat",
            },
        ),
        ("remind me to call mom on oct 3-7", "call mom", {"call mom": "title", "oct 3-7": "date"}),
        ("Party from", "Party", {"Party": "title"}),
        ("", "", {}),
    ],
)
def test_what_each_phrase_was_understood_as(text, title, parts):
    ev = p(text)
    assert ev.title == title
    assert {text[a:b]: kind for a, b, kind in ev.parts} == parts


def test_phrases_never_overlap():
    for case in PHRASES["tuning"] + PHRASES["heldout"]:
        end = 0
        for a, b, _kind in p(case[0]).parts:
            assert end <= a < b <= len(case[0]), case[0]
            end = b


@pytest.mark.parametrize(
    "text",
    [
        "Dentist friday 2 october 2026",
        "Dentist on friday, the 2nd of october",
        "Dentist Fri. Oct 2",
        "Dentist next friday october 2nd, 2026",
        "Dentist 2 october friday",
        "Dentist 2026-10-02 (friday)",
        "Dentist friday 10/2",
        "Dentist friday 10.2.2026",
        "friday 2 oct Dentist",
    ],
)
def test_a_weekday_and_its_date_are_one_day(text):
    ev = p(text)
    assert (ev.title, ev.start, ev.all_day) == ("Dentist", datetime(2026, 10, 2), True)
    assert ev.wrong_weekday is None


@pytest.mark.parametrize("text", ["Dentist friday 6 october 3pm", "Dentist oct 6, friday 3pm"])
def test_the_date_counts_when_the_weekday_is_another(text):
    ev = p(text)
    assert (ev.title, ev.start) == ("Dentist", datetime(2026, 10, 6, 15))
    assert ev.wrong_weekday == (date(2026, 10, 6), 4)


def test_a_repeat_ends_on_the_date_when_the_weekday_is_another():
    ev = p("Yoga every monday until friday 6 october")
    assert (ev.title, ev.until, ev.wrong_weekday) == ("Yoga", date(2026, 10, 6), (date(2026, 10, 6), 4))


@pytest.mark.parametrize(
    ("text", "title"),
    [
        ("Run friday 1.5 km", "Run 1.5 km"),
        ("Friday 1/2 day off", "1/2 day off"),
        ("Friday feb 30", "feb 30"),
        ("Friday", ""),
    ],
)
def test_a_weekday_alone_is_still_the_next_one(text, title):
    ev = p(text)
    assert (ev.title, ev.start, ev.wrong_weekday) == (title, datetime(2026, 9, 25), None)


# Typed in a hurry: each means the same as the text after it.
HURRIED = [
    ("Dentist wendsday 3pm", "Dentist wednesday 3pm"),
    ("Dentist thrusday 3pm", "Dentist thursday 3pm"),
    ("Dentist firday 3pm", "Dentist friday 3pm"),
    ("Dentist saterday noon", "Dentist saturday noon"),
    ("Dentist 2moro 3pm", "Dentist tomorrow 3pm"),
    ("Dentist tomoroww 3pm", "Dentist tomorrow 3pm"),
    ("Dentist tonite at 8", "Dentist tonight at 8"),
    ("Dentist nxt monday 3pm", "Dentist next monday 3pm"),
    ("Dentist 5 janurary 3pm", "Dentist 5 january 3pm"),
    ("Dentist febuary 5 3pm", "Dentist february 5 3pm"),
    ("Dentist jan5 3pm", "Dentist jan 5 3pm"),
    ("Dentist 5jan 3pm", "Dentist 5 jan 3pm"),
    ("Dentist 1-5-2027 3pm", "Dentist 2027-01-05 3pm"),
    ("Dentist 2027/1/5 3pm", "Dentist 2027-01-05 3pm"),
    ("Dentist on 5th 3pm", "Dentist on the 5th 3pm"),
    ("Dentist 5th 3pm", "Dentist the 5th 3pm"),
    ("Dentist after 2 days", "Dentist in 2 days"),
    ("Dentist in a couple of weeks", "Dentist in 2 weeks"),
    ("Dentist a week from friday", "Dentist 2 october"),
    ("Dentist end of the month", "Dentist 30 september"),
    ("Dentist tomorrow 330pm", "Dentist tomorrow 3:30pm"),
    ("Dentist tomorrow 3;30pm", "Dentist tomorrow 3:30pm"),
    ("Dentist tomorrow 15h30", "Dentist tomorrow 15:30"),
    ("Dentist december 25th at 5pm", "Dentist december 25 at 5pm"),
    ("Dentist july 4th, 9pm", "Dentist july 4 9pm"),
    ("Dentist every 1st at 9am", "Dentist monthly on the 1st at 9am"),
    ("Dentist mondays/wed 6pm", "Dentist every monday and wednesday 6pm"),
    ("Dentist mondays,wed 6pm", "Dentist every monday and wednesday 6pm"),
    ("Dentist mondays&wed 6pm", "Dentist every monday and wednesday 6pm"),
    ("Dentist every morning 7am", "Dentist every day 7am"),
    ("Dentist every evening at 8", "Dentist every day 8pm"),
    ("Dentist every night 10pm", "Dentist every day 10pm"),
    ("Dentist tomorrow 3 for 1 hour", "Dentist tomorrow 3pm for 1 hour"),
    ("Dentist at 12h", "Dentist 12:00"),
    ("Dentist at 9h", "Dentist 9am"),
    ("Dentist tomorrow 1530", "Dentist tomorrow 15:30"),
    ("Dentist 1530 tomorrow", "Dentist tomorrow 15:30"),
    ("Dentist tomorrow midday", "Dentist tomorrow noon"),
    ("Dentist tomorrow 3", "Dentist tomorrow at 3"),
    ("Dentist tomorrow 3ish", "Dentist tomorrow at 3"),
    ("Dentist tomorrow 3-4", "Dentist tomorrow 3pm-4pm"),
    ("Dentist tomorrow from 11 to 1", "Dentist tomorrow 11am-1pm"),
    ("Dentist tomorrow 9-5", "Dentist tomorrow 9am-5pm"),
    ("Dentist tomorrow 3pm til 4", "Dentist tomorrow 3pm-4pm"),
    ("Dentist tomorrow between 3 and 4pm", "Dentist tomorrow 3pm-4pm"),
    ("Dentist tomorrow 3pm 1.5h", "Dentist tomorrow 3pm for 90 minutes"),
    ("Dentist tomorrow 3pm hour and a half", "Dentist tomorrow 3pm for 90 minutes"),
    ("Dentist tomorrow 3pm half hour", "Dentist tomorrow 3pm for 30 minutes"),
    ("Dentist evry monday 7am", "Dentist every monday 7am"),
    ("Dentist each monday 7am", "Dentist every monday 7am"),
    ("Dentist everyday 7am", "Dentist every day 7am"),
    ("Dentist mon/wed/fri 7am", "Dentist every monday, wednesday and friday 7am"),
    ("Dentist mon wed fri 7am", "Dentist every monday, wednesday and friday 7am"),
    ("Dentist every month on 1st", "Dentist monthly on the 1st"),
    ("Dentist every 1st", "Dentist monthly on the 1st"),
    ("Dentist every 2 weeks on monday 7am", "Dentist every other monday 7am"),
    ("Dentist fri 2 oct to sun 4 oct", "Dentist oct 2-4"),
    ("Dentist friday the 2nd 3pm", "Dentist oct 2 3pm"),
    ("Dentist mondays and friday 7am", "Dentist every monday and friday 7am"),
    ("Dentist tuesdays starting on 6 october 7am", "Dentist every tuesday 6 october 7am"),
]
# Nearly a day or a time, but not one: the title stays as it was typed.
NOT_MISTAKES = [
    ("Lunch with Frida tomorrow 1pm", "Lunch with Frida"),
    ("Call Sundar monday 3pm", "Call Sundar"),
    ("Sturdy shoes friday", "Sturdy shoes"),
    ("Buy 3 apples tomorrow", "Buy 3 apples"),
    ("Tomorrow 3 apples", "3 apples"),
    ("Pay 1500 friday", "Pay 1500"),
    ("Pay £1200 friday", "Pay £1200"),
    ("Vision 2030 monday", "Vision 2030"),
    ("Pay invoice 1045 friday", "Pay invoice 1045"),
    ("Kickoff monday 2027", "Kickoff 2027"),
    ("Monday 1 on 1 with Sam", "1 on 1 with Sam"),
    ("Tomorrow 2 for 1 tickets", "2 for 1 tickets"),
    ("Friday 5 on 5 basketball", "5 on 5 basketball"),
    ("Lunch with Tomo friday", "Lunch with Tomo"),
    ("Lunch 12h", "Lunch 12h"),
    ("Send 1 week reminder to guests friday", "Send 1 week reminder to guests"),
    ("Room 1430 friday 3pm", "Room 1430"),
    ("Review 2027 plan friday", "Review 2027 plan"),
    ("Read pages 3 to 4 friday", "Read pages 3 to 4"),
    ("Meet 2nd floor friday 3pm", "Meet 2nd floor"),
    ("5th grade 3pm tomorrow", "5th grade"),
    ("Everyday carry talk friday 2pm", "Everyday carry talk"),
    ("Mocktober 5 friday", "Mocktober 5"),
    ("Sunday roast saturday 6pm", "Sunday roast"),
    ("Friday prayers 5 january 1pm", "Friday prayers"),
    ("Monday report on friday", "Monday report"),
    ("Read Fridays with Nan tomorrow", "Read Fridays with Nan"),
    ("Buy reminder cards friday", "Buy reminder cards"),
    ("Midday meal ideas friday 9am", "Midday meal ideas"),
]


@pytest.mark.parametrize(("text", "meant"), HURRIED, ids=[text for text, _meant in HURRIED])
def test_small_mistakes_are_forgiven(text, meant):
    assert answer(text) == answer(meant)
    assert answer(text)[0] == "Dentist"


@pytest.mark.parametrize(("text", "title"), NOT_MISTAKES, ids=[text for text, _title in NOT_MISTAKES])
def test_what_is_no_mistake_stays(text, title):
    ev = p(text)
    assert (ev.title, ev.freq) == (title, "none")


@pytest.mark.parametrize(
    ("text", "minutes"),
    [
        ("Dentist tomorrow 5pm remind 10 min before", 10),
        ("Dentist tomorrow 5pm for 1 hour, remind me half an hour before", 30),
        ("Dentist tomorrow 5pm with a 2 hour reminder", 120),
        ("Dentist tomorrow 5pm reminder 1.5 hours", 90),
        ("Remind me 1 day before Dentist tomorrow 5pm", 1440),
        ("Dentist tomorrow all day remind me the day before", 900),  # at 9:00 that day
        ("Dentist tomorrow 5pm", None),
        ("Remind me to Dentist tomorrow 5pm", None),
    ],
)
def test_a_reminder_can_be_said(text, minutes):
    ev = p(text)
    assert (ev.title, ev.reminder) == ("Dentist", minutes)
    assert ev.end - ev.start == timedelta(days=1 if ev.all_day else 0, hours=0 if ev.all_day else 1)


def test_the_m_of_am_is_no_minute():
    ev = p("Send 9 am reminder email friday")
    assert (ev.title, ev.start, ev.reminder) == ("Send reminder email", datetime(2026, 9, 25, 9), None)


def test_which_day_it_is_when_there_are_two():
    assert p("Sunday roast saturday 6pm").start == datetime(2026, 9, 26, 18)
    assert p("Friday prayers 5 january 1pm").start == datetime(2027, 1, 5, 13)
    assert p("Read Fridays with Nan tomorrow").start == datetime(2026, 9, 25)
    assert p("Dentist friday the 6th").wrong_weekday == (date(2026, 10, 6), 4)
    assert p("Swim tuesdays from tomorrow").freq == "weekly"


def test_what_was_understood_is_shown_where_it_was_typed():
    text = "Dentist wendsday 330pm hour and a half"
    shown = [(text[start:end], kind) for start, end, kind in p(text).parts]
    assert shown == [
        ("Dentist", "title"),
        ("wendsday", "date"),
        ("330pm", "time"),
        ("hour and a half", "time"),
    ]


def test_a_range_says_which_weekday_is_wrong():
    ev = p("Trip fri 2 oct to mon 4 oct")
    assert (ev.start, ev.end) == (datetime(2026, 10, 2), datetime(2026, 10, 5))
    assert ev.wrong_weekday == (date(2026, 10, 4), 0)
    assert p("Lunch friday oct 5-7").wrong_weekday == (date(2026, 10, 5), 4)


# The website's demo (docs/quickadd.js) has the same rules in JavaScript: both must agree.
WEBSITE_PHRASES = [
    "Lunch with Sam tomorrow 1pm at Café Luna",
    "Dentist friday 9am",
    "dinner with Sam around 10 p.m. tomorrow",
    "Workshop 9 a.m.-1 p.m. friday, with Bo",
    "Team meeting next monday 10:30-11:45",
    "Call mom at 3",
    "Yoga every monday and thursday 6pm",
    "Standup every weekday 9:15",
    "Standup every weekday 9am for 15 min",
    "Conference sep 30 all day",
    "Flight to Lisbon 17 october 7:40am @ Pearson Terminal 1",
    "Dinner tonight at Pizzeria Libretto",
    "Review the budget in 3 days afternoon",
    "Coffee with Alex 9-10am",
    "Night shift 10pm-6am",
    "Night shift friday 10pm-6am",
    "Book club every other week thursday 7:30pm",
    "Book club next friday 7:30pm",
    "Gym for 90 minutes tomorrow morning",
    "Pay rent monthly",
    "Party saturday from 8 to 11pm at Mia's place",
    "Doctor 12/10 at 2:30pm",
    "Dentist sep 30 8:30am for 45 min",
    "Birthday dinner 3 days from now",
    "Presentation the day after tomorrow at noon",
    "Plan the week",
    "Standup 9-5pm",
    "Meeting at 10 on 3/4",
    "Lunch @ The Keg, downtown tomorrow",
    "Retro every friday 4pm for 45 min",
    "Workshop 14:00-16:30 tomorrow at Main Office",
    "Conference oct 12 all day",
    "Call Mom in 3 days evening",
    "Mia’s birthday dec 3 every year",
    "Sam's birthday dec 3 yearly",
    "Team retro every other week friday 3pm",
    "Dentist friday 2 october 2026",
    "Dentist fri, oct 6 at 3pm",
    "Dentist 6 october, friday",
    "Dentist next friday 10/2",
    "Friday 1/2 day off",
    "Yoga every monday until friday 6 october",
]
SCRIPT = """
const now = new Date(2026, 8, 24, 10, 17);
const pad = n => String(n).padStart(2, "0");
const day = d => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
const iso = d => `${day(d)}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
const answer = phrases => JSON.stringify(phrases.map(text => {
  const e = DinQuickAdd.parse(text, now);
  return [e.title, iso(e.start), iso(e.end), e.allDay, e.location, e.freq, e.interval, e.byday,
    e.until && day(e.until), e.count, e.reminder];
}));
"""
ROOT = Path(__file__).parent.parent
PHRASES = json.loads((ROOT / "tests" / "data" / "quickadd.json").read_text())


def website_answers(phrases: list[str], tmp_path: Path) -> list:
    """What docs/quickadd.js makes of the phrases, run with Node.js or GNOME's gjs."""
    js = (ROOT / "docs" / "quickadd.js").read_text() + SCRIPT + f"const phrases = {json.dumps(phrases)};\n"
    program = next((name for name in ("node", "gjs") if shutil.which(name)), None)
    if program is None:
        pytest.skip("needs Node.js or gjs")
    script = tmp_path / "phrases.js"
    script.write_text(js + ("console.log" if program == "node" else "print") + "(answer(phrases));\n")
    env = dict(os.environ, LC_ALL="en_US.UTF-8")  # month before day, as below
    out = subprocess.run([program, str(script)], capture_output=True, text=True, check=True, env=env).stdout
    return json.loads(out)


def answer(text: str) -> list:
    ev = parse(text, NOW, month_first=True)
    return [
        ev.title,
        ev.start.strftime("%Y-%m-%dT%H:%M"),
        ev.end.strftime("%Y-%m-%dT%H:%M"),
        ev.all_day,
        ev.location,
        ev.freq,
        ev.interval,
        [d for d, _n in ev.byday],
        ev.until.isoformat() if ev.until else None,
        ev.count,
        ev.reminder,
    ]


def test_website_demo_agrees(tmp_path):
    phrases = (
        WEBSITE_PHRASES
        + ["Call remind me the day before friday", "Café £5 jan5", "½for"]
        + [text for text, _ in HURRIED + NOT_MISTAKES]
        + [case[0] for case in PHRASES["tuning"] + PHRASES["heldout"]]
    )
    for text, got in zip(phrases, website_answers(phrases, tmp_path), strict=True):
        assert got == answer(text), text


def test_website_demo_agrees_on_scrambled_phrases(tmp_path):
    """Pieces of phrases in any order: nothing crashes, and both still agree."""
    words = sorted({w for case in PHRASES["tuning"] for w in case[0].split()})
    words += [
        "feb 29",
        "31/2",
        "fri",
        "sat,",
        "wendsday",
        "fridays",
        "remind",
        "before",
        "10 min",
        "reminder",
        "starting",
        "é",
        "330pm",
        "15h30",
        "1.5h",
        "3-4",
        "5th",
        "each",
        "mon/wed/fri",
        "jan5",
        "2 oct",
        "10/2/2026",
        "until",
        "every",
        "99",
        "999 years",
        "0",
        "in",
        "for",
        "at",
        "12am",
        "25:61",
        "-",
    ]
    pick = random.Random(7)
    phrases = [" ".join(pick.choices(words, k=pick.randint(1, 7))) for _ in range(3000)]
    for text, got in zip(phrases, website_answers(phrases, tmp_path), strict=True):
        assert got == answer(text), text


@pytest.mark.parametrize("case", PHRASES["tuning"], ids=lambda c: c[0])
def test_phrases(case):
    text, title, start, end, other = case
    want = {"all_day": False, "location": "", "freq": "none", "interval": 1, "byday": []}
    want |= {"until": None, "count": None, "reminder": None} | other
    assert answer(text) == [title, start, end, *want.values()]


def test_heldout_phrases():
    """How well the rules do on phrases they weren't written for."""
    right = 0
    for text, title, start, end, other in PHRASES["heldout"]:
        got = answer(text)
        right += got[:3] == [title, start, end] and all(
            got[i] == other[key] for key, i in (("freq", 5), ("until", 8), ("location", 4)) if key in other
        )
    assert right >= 23


@pytest.mark.parametrize(
    "text",
    [
        "",
        " ",
        "party feb 29",
        "x in 9999999999 days",
        "x in 999 years",
        "x at 3pm for 99999999999 hours",
        "every monday at 3 " * 3000,
        "every mon" + " " * 50000 + "x",
        "x jan 5 0000",
        "x 0000-01-01",
        "x 9999-12-31 11pm for 9 days",
        "at ３ in ² days ٣/٤ İİİ",
    ],
)
def test_odd_input_never_fails(text):
    ev = parse(text, datetime(2028, 3, 1, 9))
    assert ev.end > ev.start and len(ev.title) <= 500


@pytest.mark.parametrize("text", ["Lunch @", "Lunch @ ", "Lunch at", "Lunch tomorrow @"])
def test_a_place_not_typed_yet(text):
    """While typing: nothing is after the @ yet."""
    result = parse(text, datetime(2026, 11, 25, 9))
    assert result.title.startswith("Lunch")
