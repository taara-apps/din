#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later
"""Makes Din's icon theme from the Taara icon set, under the names GTK looks for.

    python3 tools/make-icons.py path/to/Taara/assets/Icons

The set is drawn in lines, which GTK and other desktops can't always recolour, so each
line becomes a filled shape: a capsule per piece, all turning the same way, which fill
as one. Run it again after adding a name below; the results are committed.
"""

import json
import math
import re
import shutil
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

PACKAGE = Path(__file__).resolve().parent.parent / "src" / "din"
THEME = PACKAGE / "data" / "icons" / "DinTaara"
OWN = PACKAGE / "icons" / "scalable" / "actions"  # din-*: in the resources, so always found
SCALE = 16 / 24
INDEX = """[Icon Theme]
Name=DinTaara
Comment=The Taara icons Din uses; Adwaita has the rest
Inherits=Adwaita,hicolor
Directories=symbolic

[symbolic]
Context=Actions
Size=16
MinSize=8
MaxSize=512
Type=Scalable
"""
# GTK's name (without -symbolic): the Taara icon
NAMES = {
    "adw-external-link": "external-link",
    "alarm": "bell",
    "application-rss+xml": "rss",
    "avatar-default": "user",
    "camera-video": "video",
    "channel-secure": "lock",
    "checkbox-checked": "square-check",
    "contact-new": "user-plus",
    "dialog-information": "info",
    "dialog-question": "circle-question-mark",
    "dialog-warning": "alert-triangle",
    "document-edit": "pencil",
    "document-open": "folder-open",
    "document-print": "printer",
    "document-save": "download",
    "edit-clear": "x",
    "edit-copy": "copy",
    "edit-cut": "scissors",
    "edit-find": "search",
    "edit-paste": "clipboard",
    "edit-undo": "undo-2",
    "emoji-flags": "flag",
    "folder": "folder",
    "folder-download": "download",
    "folder-upload": "upload",
    "go-down": "chevron-down",
    "go-next": "chevron-right",
    "go-previous": "chevron-left",
    "go-up": "chevron-up",
    "help-about": "info",
    "help-browser": "circle-question-mark",
    "image-x-generic": "image",
    "input-keyboard": "keyboard",
    "insert-link": "link",
    "list-add": "plus",
    "list-drag-handle": "grip-vertical",
    "list-remove": "minus",
    "mail-attachment": "paperclip",
    "mark-location": "map-pin",
    "media-playlist-repeat": "repeat",
    "network-wireless": "wifi",
    "network-workgroup": "globe",
    "object-select": "check",
    "open-menu": "menu",
    "pan-down": "chevron-down",
    "pan-end": "chevron-right",
    "pan-start": "chevron-left",
    "pan-up": "chevron-up",
    "preferences-system": "settings",
    "preferences-system-notifications": "bell",
    "sidebar-show": "panel-left",
    "software-update-available": "circle-arrow-up",
    "system-search": "search",
    "task-due": "list-checks",
    "text-x-generic": "file-text",
    "user-trash": "trash",
    "value-decrease": "minus",
    "value-increase": "plus",
    "view-app-grid": "layout-grid",
    "view-dual": "columns-3",
    "view-grid": "table",
    "view-list": "list",
    "view-more": "ellipsis-vertical",
    "view-more-horizontal": "ellipsis",
    "view-paged": "square",
    "view-refresh": "refresh-cw",
    "view-reveal": "eye",
    "weather-clear": "sun",
    "weather-clear-night": "moon",
    "weather-few-clouds": "cloud-sun",
    "weather-few-clouds-night": "cloud-moon",
    "weather-fog": "cloud-fog",
    "weather-overcast": "cloud",
    "weather-showers": "cloud-rain",
    "weather-showers-scattered": "cloud-drizzle",
    "weather-snow": "cloud-snow",
    "weather-storm": "cloud-lightning",
    "window-close": "x",
    "window-maximize": "square",
    "window-minimize": "minus",
    "window-restore": "copy",
    "x-office-calendar": "calendar-days",
}
OWN_NAMES = {
    "din-advanced": "sliders-horizontal",
    "din-account-caldav": "plug",
    "din-account-icloud": "cloud",
    "din-account-nextcloud": "cloud-cog",
    "din-computer": "hard-drive",
    "din-password": "key",
    "din-align-starts": "align-start-horizontal",
    "din-bottom-bar": "panel-bottom",
    "din-calendars": "calendars",
    "din-clock": "clock",
    "din-free-times": "calendar-check",
    "din-back-up": "database-backup",
    "din-bring-over": "calendar-arrow-down",
    "din-data": "database",
    "din-restore": "archive",
    "din-start-fresh": "calendar-plus",
    "din-recently-deleted": "trash",  # not red in the menu, as "user-trash" is there
    "din-countdowns": "hourglass",
    "din-find-date": "calendar-search",
    "din-no-results": "search-x",
    "din-same-length": "stretch-horizontal",
    "din-space-evenly": "align-vertical-space-around",
    "din-templates": "bookmark",
    "din-today": "calendar-1",
}
# Lucide icons the design uses that aren't in the kit's folder (same style and license).
MORE = {
    "hourglass": '<path d="M5 22h14"/><path d="M5 2h14"/><path d="M17 22v-4.172a2 2 0 0 0-.586-1.414'
    'L12 12l-4.414 4.414A2 2 0 0 0 7 17.828V22"/><path d="M7 2v4.172a2 2 0 0 0 .586 1.414L12 12'
    'l4.414-4.414A2 2 0 0 0 17 6.172V2"/>',
}

