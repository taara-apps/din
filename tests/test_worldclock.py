# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

from datetime import datetime

from din import worldclock
from din.model import ical


def test_city_name():
    assert worldclock.city_name("America/New_York") == "New York"


def test_describe_same_zone():
    local = ical.local_tzid()
    now = datetime(2026, 9, 24, 12, 0)
    time_text, detail = worldclock.describe(local, now)
    assert detail == "Today · Same time"


def test_offset_from_known_pair():
    # Tokyo is 13 hours ahead of Toronto in late September (EDT, no DST in Japan).
    now = datetime(2026, 9, 24, 12, 0)
    expected = (ical.to_zone(now, "Asia/Tokyo") - now).total_seconds() / 3600
    assert worldclock.offset_hours("Asia/Tokyo", now) == round(expected * 4) / 4
    assert worldclock.abbreviation("Asia/Tokyo", now) == "JST"


def test_ahead(monkeypatch):
    for hours, text in (
        (0, "Same time"),
        (5, "5 h ahead"),
        (-3, "3 h behind"),
        (10.5, "10½ h ahead"),
        (-0.5, "½ h behind"),
        (5.75, "5¾ h ahead"),
    ):
        monkeypatch.setattr(worldclock, "offset_hours", lambda _tz, h=hours: h)
        assert worldclock.ahead("Asia/Tokyo") == text
