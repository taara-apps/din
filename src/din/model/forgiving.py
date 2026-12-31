# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""What people type in quick add, almost as quickadd.py reads it: "dentist wendsday 330pm"
becomes "dentist wednesday 3:30pm". Only what's surely about time is changed, and what isn't
used as a time after all stays in the title as it was typed.

docs/quickadd.js has the same rules for the website.
"""

from __future__ import annotations

import re
from functools import cache

DAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
MONTHS = ("january", "february", "september", "october", "november", "december", "august")
LIKELY = (*DAYS, *(f"{day}s" for day in DAYS), "tomorrow", "tonight")
# Words of their own, however close they are to one of those.
WORDS = {
    *("sundae", "sundaes", "sundry", "sundries", "sunray", "sunrays", "sundial", "sturdy", "saturnal"),
    *("augusts", "decenter", "deceiver", "nonmember", "novembers", "octobers", "septembers", "decembers"),
    # And names.
    *("frida", "fridah", "freda", "mondal", "mondale", "monda", "monay", "sundar", "sunda"),
    *("sundara", "sundas", "augusta", "auguste", "augusto", "augustin"),
}
# Too short, or too different, to be known by their letters.
SHORT = {
    **dict.fromkeys(("2day", "2dy", "tdy"), "today"),
    **dict.fromkeys(("2moro", "2morrow", "2mrw", "tmrrw", "tmrow", "tmoro", "tmw"), "tomorrow"),
    **dict.fromkeys(("tomoro", "tomorro", "tomoz"), "tomorrow"),
    **dict.fromkeys(("2nite", "2night", "tonite", "tnite"), "tonight"),
    **dict.fromkeys(("weds", "wednes"), "wednesday"),
    **dict.fromkeys(("evry", "evrey", "eveyr", "evrry"), "every"),
    **dict.fromkeys(("til", "untill", "untl"), "until"),
    "nxt": "next",
}
SHORT_MONTHS = {
    **dict.fromkeys(("aprl", "apirl", "arpil", "aprli", "appril", "aprill"), "april"),
    **dict.fromkeys(("marhc", "mrach", "macrh"), "march"),
    **dict.fromkeys(("juen", "jnue"), "june"),
    **dict.fromkeys(("jully", "juyl", "jluy"), "july"),
}

WD = "|".join((*DAYS, "tues", "thurs", "thur", "mon", "tue", "wed", "thu", "fri", "sat", "sun"))
MO = (
    "september|february|november|december|january|october|august|march|april|"
    "june|july|sept|jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec"
)
TODAY = rf"(?:today|tomorrow|tomorow|tommorow|tommorrow|tmrw|tmr|tonight|{WD})"
ORD = "(?:st|nd|rd|th)"
CLOCK = r"(\d{1,2})(?:[:.]([0-5]\d))?(?:\s*(am|pm)\b)?"
# Where a time may end: "tomorrow 3 with Sam", but not "tomorrow 3 apples".
END = rf"(?=\s*(?:$|[,@]|(?:at|on|with|in|for|from|until|every|{TODAY})\b))"
# "monday 1 on 1", "tomorrow 2 for 1 tickets", but not "tomorrow 3 for 1 hour".
NOT_A_PAIR = (
    r"(?!\s+(?:on\s+\d{1,2}|(?:for|in)\s+(?:1|\3))\b"
    rf"(?![.:/]\d|\s*-?(?:m|mins?|minutes?|h|hrs?|hours?|days?|weeks?|months?|people|guests|{MO})\b))"
)
NOT_BESIDE = r"(?!\s*(?:before|early|earlier|late|later|after|ahead|past)\b)"
MORNING = r"\b(?:morning|breakfast)\b"
BEFORE_THE = re.compile(rf"\b(?:the|every|{MO})\b[.,]?\s*$")
IN_A_LIST = re.compile(rf"\b(?:every|other|second|to|(?:{WD})s?)[\s,&/–-]*(?:and\s+)?$")
EVENING = r"\b(?:evening|night|tonight|dinner|supper|drinks|party|movie|concert)\b"


@cache
def _steps(typed: str, meant: str) -> int:
    """How many letters are missing, wrong, too many or swapped with the next."""
    before, row = [], list(range(len(meant) + 1))
    for i, a in enumerate(typed, 1):
        older, before, row = before, row, [i]
        for j, b in enumerate(meant, 1):
            steps = min(before[j] + 1, row[j - 1] + 1, before[j - 1] + (a != b))
            if i > 1 and j > 1 and a == meant[j - 2] and typed[i - 2] == b:
                steps = min(steps, older[j - 2] + 1)
            row.append(steps)
    return row[-1]


def _meant(word: str, likely: tuple[str, ...]) -> str:
    """The word that was probably meant, or "" if it's fine, or none is near."""
    if len(word) < 5 or word in WORDS or word in likely:
        return ""
    best, fewest = "", 3
    for other in likely:
        # Two mistakes only in a long word, and the first letter is nearly always right.
        most = 2 if len(other) >= 8 else 1
        if other[0] != word[0] or abs(len(other) - len(word)) > most:
            continue
        steps = _steps(word, other)
        if steps <= most and steps < fewest:
            best, fewest = other, steps
    return best


