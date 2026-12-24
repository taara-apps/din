# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Public holidays, worked out on this computer by the holidays package: no account, and
nothing is downloaded. They're an ordinary calendar file that can't be edited, made again
each year (and when the package knows better). Religious holidays that belong to no country
still come from Google's public feeds, as subscriptions."""

from __future__ import annotations

import gettext
import json
import locale
import os
import re
from datetime import date, timedelta
from functools import lru_cache
from importlib.util import find_spec
from pathlib import Path

from gi.repository import GLib

from ..i18n import N_, _

YEARS_BEFORE, YEARS_AFTER = 1, 5
FEEDS = [
    (N_("Christian holidays"), "christian"),
    (N_("Islamic holidays"), "islamic"),
    (N_("Jewish holidays"), "jewish"),
]


def feed_url(calendar_id: str) -> str:
    return (
        "https://calendar.google.com/calendar/ical/"
        f"en.{calendar_id}%23holiday%40group.v.calendar.google.com/public/basic.ics"
    )


def available() -> bool:
    return find_spec("holidays") is not None


@lru_cache
def _iso_names(standard: str) -> dict[str, str]:
    """Names of countries ("3166-1") or their regions ("3166-2") by code, from the
    iso-codes package that most systems have."""
    for folder in GLib.get_system_data_dirs():
        try:
            data = json.loads((Path(folder) / f"iso-codes/json/iso_{standard}.json").read_text("utf-8"))
            return {
                entry.get("alpha_2") or entry["code"]: entry.get("common_name") or entry["name"]
                for entry in data[standard]
            }
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return {}


def country_name(code: str) -> str:
    name = _iso_names("3166-1").get(code)
    if name:
        return gettext.dgettext("iso_3166-1", name)
    import holidays

    names = (entry[0] for entry in holidays.registry.COUNTRIES.values() if code in entry[1:])
    return re.sub(r"(?<=[a-z])(?=[A-Z])", " ", next(names, code))


@lru_cache
def countries() -> list[tuple[str, str]]:
    """(code, name) of every country the package knows, by name."""
    import holidays

    codes = {code for entry in holidays.registry.COUNTRIES.values() for code in entry[1:] if len(code) == 2}
    return sorted(((code, country_name(code)) for code in codes), key=lambda c: locale.strxfrm(c[1]))


def regions(country: str) -> list[tuple[str, str]]:
    """(code, name) of the regions of a country that have holidays of their own."""
    import holidays

    kind = getattr(holidays, country)
    names = {code: name for name, code in reversed(getattr(kind, "subdivisions_aliases", {}).items())}
    iso = _iso_names("3166-2")

    def name(code: str) -> str:
        if full := iso.get(f"{country}-{code}"):
            return gettext.dgettext("iso_3166-2", full)
        return names.get(code, code)

    return sorted(((c, name(c)) for c in kind.subdivisions), key=lambda r: locale.strxfrm(r[1]))


def _locale() -> str:
    """Such as fr_CA."""
    for name in ("LC_ALL", "LC_TIME", "LANG"):
        if value := os.environ.get(name):
            return value.split(".")[0]
    return locale.getlocale()[0] or ""


def default_country() -> str:
    """Guessed from the locale (en_CA.UTF-8 → Canada)."""
    code = _locale().partition("_")[2][:2].upper()
    return code if code in dict(countries()) else "US"


def _language(kind) -> str | None:
    """The one of a country's languages to name its holidays in: yours if it's there."""
    wanted = GLib.get_language_names()  # fr_CA.UTF-8, fr_CA, fr.UTF-8, fr, C
    known = kind.supported_languages or ()
    for want in [*wanted, "en"]:
        for language in known:
            if language == want or language.split("_")[0] == want:
                return language
    return None


def place_name(place: str) -> str:
    country, _dash, region = place.partition("-")
    name = country_name(country)
    if region:
        name = f"{dict(regions(country)).get(region, region)}, {name}"
    return name


def calendar_name(place: str) -> str:
    """The calendar's name, e.g. "Holidays in Canada"."""
    return _("Holidays in {country}").format(country=place_name(place))


def edition(today: date) -> str:
    """Changes when the calendar should be made again."""
    import holidays

    return f"{today.year}/{holidays.__version__}"


def _escape(text: str) -> str:
    return re.sub(r"([\\\\;,])", r"\\\1", text).replace("\n", "\\n")


def calendar_text(place: str, today: date) -> str:
    """The holidays of a place ("CA" or "CA-QC") around today, as a VCALENDAR. Raises
    ValueError if the package doesn't know the place."""
    import holidays

    country, _dash, region = place.partition("-")
    kind = getattr(holidays, country, None) if re.fullmatch(r"[A-Z]{2}", country) else None
    if kind is None or (region and region not in kind.subdivisions):
        raise ValueError(f"No holidays known for {place}")
    days = kind(
        subdiv=region or None,
        years=range(today.year - YEARS_BEFORE, today.year + YEARS_AFTER + 1),
        language=_language(kind),
    )
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Taara//Din//EN"]
    for day, name in sorted(days.items()):
        lines += [
            "BEGIN:VEVENT",
            f"UID:holidays-{place}-{day:%Y%m%d}@din",
            "DTSTAMP:20260101T000000Z",
            f"DTSTART;VALUE=DATE:{day:%Y%m%d}",
            f"DTEND;VALUE=DATE:{day + timedelta(days=1):%Y%m%d}",
            f"SUMMARY:{_escape(name)}",
            "TRANSP:TRANSPARENT",
            "END:VEVENT",
        ]
    return "\r\n".join([*lines, "END:VCALENDAR", ""])
