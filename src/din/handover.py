# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""`din --quick-add` while Din is already open: the open one is asked over D-Bus, before
this one loads GTK and the rest of the app, which takes much longer than asking."""

from __future__ import annotations

import os

from gi.repository import Gio, GLib

from . import APP_ID

ANSWER_MS = 3000


def quick_add() -> bool:
    """Ask the Din that's open to show quick add. False if none is open."""
    # As GTK sends it: lets the window that opens come to the front.
    token = os.environ.get("XDG_ACTIVATION_TOKEN") or os.environ.get("DESKTOP_STARTUP_ID")
    names = ("activation-token", "desktop-startup-id") if token else ()
    try:
        Gio.bus_get_sync(Gio.BusType.SESSION).call_sync(
            APP_ID,
            "/" + APP_ID.replace(".", "/"),
            "org.freedesktop.Application",
            "ActivateAction",
            GLib.Variant("(sava{sv})", ("quick-add", [], {n: GLib.Variant("s", token) for n in names})),
            None,
            Gio.DBusCallFlags.NO_AUTO_START,
            ANSWER_MS,
            None,
        )
    except GLib.Error as e:
        # Too busy to answer yet: it has the message, and shows the window when it can.
        return e.matches(Gio.io_error_quark(), Gio.IOErrorEnum.TIMED_OUT)
    return True
