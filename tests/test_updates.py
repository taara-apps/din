# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Check for Updates: reading GitHub's answer, which is never trusted."""

from datetime import date

import pytest

from din.model.updates import RELEASES_PAGE, due, highlights, parse_version, read_release


def release(**changes):
    page = "https://github.com/taara-apps/din/releases/tag/v1.10.0"
    file = {"name": "din-1.10.0.flatpak", "size": 9_000_000}
    return {
        "tag_name": "v1.10.0",
        "published_at": "2026-12-20T10:00:00Z",
        "html_url": page,
        "body": "## What's new\n\n- **Faster** search\n- A `new` thing\n",
        "assets": [file],
    } | changes


def test_a_newer_release():
    u = read_release(release(), "1.9.2")
    assert u.newer and u.version == "1.10.0" and u.released == date(2026, 12, 20)
    assert u.new == ["Faster search", "A new thing"]
    assert (u.file, u.size) == ("din-1.10.0.flatpak", 9_000_000)
    assert u.page.endswith("/tag/v1.10.0")


@pytest.mark.parametrize("current", ["1.10.0", "1.10", "1.11.0", "2.0.0"])
def test_nothing_newer(current):
    assert not read_release(release(), current).newer


@pytest.mark.parametrize("answer", [None, [], "x", 3, {}, {"tag_name": None}, {"tag_name": ["1.0"]}])
def test_an_answer_that_makes_no_sense(answer):
    assert read_release(answer, "1.0.0") is None


@pytest.mark.parametrize(
    "tag", ["1.2; rm -rf ~", "../../x", "1.2\n", "v", "1..2", "9" * 5000, "1.2-beta", "１.２", "<b>1</b>"]
)
def test_a_version_is_only_numbers(tag):
    """It ends up in a command that people copy into a terminal."""
    assert parse_version(tag) is None and read_release(release(tag_name=tag), "1.0.0") is None


@pytest.mark.parametrize(
    "page",
    [
        "http://github.com/taara-apps/din/releases",
        "https://github.com.evil.example/taara-apps/din/releases",
        "https://github.com/taara-apps/din/../../evil/x",
        "https://github.com/taara-apps/din/releases\nfile:///etc/passwd",
        "https://github.com/taara-apps/din/?next=https://evil.example",
        "file:///etc/passwd",
        None,
        7,
    ],
)
def test_only_dins_own_page_is_opened(page):
    assert read_release(release(html_url=page), "1.0.0").page == RELEASES_PAGE


def test_odd_details_are_left_out():
    u = read_release(
        release(published_at="soon", body=5, assets=[None, {"name": "din-1.10.0.flatpak", "size": -1}]), "1"
    )
    assert u.released is None and u.new == [] and u.size is None
    assert read_release(release(assets="none"), "1").file is None
    assert read_release(release(assets=[{"name": "other.flatpak", "size": 5}]), "1").file is None


def test_notes_stay_short():
    many = highlights("\n".join(f"- thing {i} " + "x" * 5000 for i in range(5000)))
    assert 0 < len(many) <= 5 and all(len(n) <= 300 for n in many)
    assert highlights("First.\n\nSecond.\nThird.") == ["First.", "Second."]
    assert highlights("- a\x1b[31mb\u202ec") == ["a[31mbc"]


def test_once_a_day():
    day = 24 * 60 * 60
    assert due(day, 0) and not due(day - 1, 0)
    assert due(100, 200)  # the clock was set back