def _word(m, _text: str) -> str | None:
    return SHORT.get(m.group(2)) or _meant(m.group(2), LIKELY) or None


def _month(m, _text: str) -> str | None:
    return SHORT_MONTHS.get(m.group(2)) or _meant(m.group(2), MONTHS) or None


def _24(hour: int, half: str | None) -> int:
    return hour % 12 + (12 if half == "pm" else 0) if half else hour


def _hours(m, text: str) -> str | None:
    """ "3-4", "3pm to 4": both said in full. What isn't said is guessed as for "at 3"."""
    first, minute, half, last, last_minute, last_half = m.group(3, 4, 5, 6, 7, 8)
    a, b = int(first), int(last)
    if a > 23 or b > 23 or (half and not 1 <= a <= 12) or (last_half and not 1 <= b <= 12):
        return None
    if half:
        a = _24(a, half)
    elif last_half:  # "1-2pm" is 1 PM, but "9-5pm" is 9 AM
        later = _24(a, last_half) if 1 <= a <= 12 else a
        a = later if (later, int(minute or 0)) <= (_24(b, last_half), int(last_minute or 0)) else a
    elif 1 <= a <= 12 and len(first) < 3 and not first.startswith("0"):
        pm = a < 8 or a == 12
        if re.search(MORNING, text):
            pm = a == 12
        elif re.search(EVENING, text):
            pm = a != 12
        a = a % 12 + (12 if pm else 0)
    start = a * 60 + int(minute or 0)
    end = _24(b, last_half) * 60 + int(last_minute or 0)
    if not last_half and b <= 12 and end <= start < end + 720:
        end += 720
    return f"{start // 60:02}:{start % 60:02}-{end // 60:02}:{end % 60:02}" if end < 1440 else None


def _the(m, text: str) -> str | None:
    """Before "5th 3pm", but not "july 5th 3pm" or "every 5th"."""
    return None if BEFORE_THE.search(text[: m.start(2)]) else f"the {m.group(3)}"


def _every(m, text: str) -> str | None:
    """Before "mon/wed/fri", unless it's the rest of a list, or "every" is there."""
    return None if IN_A_LIST.search(text[: m.start(2)]) else "every "


def _date(m, _text: str) -> str:
    return f"{m.group(3)}/{m.group(4)}/{m.group(5)}"


