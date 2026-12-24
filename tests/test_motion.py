# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Movement: which event a box belongs to after a change, halfway there."""

from datetime import datetime, timedelta

import pytest

gi = pytest.importorskip("gi")
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from din.model.models import Event, Occurrence
from din.widgets import motion as module

DAY = datetime(2026, 11, 25, 9)


class Still:
    """An animation that waits for the test."""

    def play(self):
        pass

    def skip(self):
        pass


class Area:
    def get_mapped(self):
        return True

    def queue_draw(self):
        pass


@pytest.fixture
def motion(monkeypatch):
    monkeypatch.setattr(module, "_ease", lambda *_args: Still())
    return module.Motion(Area())


def occ(uid, hours=0, days=0):
    ev = Event(uid, DAY + timedelta(hours=hours, days=days), DAY, calendar="c", uid=uid)
    return Occurrence(ev, ev.start, ev.start + timedelta(hours=1))


def box(o):
    return ((o.start - DAY).days * 100.0, (o.start.hour) * 50.0, 90.0, 50.0)


def draw(motion, occs):
    motion.begin()
    placed = {(o.event.uid, o.start): motion.place(o, box(o)) for o in occs}
    return placed, [(o.event.uid, opacity) for o, _box, opacity in motion.leaving()]


def test_moved_new_and_deleted(motion):
    before = [occ("moved"), occ("same", 3), occ("deleted", 5)]
    motion.change("week", before)
    draw(motion, before)
    after = [occ("moved", days=1), occ("same", 3), occ("new", 7)]
    motion.change("week", after)
    motion._t = 0.5
    placed, leaving = draw(motion, after)
    assert placed["moved", after[0].start] == ((50, 450, 90, 50), 1)
    assert placed["same", after[1].start] == (box(after[1]), 1)
    assert placed["new", after[2].start][1] == 0.5
    assert leaving == [("deleted", 0.5)]
    motion._t = 1
    placed, leaving = draw(motion, after)
    assert placed["moved", after[0].start] == (box(after[0]), 1) and not leaving


def test_one_of_a_series_moves_alone(motion):
    before = [occ("series", days=d) for d in range(4)]
    motion.change("week", before)
    draw(motion, before)
    after = [before[0], occ("series", hours=4, days=1), *before[2:]]
    motion.change("week", after)
    motion._t = 0.0
    placed, leaving = draw(motion, after)
    assert [placed["series", o.start][0] for o in after] == [box(o) for o in before]
    assert not leaving


def test_a_dragged_event_stays_where_its_let_go(motion):
    before = occ("a")
    motion.change("week", [before])
    motion.begin()
    motion.place(before, box(before))
    dropped = occ("a", days=2)
    motion.lifted(dropped, box(dropped))
    list(motion.leaving())
    motion.change("week", [dropped])
    motion._t = 0.0
    placed, _leaving = draw(motion, [dropped])
    assert placed["a", dropped.start] == (box(dropped), 1)


def test_another_page_doesnt_glide(motion):
    motion.change("week 1", [occ("a")])
    draw(motion, [occ("a")])
    motion.change("week 2", [occ("a", days=7)])
    assert motion._t == 1
