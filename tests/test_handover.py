# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""`din --quick-add` while Din is open: asks the open one, without loading GTK."""

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

import din

# The Din that's open: says what it's asked, and with which token.
OPEN = """
import sys
from gi.repository import Gio, GLib
from din import APP_ID

class App(Gio.Application):
    times = 0

    def do_before_emit(self, data):
        self.token = data.unpack().get("activation-token")
    def do_activate(self):
        self.hold()
        print("open", flush=True)
        if "old" in sys.argv and self.times:
            self.quit()
        self.times += 1

app = App(application_id=APP_ID)
action = Gio.SimpleAction.new("quick-add", None)
action.connect("activate", lambda *_a: (print("asked with", app.token, flush=True), app.quit()))
if "old" not in sys.argv:
    app.add_action(action)
GLib.timeout_add_seconds(20, app.quit)
app.run([])
"""

ASK = f"""
import os, subprocess, sys
import din, din.handover
print("nobody", din.handover.quick_add())
other = subprocess.Popen([sys.executable, "-c", {OPEN!r}], stdout=subprocess.PIPE, text=True)
assert other.stdout.readline() == "open\\n"
os.environ["XDG_ACTIVATION_TOKEN"] = "front"
sys.argv = ["din", "--quick-add"]
print("main", din.main())
print(other.communicate(timeout=20)[0].split())
old = subprocess.Popen([sys.executable, "-c", {OPEN!r}, "old"], stdout=subprocess.PIPE, text=True)
assert old.stdout.readline() == "open\\n"
print("old", din.handover.quick_add(), old.communicate(timeout=20)[0].split())
print("toolkit", [m for m in sys.modules if m.split(".")[-1] in ("Gtk", "Gdk", "Adw", "application")])
"""