# In order: a pattern, and what its group 2 becomes: a text, where {3} is group 3, or a function
# (match, whole text) that may say None. Group 1 is only what has to stand before.
RULES = [
    (r"(^|[^\w'’-])(\d?[a-z]+(?:-day)?)(?![\w'’])", _word),
    (rf"(\b\d{{1,2}}{ORD}?\s*(?:of\s+)?)([a-z]{{4,}})\b", _month),
    (r"(\b)([a-z]{4,})(?=\.?\s*\d{1,2}(?:st|nd|rd|th)?\b)", _month),
    # Dates.
    (rf"(\b)(({MO})(\d{{1,2}}{ORD}?))\b(?![:.]\d)", "{3} {4}"),
    (rf"(\b)((\d{{1,2}}{ORD}?)({MO}))\b", "{3} {4}"),
    (r"(^|[^\d/-])((\d{1,2})-(\d{1,2})-(\d{4}))(?![\d-])", _date),
    (r"(^|[^\d/.-])((\d{4})[/.](\d{1,2})[/.](\d{1,2}))(?![\d/-])", "{3}-{4}-{5}"),
    (rf"(\b(?:on|by)\s+)((\d{{1,2}}{ORD}))\b(?!\s+(?:of\s+)?(?:{MO})\b){END}", "the {3}"),
    (rf"(^|\s)((\d{{1,2}}{ORD}))(?=,?\s+(?:at\s+)?\d{{1,2}}(?:[:.]\d\d)?\s*[ap]m\b)", _the),
    (r"(\b)((?:this\s+|the\s+)?coming)(?=\s+(?:" + WD + r")\b)", "this"),
    (rf"(\b)(after\s+(\d{{1,2}}|two|three|four|five|six)\s+(days|weeks|months)){END}", "in {3} {4}"),
    (r"(\b)((\d{1,2}|two|three|four|five|six)\s+(days|weeks|months)\s+later)\b", "in {3} {4}"),
    (r"(\bin\s+)(a\s+couple\s+(?:of\s+)?)(?=(?:days|weeks|months|hours)\b)", "2 "),
    # Repeats.
    (rf"(\b)(each)(?=\s+(?:other\s+)?(?:day|week|month|year|weekday|weekend|{WD})\b)", "every"),
    (r"(\b)(every\s+single)(?=\s+(?:day|week|month|year|" + WD + r")\b)", "every"),
    (r"(\b)(every\s*day)(?=\s*(?:$|[,@\d]|(?:at|from|until|in|for|starting)\b))", "every day"),
    (r"(\b)(every\s+(morning|afternoon|evening))\b", "every day in the {3}"),
    (r"(\b)(every\s+night)\b", "every day at night"),
    (r"(\b)(once\s+(?:a|every|per)\s+(day|week|month|year))\b", "every {3}"),
    (rf"(\b)(every\s+(\d{{1,2}}{ORD})(?:\s+of\s+(?:the|each|every)\s+month)?){END}", "monthly on the {3}"),
    (rf"(\b)((?:on\s+)?(?:the\s+)?(\d{{1,2}}{ORD})\s+of\s+(?:each|every)\s+month)\b", "monthly on the {3}"),
    (rf"(^|\s)()(?=(?:{WD})(?:\s*/\s*(?:{WD}))+\b)", _every),
    (rf"(^|\s)()(?=(?:{WD})(?:(?:\s*[,&]\s*|\s+)(?:and\s+)?(?:{WD})){{2,}}\b)", _every),
    # Lengths.
    (
        r"(\b)(?<!in )(?<!an )(?<!1 )(?<!one )"
        r"((?:for\s+)?(?:(?:an?|1|one)\s+)?hour\s+and\s+a\s+half)\b" + NOT_BESIDE,
        "for an hour and a half",
    ),
    (
        r"(\b)(?<!in )(?<!for )(?<!every )(?<!an )(half\s+(?:an\s+)?hour)\b" + NOT_BESIDE,
        "for half an hour",
    ),
    (r"(\b)(?<!in )(for\s+half\s+hour)\b", "for half an hour"),
    (r"(\b)(?<!in )((?:for\s+)?([1-9])\s+and\s+a\s+half\s+hours)\b" + NOT_BESIDE, "for {3}.5 hours"),
    (r"(\bat\s+)((\d|1\d|2[0-3])h)\b(?!\s?\d)", "{3}:00"),
    # Up to 8: "lunch 12h" is no length.
    (
        r"(\b)(?<!in )(?<!for )(?<!at )(?<![.:\d])(([0-8](?:\.\d+)?)\s?h)\b(?!\s?\d)" + NOT_BESIDE,
        "for {3} hours",
    ),
    # Times.
    (rf"(\b)(mid-?day){END}", "noon"),
    (r"(\b)((\d{1,2});([0-5]\d))(?!\d)", "{3}:{4}"),
    (r"(\b)((1[0-2]|0?[1-9])([0-5]\d)\s?([ap]m))\b", "{3}:{4}{5}"),
    (r"(\bat\s+)((\d{1,2})[ ,]([0-5]\d)\s?([ap]m))\b", "{3}:{4}{5}"),
    (r"(\b)(?<!for )(?<!in )(?<![.:\d])((1[3-9]|2[0-3])\s?h\s?([0-5]\d))\b", "{3}:{4}"),
    (r"(\b)(?<!for )(?<!in )(?<![.:\d])((1[3-9]|2[0-3])\s?h)\b(?!\s?\d)", "{3}:00"),
    (r"(\b)(([01]\d|2[0-3])([0-5]\d)\s?(?:hrs|hours|h))\b", "{3}:{4}"),
    # (2000 to 2099 are years.)
    (rf"(\b{TODAY}\s+)(([01]\d|2[1-3])([0-5]\d)){END}", "{3}:{4}"),
    (
        r"(^|(?<!\broom)(?<!\bflight)(?<!\bbus)(?<!\btrain)(?<!\binvoice)(?<!\border)(?<!\bbill)(?<!\bticket)"
        rf"(?<!\bapartment)(?<!\brent)\s)((0[6-9]|1\d|2[1-3])(15|30|45))(?=\s+{TODAY}\b)",
        "{3}:{4}",
    ),
    (rf"(\b{TODAY}\s+)((\d{{1,2}})\s?-?ish)\b", "at {3}"),
    (rf"(\b)(?<!at )((\d{{1,2}}(?::[0-5]\d)?\s?(?:[ap]m)?)\s?-?ish)\b{END}", "at {3}"),
    (r"(\bat\s+)((\d{1,2}(?::[0-5]\d)?\s?(?:[ap]m)?)\s?-?ish)\b", "{3}"),
    (rf"(\b)((?:between|btwn|btw|b/w)\s+{CLOCK}\s*(?:and|&|to|-|–)\s*{CLOCK}){END}", _hours),
    (rf"(\b(?:{TODAY}|from|at)\s+)({CLOCK}\s*(?:-|–|to\b|until\b|till\b)\s*{CLOCK}){END}", _hours),
    (rf"(\b)((\d{{1,2}})(?:[:.]([0-5]\d))?\s*([ap]m)\s*(?:-|–|to\b|until\b|till\b)\s*{CLOCK}){END}", _hours),
    (rf"(\b{TODAY},?\s+)((1[0-2]|[1-9])){END}{NOT_A_PAIR}", "at {3}"),
    (rf"(^|\s)(@\s*(1[0-2]|[1-9])){END}", "at {3}"),
]


