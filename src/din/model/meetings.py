# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Video meetings: finding an event's join link (Google Meet, Zoom, Teams…)."""

from __future__ import annotations

import re
from dataclasses import dataclass

from .models import Event

# Service name, and a pattern for its meeting links (not its home pages).
SERVICES = [
    ("Google Meet", r"meet\.google\.com/[a-z]{3,}-[a-z]{3,}-[a-z]{3,}"),
    ("Zoom", r"(?:[\w-]+\.)?zoom\.us/(?:j|my|w)/[\w.?=&%-]+"),
    ("Microsoft Teams", r"teams\.(?:microsoft|live)\.com/(?:l/meetup-join|meet)/[^\s<>\"')]+"),
    ("Jitsi Meet", r"meet\.jit\.si/[\w-]+"),
    ("Webex", r"[\w-]+\.webex\.com/(?:meet|join|[\w-]+/j\.php)[^\s<>\"')]*"),
    ("Whereby", r"whereby\.com/[\w-]+"),
    ("GoTo Meeting", r"(?:global\.gotomeeting\.com/join|meet\.goto\.com)/[\w-]+"),
]
_PATTERNS = [(name, re.compile(r"https?://" + pattern, re.IGNORECASE)) for name, pattern in SERVICES]


@dataclass
class Meeting:
    service: str  # "Google Meet"
    url: str


def find_meeting(ev: Event) -> Meeting | None:
    """The first video meeting link in the event's link, location or notes."""
    for text in (ev.url, ev.location, ev.notes, *ev.attachments):
        for service, pattern in _PATTERNS:
            if text and (match := pattern.search(text)):
                return Meeting(service, match.group(0).rstrip(".,;"))
    return None
