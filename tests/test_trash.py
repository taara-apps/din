# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Recently Deleted's file, and how undoing goes with it."""

import json
import time

import pytest

from din.model.history import History
from din.model.trash import EVENT, FILE, KEEP_S, Deleted, Trash

NOW = time.time()


def entry(**values) -> Deleted:
    return Deleted(
        **{"text": "x", "kind": EVENT, "calendar": "c", "calendar_name": "Home", "color": "#fff", "uid": "u"}
        | values
    )


def test_kept_for_30_days_newest_first_and_private(tmp_path):
    trash = Trash(tmp_path)
    old, new = entry(at=NOW - KEEP_S + 3600, id="old"), entry(at=NOW, id="new")
    trash.add([old, entry(at=NOW - KEEP_S - 60), new])
    trash.save()
    assert (tmp_path / FILE).stat().st_mode & 0o777 == 0o600
    again = Trash(tmp_path)
    assert again.shown() == [new, old]
    again.purge(NOW + 7200)
    assert again.shown() == [new]


def test_undone_entries_wait_unseen_for_redo(tmp_path):
    trash = Trash(tmp_path)
    trash.add([entry(id="a"), entry(id="b")])
    trash.toggle(["a"])
    trash.save()
    again = Trash(tmp_path)
    assert [e.id for e in again.shown()] == ["b"] and again.active(["a", "b"]) == ("b",)
    again.toggle(["a", "gone"])
    assert {e.id for e in again.shown()} == {"a", "b"}


@pytest.mark.parametrize("text", ["", "[]", "[" * 9999, '{"deleted": 3}', "\x00"])
def test_a_damaged_file_is_set_aside(tmp_path, text):
    (tmp_path / FILE).write_text(text)
    trash = Trash(tmp_path)
    assert trash.shown() == []
    trash.add([entry()])
    trash.save()
    assert len(Trash(tmp_path).shown()) == 1
    assert (tmp_path / FILE).with_suffix(".damaged").read_text() == text


def test_one_bad_entry_doesnt_lose_the_others(tmp_path):
    trash = Trash(tmp_path)
    trash.add([entry()])
    trash.save()
    data = json.loads((tmp_path / FILE).read_text())
    data["deleted"] += [3, {}, data["deleted"][0] | {"at": "soon"}, data["deleted"][0] | {"text": None}]
    (tmp_path / FILE).write_text(json.dumps(data))
    assert len(Trash(tmp_path).shown()) == 1


def test_history_names_the_entries_and_reads_older_files(tmp_path):
    path = tmp_path / "h.json"
    path.write_text(json.dumps({"undo": [["Old", [["c", "u", ["x"]]]]], "redo": []}))
    history = History(path)
    history.record("Delete", [("c", "u", ["x"])], ["id"])
    assert [(label, ids) for label, _s, ids in History(path).undo] == [("Old", []), ("Delete", ["id"])]


def test_deleted_for_good_cant_be_undone(tmp_path):
    history = History(tmp_path / "h.json")
    history.record("Change u", [("c", "u", ["before"])])
    history.record("Move both", [("c", "u", ["x"]), ("c", "other", ["y"])])
    history.record("Delete u", [("c", "u", ["x"])], ["id"])
    history.forget({("c", "u")}, {"id"})
    assert history.undo == [("Move both", [("c", "other", ["y"])], [])]
