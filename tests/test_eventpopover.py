# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""The event popover's text: clickable links and addresses, notes cut short."""

import gi

gi.require_version("Gtk", "4.0")

from din.widgets.eventpopover import first_lines, linkify


def test_links_in_text_become_clickable_and_text_is_escaped():
    markup = linkify("Agenda <draft> at https://example.com/a?b=1&c=2. Thanks")
    assert '<a href="https://example.com/a?b=1&amp;c=2">https://example.com/a?b=1&amp;c=2</a>' in markup
    assert "&lt;draft&gt;" in markup and markup.endswith(". Thanks")


def test_plain_address_links_to_a_map():
    assert linkify("Byward Market, Ottawa", address=True) == (
        '<a href="maps:q=Byward%20Market%2C%20Ottawa">Byward Market, Ottawa</a>'
    )


def test_location_that_is_a_link_stays_a_link():
    assert linkify("https://meet.example.com/abc", address=True).startswith(
        '<a href="https://meet.example.com/abc"'
    )


def test_notes_show_their_first_three_lines():
    assert first_lines("one\ntwo\nthree") == "one\ntwo\nthree"
    assert first_lines("one\ntwo\nthree\nfour") == "one\ntwo\nthree…"
