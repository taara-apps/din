# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""The question about a Din that's open but doesn't answer."""

import os
import subprocess
import sys

import pytest
from test_handover import FROZEN

if not os.environ.get("WAYLAND_DISPLAY"):
    pytest.skip("needs a screen: tests/hidden-desktop.sh", allow_module_level=True)

ASK = f"""
import subprocess, sys
import din, din.frozen as frozen, din.handover as handover
from gi.repository import GLib
handover.ANSWER_MS = handover.AGAIN_MS = frozen.LOOK_MS = 300
handover.STARTS_S = 0  # not one that only just began
what, seconds = sys.argv[1], sys.argv[2]
other = subprocess.Popen([sys.executable, "-c", {FROZEN!r}, seconds], stdout=subprocess.PIPE, text=True)
assert other.stdout.readline() == "open\\n"
assert not handover.replace_older()
present = frozen.Adw.AlertDialog.present

def shown(alert, parent):
    present(alert, parent)
    if what != "wait":
        GLib.timeout_add(400, lambda: alert.emit("response", what))

frozen.Adw.AlertDialog.present = shown
print(frozen.make_way(), other.poll() is not None)
other.kill()
"""


@pytest.mark.parametrize(
    ("what", "seconds", "outcome"),
    [("end", 60, "ended True"), ("cancel", 60, "cancelled False"), ("wait", 3, "answered False")],
)
def test_asks_what_to_do(what, seconds, outcome):
    result = subprocess.run(
        ["dbus-run-session", "--", sys.executable, "-c", ASK, what, str(seconds)],
        capture_output=True,
        text=True,
        timeout=40,
    )
    assert result.stdout.splitlines() == [outcome], result.stderr
