# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Reading GitHub's answer about the newest Din: whether it's newer than this one, what's
new in it and which file to download. Nothing here connects, downloads or installs: the
answer comes from outside, so only what looks right is used."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date

REPO = "https://github.com/taara-apps/din/"
RELEASES_PAGE = REPO + "releases"
LATEST = "https://api.github.com/repos/taara-apps/din/releases/latest"
DAY = 24 * 60 * 60
FEW = 5  # new things shown before "Full Release Notes"
MAX_NOTES = 20_000  # characters looked at
MAX_LINE = 300


@dataclass
class Update:
    version: str
    newer: bool  # than the one running
    page: str = RELEASES_PAGE
    released: date | None = None
    new: list[str] = field(default_factory=list)  # the first few new things
    file: str | None = None  # the Flatpak to download, if the release has it
    size: int | None = None  # of file, in bytes


def parse_version(text: object) -> tuple[int, ...] | None:
    """ "1.2.0" or "v1.2.0" as numbers; None if it isn't a plain version."""
    if not isinstance(text, str) or not re.fullmatch(r"v?[0-9]{1,6}(\.[0-9]{1,6}){0,3}", text):
        return None
    parts = [int(p) for p in text.removeprefix("v").split(".")]
    return tuple(parts + [0] * (4 - len(parts)))


def highlights(notes: object) -> list[str]:
    """The first few new things in a release's notes, without the Markdown marks: its
    list items, or its first two lines if it has none."""
    if not isinstance(notes, str):
        return []
    items, lines = [], []
    for raw in notes[:MAX_NOTES].splitlines():
        line = "".join(c for c in raw if c.isprintable()).strip()
        if not line or line.startswith("#"):
            continue
        item = re.match(r"[-*•] +(.+)", line)
        text = (item[1] if item else line).replace("**", "").replace("`", "")[:MAX_LINE]
        (items if item else lines).append(text)
    return items[:FEW] or lines[:2]


def read_release(answer: object, current: str) -> Update | None:
    """The latest release, as GitHub describes it; None if that can't be understood."""
    if not isinstance(answer, dict):
        return None
    latest, now = parse_version(answer.get("tag_name")), parse_version(current)
    if latest is None or now is None:
        return None
    version = answer["tag_name"].removeprefix("v")
    update = Update(version, latest > now, new=highlights(answer.get("body")))
    page = answer.get("html_url")
    if isinstance(page, str) and re.fullmatch(re.escape(REPO) + r"[\w./-]+", page) and ".." not in page:
        update.page = page
    published = answer.get("published_at")
    if isinstance(published, str):
        try:
            update.released = date.fromisoformat(published[:10])
        except ValueError:
            pass
    wanted = f"din-{version}.flatpak"
    assets = answer.get("assets")
    for asset in assets if isinstance(assets, list) else []:
        if isinstance(asset, dict) and asset.get("name") == wanted:
            update.file = wanted
            size = asset.get("size")
            if type(size) is int and 0 < size < 1 << 40:
                update.size = size
    return update


def due(now: float, last: float) -> bool:
    """Is it time for the daily check? (A clock set back doesn't put it off forever.)"""
    return last > now or now - last >= DAY