@pytest.mark.skipif(not shutil.which("dbus-run-session"), reason="needs dbus-run-session")
def test_the_open_din_is_asked_without_loading_gtk(tmp_path):
    result = subprocess.run(
        ["dbus-run-session", "--", sys.executable, "-c", ASK],
        capture_output=True,
        text=True,
        timeout=60,
        env={
            "PATH": "/usr/bin:/bin",
            "PYTHONPATH": str(Path(din.__file__).parents[1]),
            "XDG_RUNTIME_DIR": str(tmp_path),
            "HOME": str(tmp_path),
        },
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == [
        "nobody False",
        "main 0",
        "['asked', 'with', 'front']",
        "old True ['open']",  # from before an update: its window
        "toolkit []",
    ]


@pytest.mark.skipif(not shutil.which("dbus-run-session"), reason="needs dbus-run-session")
def test_without_a_screen_it_ends(tmp_path):
    """Half started, it would keep Din's name, and every later start would go to it."""
    result = subprocess.run(
        ["dbus-run-session", "--", sys.executable, "-m", "din"],
        capture_output=True,
        text=True,
        timeout=60,
        env={
            "PATH": "/usr/bin:/bin",
            "PYTHONPATH": str(Path(din.__file__).parents[1]),
            "XDG_RUNTIME_DIR": str(tmp_path),
            "HOME": str(tmp_path),
            "GSETTINGS_BACKEND": "memory",
        },
    )
    assert result.returncode == 1
    assert "no screen" in result.stderr and "Traceback" not in result.stderr


# A Din that's open, from before an update or not: it quits when it's asked to.
RUNNING = """
import sys
from gi.repository import Gio, GLib
from din import APP_ID

app = Gio.Application(application_id=APP_ID)
app.connect("activate", lambda _a: (app.hold(), print("open", flush=True)))
leave = Gio.SimpleAction.new("quit", None)
leave.connect("activate", lambda *_a: GLib.timeout_add(300, app.quit))  # still saving
app.add_action(leave)
if sys.argv[1]:
    app.add_action(Gio.SimpleAction.new_stateful("version", None, GLib.Variant("s", sys.argv[1])))
GLib.timeout_add_seconds(20, app.quit)
app.run([])
"""

REPLACE = f"""
import subprocess, sys
import din, din.handover
din.handover.VERSION = "2.10.0"
din.handover.replace_older()  # none is open
for version in ("", "2.9.1", "2.10.0", "2.11.0"):
    other = subprocess.Popen([sys.executable, "-c", {RUNNING!r}, version], stdout=subprocess.PIPE, text=True)
    assert other.stdout.readline() == "open\\n"
    din.handover.replace_older()
    try:
        other.wait(timeout=0.5)
        print(version or "old", "made way")
    except subprocess.TimeoutExpired:
        print(version, "stays")
        other.kill()
        other.wait()
"""


@pytest.mark.skipif(not shutil.which("dbus-run-session"), reason="needs dbus-run-session")
def test_an_older_din_makes_way(tmp_path):
    result = subprocess.run(
        ["dbus-run-session", "--", sys.executable, "-c", REPLACE],
        capture_output=True,
        text=True,
        timeout=60,
        env={
            "PATH": "/usr/bin:/bin",
            "PYTHONPATH": str(Path(din.__file__).parents[1]),
            "XDG_RUNTIME_DIR": str(tmp_path),
            "HOME": str(tmp_path),
        },
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == ["old made way", "2.9.1 made way", "2.10.0 stays", "2.11.0 stays"]


# A Din that hangs: it has the name, and GLib answers some calls for it, but it doesn't.
FROZEN = """
import sys, time
from gi.repository import Gio
from din import APP_ID

app = Gio.Application(application_id=APP_ID)
app.register(None)
print("open", flush=True)
time.sleep(float(sys.argv[1]))
app.connect("activate", lambda _a: app.hold())
from gi.repository import GLib
GLib.timeout_add_seconds(20, app.quit)
app.run([])
"""

END = f"""
import signal, subprocess, sys, time
import din, din.handover as handover
handover.ANSWER_MS, handover.AGAIN_MS, handover.STARTS_S, handover.QUITS_MS = 300, 300, 0, 300

def start(seconds):
    code = [sys.executable, "-c", {FROZEN!r}, str(seconds)]
    one = subprocess.Popen(code, stdout=subprocess.PIPE, text=True)
    assert one.stdout.readline() == "open\\n"
    return one

print("nobody", handover.frozen(), handover.can_end(), handover.end(), handover.replace_older())
one = start(60)
print("hangs", handover.frozen(), handover.replace_older(), handover.quick_add(), handover.can_end())
real, handover._owner = handover._owner, lambda *_a: 4242  # numbers that aren't ours: a container's
print("container", handover.can_end(), handover.end())
handover._owner = real
print("ended", handover.end(), one.wait(timeout=5) == -signal.SIGTERM, handover.replace_older())
busy = start(1)
handover.AGAIN_MS = 5000
print("only busy", handover.replace_older(), handover.quick_add())
busy.kill()
busy.wait()
handover.AGAIN_MS, handover.STARTS_S = 300, 30
slow = start(3)
print("still starting", handover.replace_older(), handover.quick_add())
slow.kill()
print("toolkit", [m for m in sys.modules if m.split(".")[-1] in ("Gtk", "Gdk", "Adw", "frozen")])
"""


@pytest.mark.skipif(not shutil.which("dbus-run-session"), reason="needs dbus-run-session")
def test_one_that_hangs_can_be_ended(tmp_path):
    """It would keep Din's name, and every later start would wait for it and then give up."""
    result = subprocess.run(
        ["dbus-run-session", "--", sys.executable, "-c", END],
        capture_output=True,
        text=True,
        timeout=60,
        env={
            "PATH": "/usr/bin:/bin",
            "PYTHONPATH": str(Path(din.__file__).parents[1]),
            "XDG_RUNTIME_DIR": str(tmp_path),
            "HOME": str(tmp_path),
        },
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == [
        "nobody False False True True",
        "hangs True False None True",
        "container False False",
        "ended True True True",
        "only busy True True",
        "still starting True True",
        "toolkit []",
    ]
