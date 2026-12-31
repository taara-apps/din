# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""A Din that hangs while it starts ends itself, so that another can open."""

import os
import subprocess
import sys

import pytest

from din import stuck

# As a library that hangs: no other Python runs meanwhile, not even on another thread.
HANG = "import ctypes; hang = ctypes.PyDLL(None).sleep\n"

WATCHED = f"""
import sys, time
{HANG}
from din import stuck
stuck.STUCK_S = 2
what = sys.argv[1]
if what == "no stderr":
    sys.stderr = None
stuck.watch()
if what == "slow":
    for _ in range(5):
        time.sleep(0.5)
        stuck.alive()
elif what == "started":
    stuck.stop()
    stuck.alive()  # a last step that comes late starts nothing again
    hang(4)
else:
    hang(20)
stuck.stop()
print("went on")
"""


@pytest.mark.parametrize(
    ("what", "ends"), [("hangs", True), ("no stderr", True), ("slow", False), ("started", False)]
)
def test_only_one_that_hangs_ends(what, ends):
    result = subprocess.run([sys.executable, "-c", WATCHED, what], capture_output=True, text=True, timeout=15)
    assert (result.returncode, result.stdout) == ((1, "") if ends else (0, "went on\n")), result.stderr
    assert ("most recent call first" in result.stderr) == (what == "hangs")  # says where


def test_waiting_for_another_program_is_no_hang():
    assert stuck.STUCK_S > 2 * 25  # GLib gives up on a call after 25 seconds


# The whole app, and its calendars or its open window hang.
APP = f"""
import sys
{HANG}
from gi.repository import GLib
from din import application, stuck
stuck.STUCK_S = 6
application.waiting.become = lambda *_a: None  # no reminder helper afterwards
made = application.Backend

def backend(**how):
    print("starting", flush=True)
    if what == "starting":
        hang(60)
    return made(**how)

def look(app):
    if stuck._watching:
        return True
    print("shown", app.window is not None and app.window.get_mapped(), flush=True)
    hang(8)
    print("still there", flush=True)
    app.quit()

application.Backend = backend
what, sys.argv = sys.argv[1], ["din"]
if what != "starting":
    GLib.timeout_add(100, lambda: look(application.Gio.Application.get_default()))
sys.exit(application.main())
"""

TWO = f"""
import subprocess, sys
import din.frozen as frozen, din.handover as handover
handover.ANSWER_MS = handover.AGAIN_MS = frozen.LOOK_MS = 300
handover.STARTS_S = 0  # else it would wait, and not ask
first = subprocess.Popen([sys.executable, "-c", {APP!r}, "starting"], stdout=subprocess.PIPE, text=True)
assert first.stdout.readline() == "starting\\n"
print("way is free", handover.replace_older())
print(frozen.make_way(), first.wait(10), handover._owner())
"""

needs_screen = pytest.mark.skipif(
    not os.environ.get("WAYLAND_DISPLAY"), reason="needs a screen: tests/hidden-desktop.sh"
)


def run_app(code, *args):
    return subprocess.run(
        ["dbus-run-session", "--", sys.executable, "-c", code, *args],
        capture_output=True,
        text=True,
        timeout=50,
    )


@needs_screen
def test_the_next_din_opens_by_itself():
    """It asks about the one that hangs, until that has ended itself."""
    result = run_app(TWO)
    assert result.stdout.splitlines() == ["way is free False", "answered 1 None"], result.stderr


@needs_screen
def test_an_open_window_is_never_ended():
    result = run_app(APP, "open")
    assert result.stdout.splitlines() == ["starting", "shown True", "still there"], result.stderr