@cache
def _rules() -> list:
    """Ready to use: when something is typed first, not at every start."""
    return [(re.compile(pattern), becomes) for pattern, becomes in RULES]


def forgive(text: str, lower: str) -> tuple[str, str, list[tuple[int, int]]]:
    """The text as it was probably meant, the same in small letters, and for each character
    which ones of the typed text it stands for. lower: text in small letters, as long as text."""
    spans = [(i, i + 1) for i in range(len(text))]
    for pattern, becomes in _rules():
        at = 0
        while m := pattern.search(lower, at):
            start, end = m.span(2)
            new = becomes(m, lower) if callable(becomes) else becomes.format(m[0], *m.groups())
            at = max(m.end(), at + 1)
            if new is None or new == lower[start:end]:
                continue
            here = (spans[start][0],) * 2  # something added stands for nothing
            if end > start:
                here = (spans[start][0], spans[end - 1][1])
                # Where an earlier change is changed again, they are one.
                while start > 0 and spans[start - 1][1] > here[0]:
                    start -= 1
                    new, here = lower[start] + new, (min(here[0], spans[start][0]), here[1])
                while end < len(spans) and spans[end][0] < here[1]:
                    new, here = new + lower[end], (here[0], max(here[1], spans[end][1]))
                    end += 1
            text = text[:start] + new + text[end:]
            lower = lower[:start] + new + lower[end:]
            spans[start:end] = [here] * len(new)
            at = max(at + len(new) - (end - start), start + len(new))
    return text, lower, spans