Point = tuple[float, float]


def bezier(p: list[Point]) -> list[Point]:
    n = max(3, min(12, math.ceil(sum(math.dist(a, b) for a, b in zip(p, p[1:], strict=False)) * 1.2)))
    out = []
    for i in range(1, n + 1):
        q, t = p, i / n
        while len(q) > 1:
            q = [
                ((1 - t) * a[0] + t * b[0], (1 - t) * a[1] + t * b[1]) for a, b in zip(q, q[1:], strict=False)
            ]
        out.append(q[0])
    return out


def arc(p: Point, rx: float, ry: float, turn: float, large: int, sweep: int, q: Point) -> list[Point]:
    """SVG's elliptical arc (its implementation notes, F.6.5), without the first point."""
    if not rx or not ry or p == q:
        return [q]
    rx, ry, c, s = abs(rx), abs(ry), math.cos(math.radians(turn)), math.sin(math.radians(turn))
    dx, dy = (p[0] - q[0]) / 2, (p[1] - q[1]) / 2
    x, y = c * dx + s * dy, c * dy - s * dx
    grow = math.sqrt(max(1, (x / rx) ** 2 + (y / ry) ** 2))
    rx, ry = rx * grow, ry * grow
    below = (rx * y) ** 2 + (ry * x) ** 2
    k = math.sqrt(max(0, ((rx * ry) ** 2 - below) / below)) * (-1 if large == sweep else 1)
    cx, cy = k * rx * y / ry, -k * ry * x / rx
    start = math.atan2((y - cy) / ry, (x - cx) / rx)
    delta = (math.atan2((-y - cy) / ry, (-x - cx) / rx) - start) % math.tau
    if not sweep:
        delta -= math.tau
    mx, my = (p[0] + q[0]) / 2, (p[1] + q[1]) / 2
    n = max(2, math.ceil(abs(delta) / math.tau * max(12, min(28, 8 * max(rx, ry)))))
    out = []
    for i in range(1, n + 1):
        a = start + delta * i / n
        ex, ey = rx * math.cos(a) + cx, ry * math.sin(a) + cy
        out.append((c * ex - s * ey + mx, s * ex + c * ey + my))
    return out


