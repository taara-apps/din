# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Runs inside a clean container after Din was installed from a package or the Flatpak, or with
the Python of its AppImage (see tools/test-packages.sh). Uses what the package asked for and
nothing else. Prints a line for each thing tried; exits 1 if any failed.

    try-inside.py files          the installed files, without a screen
    try-inside.py widgets        every module of Din, in a session with a screen
    try-inside.py session CMD…   in a session with a screen: CMD starts Din"""

import os
import re
import subprocess
import sys
import time
from pathlib import Path

APP = "io.github.taara_apps.Din"
PATH = "/" + APP.replace(".", "/")
IN_FLATPAK = Path("/.flatpak-info").exists()
APPDIR = os.environ.get("APPDIR", "")  # the AppImage's files, unpacked
ROOT = Path("/app" if IN_FLATPAK else f"{APPDIR}/usr")
NAME = "din" if IN_FLATPAK else "taara-din"  # of the command, and the folder with its files
SHARE, VENDOR = ROOT / "share", ROOT / ("lib" if IN_FLATPAK else f"lib/{NAME}")
LINKS = {
    "homepage": "https://taara-apps.github.io/din/",
    "bugtracker": "https://github.com/taara-apps/din/issues",
    "vcs-browser": "https://github.com/taara-apps/din",
    "donation": "https://ko-fi.com/taaraapps",
}
bad = 0


def say(ok, what, more=""):
    global bad
    bad += not ok
    print(f"  {'ok  ' if ok else 'FAIL'} {what}{': ' + str(more) if more != '' else ''}", flush=True)


def files():
    wanted = [
        "applications/{}.desktop", "metainfo/{}.metainfo.xml", "dbus-1/services/{}.service",
        "gnome-shell/search-providers/{}.search-provider.ini", "glib-2.0/schemas/{}.gschema.xml",
        "icons/hicolor/scalable/apps/{}.svg", "icons/hicolor/symbolic/apps/{}-symbolic.svg",
    ]  # fmt: skip
    if APPDIR:  # it writes the rest itself (see session)
        wanted = [w for w in wanted if w.split("/")[0] in ("metainfo", "glib-2.0", "icons")]
    missing = [w for w in (SHARE / w.format(APP) for w in wanted) if not w.is_file()]
    missing += [
        p
        for p in (f"{NAME}/din/data/din.gresource", f"{NAME}/din/data/fonts/Lexend.ttf")
        if not (SHARE / p).is_file()
    ]
    say(not missing, "every file is there", missing or "")
    left = [
        str(p)
        for d in (f"{NAME}/din", NAME)
        for p in (SHARE / d).glob("*")
        if p.suffix in (".blp", ".pyc", ".orig")
    ]
    say(not left, "nothing extra is packed", left or "")
    say(APP.encode() in (SHARE / "glib-2.0/schemas/gschemas.compiled").read_bytes(), "settings are set up")
    say((SHARE / "locale/fr/LC_MESSAGES/din.mo").is_file(), "translations")
    compiled = list(VENDOR.rglob("*.pyc")) and list((SHARE / NAME).rglob("*.pyc"))
    say(bool(compiled), "compiled for this Python", sys.version.split()[0])

    meta = (SHARE / f"metainfo/{APP}.metainfo.xml").read_text()
    found = dict(re.findall(r'<url type="([^"]+)">([^<]+)</url>', meta))
    say(
        all(found.get(k) == v for k, v in LINKS.items()),
        "links in the package info",
        "" if found == LINKS else found,
    )
    sys.path[1:1] = [str(SHARE / NAME), str(VENDOR)]
    import din

    ours = (din.WEBSITE, din.ISSUE_URL, din.DONATE_URL, din.HELP_URL)
    want = (*(LINKS[k] for k in ("homepage", "bugtracker", "donation")), LINKS["homepage"] + "guide.html")
    say(ours == want, "links in the app go to the same places", "" if ours == want else ours)

    # Every part of Din that needs no screen, and everything it brings.
    import importlib
    import pkgutil

    broken = []
    names = [m.name for m in pkgutil.walk_packages([str(SHARE / NAME / "din")], "din.")]
    for name in [n for n in names if n.startswith("din.model")]:
        try:
            importlib.import_module(name)
        except Exception as e:
            broken.append(f"{name}: {e!r}")
    say(not broken, f"{len(names)} parts of Din, its model loads", broken or "")
    for name in (
        "caldav",
        "icalendar",
        "recurring_ical_events",
        "requests",
        "holidays",
        "opening_hours",
        "hijridate",
        "lunardate",
        "pyluach",
    ):
        try:
            where = importlib.import_module(name).__file__
            say(
                where.startswith(str(VENDOR)),
                f"brings {name}",
                "" if where.startswith(str(VENDOR)) else where,
            )
        except Exception as e:
            say(False, f"brings {name}", repr(e))
    for name in ("lxml.etree", "yaml", "gi", "cairo"):
        try:
            importlib.import_module(name)
            say(True, f"finds the system's {name}")
        except Exception as e:
            say(False, f"finds the system's {name}", repr(e))
    unlicensed = [
        p.name
        for p in VENDOR.rglob("*.dist-info")
        if not any(re.match("licen|copying", f.name, re.I) for f in p.rglob("*") if f.is_file())
        and not (SHARE / f"{NAME}/licenses/{p.name.split('-')[0]}.txt").is_file()
    ]
    say(not unlicensed, "every package it brings has its licence", unlicensed or "")

    # Every system library named anywhere in Din, also those loaded only when needed.
    import gi

    code = "\n".join(p.read_text() for p in (SHARE / NAME / "din").rglob("*.py"))
    versions = dict(re.findall(r'require_version\("(\w+)", "([\d.]+)"\)', code))
    named = {
        n.split(" as ")[0].strip(" ()")
        for line in re.findall(r"from gi\.repository import (\([^)]*\)|.*)", code)
        for n in re.sub(r"#.*", "", line).split(",")
    } - {""}
    broken = []
    for name in sorted(named | set(versions)):
        try:
            if name in versions:
                gi.require_version(name, versions[name])
            importlib.import_module(f"gi.repository.{name}")
        except Exception as e:
            broken.append(f"{name}: {e}")
    say(not broken, f"the {len(named | set(versions))} system libraries Din names load", broken or "")
    import holidays
    import opening_hours

    gi.require_version("Gtk", "4.0")
    gi.require_version("GdkPixbuf", "2.0")
    from gi.repository import GdkPixbuf, Gtk

    svg = any(f.get_name() == "svg" for f in GdkPixbuf.Pixbuf.get_formats())
    say(svg or Gtk.get_minor_version() >= 20, "can draw Din's icons", f"GTK 4.{Gtk.get_minor_version()}")

    say(len(holidays.country_holidays("US", years=2026)) > 9, "knows public holidays")
    say(opening_hours.OpeningHours("Mo-Fr 09:00-17:00") is not None, "reads opening hours")


def widgets():
    """Every module, also those opened only now and then; needs a screen."""
    import importlib
    import pkgutil

    sys.path[1:1] = [str(SHARE / NAME), str(VENDOR)]
    import din

    broken = []
    names = [
        m.name for m in pkgutil.walk_packages([str(SHARE / NAME / "din")], "din.") if "__main__" not in m.name
    ]
    for name in names:
        try:
            importlib.import_module(name)
        except Exception as e:
            broken.append(f"{name}: {e!r}")
    say(not broken, f"all {len(names)} parts of Din {din.VERSION} load", broken or "")


def session(command):
    from gi.repository import Gio, GLib

    home = Path(os.environ["HOME"])
    flatpak = command[0] == "flatpak"
    data = home / (f".var/app/{APP}/data/din" if flatpak else ".local/share/din")
    calendars = data / "calendars"
    calendars.mkdir(parents=True, exist_ok=True)
    day = time.strftime("%Y%m%d")
    event = (
        "BEGIN:VEVENT\nUID:{}@test\nDTSTAMP:{day}T000000Z\nDTSTART:{day}T{}\nDTEND:{day}T{}\n"
        "SUMMARY:{}\nEND:VEVENT\n"
    )
    text = (
        "BEGIN:VCALENDAR\nVERSION:2.0\nPRODID:-//test//EN\nX-WR-CALNAME:Work\n"
        + event.format("one", "100000", "113000", "Quarterly planning", day=day)
        + event.format("two", "140000", "150000", "Lunch with Maya\nRRULE:FREQ=WEEKLY", day=day)
        + "END:VCALENDAR\n"
    )
    (calendars / "test.ics").write_text(text.replace("\n", "\r\n"), newline="")
    old = home / ".local/share/applications" / f"{APP}.desktop"  # as left by running Din from its source
    login = home / ".config/autostart" / f"{APP}.desktop"
    image = os.environ.get("IMAGE", "")  # the AppImage
    if not flatpak:
        for path in (old, login):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text('[Desktop Entry]\nType=Application\nName=Din\nExec="/gone/python3" -m din\n')

    bus = Gio.bus_get_sync(Gio.BusType.SESSION)

    def call(path, interface, method, args, reply=None, name=APP, wait=25000):
        return bus.call_sync(name, path, interface, method, args, reply, 0, wait, None).unpack()

    def running():
        return call(
            "/",
            "org.freedesktop.DBus",
            "NameHasOwner",
            GLib.Variant("(s)", (APP,)),
            name="org.freedesktop.DBus",
        )[0]

    def wait(what, seconds=30):
        until = time.time() + seconds
        while time.time() < until:
            try:
                if what():
                    return True
            except GLib.Error:
                pass
            time.sleep(0.2)
        return False

    def act(action, *args):
        call(PATH, "org.gtk.Actions", "Activate", GLib.Variant("(sava{sv})", (action, list(args), {})))

    def picture(name):
        if os.path.isdir("/shots"):
            before = set(Path.cwd().glob("*.png"))
            subprocess.run(["weston-screenshooter"], timeout=20, capture_output=True)
            for p in set(Path.cwd().glob("*.png")) - before:
                p.replace(f"/tmp/{name}.png")
                subprocess.run(
                    ["cp", f"/tmp/{name}.png", f"/shots/{os.environ['SYSTEM']}-{name}.png"], check=False
                )

    log = open("/tmp/din.log", "w")
    started = time.time()
    din = subprocess.Popen(command, stdout=log, stderr=log)
    opened = wait(lambda: running() or din.poll() is not None) and din.poll() is None
    say(opened, "opens", f"{time.time() - started:.1f} s")
    if not opened:
        print(Path("/tmp/din.log").read_text()[-2500:])
        return
    time.sleep(6)
    say(din.poll() is None, "stays open")
    picture("main")
    if not flatpak:
        if image:
            say(f'\nExec="{image}" %U\n' in old.read_text(), "is among the apps, and opens from there")
        else:
            say(not old.exists(), "clears an old launcher that no longer works")
        now = f"Exec={f'"{image}"' if image else '/usr/bin/taara-din'} --background" in login.read_text()
        say(now, "starts at login with the installed Din")
    for action in ("preferences", "shortcuts", "about", "check-updates"):
        act(action)
        time.sleep(2.5)
        say(din.poll() is None, f"opens {action}")
        picture(action)
    act("quit")
    say(wait(lambda: not running(), 15), "closes")
    time.sleep(2)  # then a small helper takes its place, to wait for the next reminder
    helper = subprocess.run(["pgrep", "-af", "--", "--reminders"], capture_output=True, text=True).stdout
    say(
        bool(helper) and din.poll() in (None, 0),
        "leaves its reminder helper waiting",
        helper.strip() or din.poll(),
    )
    if image:
        mounts = Path("/proc/mounts").read_text().count(".mount_")
        say(mounts == 1, "lets go of the files it had open", "" if mounts == 1 else mounts)
        call("/", "org.freedesktop.DBus", "ReloadConfig", None, name="org.freedesktop.DBus")

    # GNOME search starts Din like this, with no window.
    provider = (PATH + "/SearchProvider", "org.gnome.Shell.SearchProvider2")
    try:
        ids = call(*provider, "GetInitialResultSet", GLib.Variant("(as)", (["quarterly"],)))[0]
        names = [m.get("name") for m in call(*provider, "GetResultMetas", GLib.Variant("(as)", (ids,)))[0]]
        say(
            "Quarterly planning" in names, "answers GNOME search from closed, and reads calendar files", names
        )
        act("quit")
    except GLib.Error as e:
        say(False, "answers GNOME search from closed", e.message)
    kept = (calendars / "test.ics").read_text()
    say("Quarterly planning" in kept and "RRULE:FREQ=WEEKLY" in kept, "the calendar file is still whole")
    log.flush()
    text = Path("/tmp/din.log").read_text()
    # Not about Din: a container has no accessibility service or portal, and newer libadwaitas would
    # rather have the dark style in one file, which older ones can't read.
    known = re.compile(
        r"accessibility bus|Failed to read portal settings|Cannot get portal"
        r"|style-(dark|hc)\.css is deprecated"
        r"|camel provider directory|Sources5"  # GNOME's calendar service: optional
        r"|Fontconfig (warning|error)|libEGL warning|MESA|VK_ERROR"  # the AppImage with the system's
    )
    trouble = [x for x in text.splitlines() if re.search(r"CRITICAL|Traceback|Error|couldn.t|WARNING", x)]
    trouble = [x for x in trouble if not known.search(x)]
    say(not trouble, "nothing went wrong in its log", trouble[:12] or "")


match sys.argv[1]:
    case "files":
        files()
    case "widgets":
        widgets()
    case _:
        session(sys.argv[2:])
sys.exit(bad > 0)