def path_lines(d: str) -> list[list[Point]]:
    """The path's lines as points, curves in short pieces."""
    lines, pos, command, last = [], 0, "", ("", (0.0, 0.0))
    at = first = (0.0, 0.0)

    def number(pattern=r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?") -> float:
        nonlocal pos
        m = re.compile(r"[\s,]*(" + pattern + ")").match(d, pos)
        pos = m.end()
        return float(m.group(1))

    while m := re.compile(r"[\s,]*([A-Za-z]|(?=[-+.\d]))").match(d, pos):
        pos = m.end()
        if m.group(1):
            command = m.group(1)
        elif not command:
            break
        kind, base = command.upper(), at if command.islower() else (0.0, 0.0)

        def point(base=base) -> Point:
            x = number()
            return base[0] + x, base[1] + number()

        if kind == "Z":
            lines[-1].append(first)
            at = first
        elif kind == "M":
            at = first = point()
            lines.append([at])
            command = "l" if command == "m" else "L"
        else:
            if last[0] == "Z":
                lines.append([at])
            if kind == "L":
                new = [point()]
            elif kind == "H":
                new = [(base[0] + number(), at[1])]
            elif kind == "V":
                new = [(at[0], base[1] + number())]
            elif kind in "CSQT":
                mirrored = (2 * at[0] - last[1][0], 2 * at[1] - last[1][1])
                smooth = mirrored if last[0] in ("CS" if kind in "CS" else "QT") and last[0] else at
                handles = {"C": 2, "S": 1, "Q": 1, "T": 0}[kind]
                p = [at, *([smooth] if kind in "ST" else []), *(point() for _i in range(handles)), point()]
                new = bezier(p)
                last = (kind, p[-2])
            elif kind == "A":
                rx, ry, turn = number(), number(), number()
                large, sweep = int(number("[01]")), int(number("[01]"))
                new = arc(at, rx, ry, turn, large, sweep, point())
            else:
                raise ValueError(f"path command {command}")
            lines[-1] += new
            at = new[-1]
        if kind not in "CSQT":
            last = (kind, at)
    return lines


def shape_lines(e: ET.Element) -> list[list[Point]]:
    def v(name: str, default: float = 0) -> float:
        return float(e.get(name, default))

    if e.tag == "path":
        return path_lines(e.get("d"))
    if e.tag == "line":
        return [[(v("x1"), v("y1")), (v("x2"), v("y2"))]]
    if e.tag in ("polyline", "polygon"):
        n = [float(x) for x in re.findall(r"[-\d.]+", e.get("points"))]
        points = list(zip(n[::2], n[1::2], strict=True))
        return [points + points[:1] if e.tag == "polygon" else points]
    if e.tag in ("circle", "ellipse"):
        rx, ry = v("rx", v("r")), v("ry", v("r"))
        x, y = v("cx"), v("cy")
        return path_lines(f"M{x - rx} {y}A{rx} {ry} 0 1 1 {x + rx} {y}A{rx} {ry} 0 1 1 {x - rx} {y}Z")
    if e.tag == "rect":
        x, y, w, h = v("x"), v("y"), v("width"), v("height")
        r = min(v("rx", v("ry")), w / 2, h / 2)
        c = f"a{r} {r} 0 0 1 "
        return path_lines(
            f"M{x + r} {y}h{w - 2 * r}{c}{r} {r}v{h - 2 * r}{c}{-r} {r}"
            f"h{2 * r - w}{c}{-r} {-r}v{2 * r - h}{c}{r} {-r}Z"
        )
    raise ValueError(f"shape {e.tag}")


def num(x: float) -> str:
    return f"{x * SCALE:.2f}".rstrip("0").rstrip(".").replace("-0.", "-.") or "0"


def capsule(a: Point, b: Point, r: float) -> str:
    length = math.dist(a, b)
    nx, ny = ((a[1] - b[1]) / length * r, (b[0] - a[0]) / length * r) if length > 1e-6 else (0, r)
    corners = [(a[0] - nx, a[1] - ny), (b[0] - nx, b[1] - ny), (b[0] + nx, b[1] + ny), (a[0] + nx, a[1] + ny)]
    p = [f"{num(x)} {num(y)}" for x, y in corners]
    turn = f"A{num(r)} {num(r)} 0 0 1 "
    return f"M{p[0]}L{p[1]}{turn}{p[2]}L{p[3]}{turn}{p[0]}Z"


def filled(shapes: str, width: float) -> str:
    out = []
    for e in ET.fromstring(f"<svg>{shapes}</svg>").iter():
        if e.tag in ("svg", "g"):
            if e.get("transform"):
                raise ValueError("transform")
            continue
        for line in shape_lines(e):
            if e.get("fill") not in (None, "none"):
                area = sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(line, line[1:] + line[:1], strict=True))
                points = line if area > 0 else line[::-1]  # the way the capsules turn
                out.append("M" + "L".join(f"{num(x)} {num(y)}" for x, y in points) + "Z")
            if e.get("stroke") != "none":
                out += [capsule(a, b, width / 2) for a, b in zip(line, line[1:] or line, strict=False)]
    svg = '<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16"><path fill="#222" d="'
    return svg + "".join(out) + '"/></svg>\n'


def main(source: Path) -> None:
    data = json.loads((source / "icons.json").read_text("utf-8"))
    icons = data["icons"] | {name: {"svg": svg} for name, svg in MORE.items()}
    width = data["style"]["strokeWidth"]
    by_alias = {alias: name for name, icon in icons.items() for alias in icon.get("aliases", [])}
    shutil.rmtree(THEME, ignore_errors=True)
    (THEME / "symbolic").mkdir(parents=True)
    (THEME / "index.theme").write_text(INDEX)
    shutil.copyfile(source / "LICENSE-lucide.txt", THEME / "LICENSE-lucide.txt")
    for folder, names in ((THEME / "symbolic", NAMES), (OWN, OWN_NAMES)):
        for name, icon in names.items():
            icon = icon if icon in icons else by_alias[icon]
            (folder / f"{name}-symbolic.svg").write_text(filled(icons[icon]["svg"], width))
    print(f"{len(NAMES) + len(OWN_NAMES)} icons")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
