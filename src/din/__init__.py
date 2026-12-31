# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Din: plan your days. A Taara app for GNOME."""

VERSION = "2.2.1"
# Set by the installed launcher (src/bin/din.in); these are the values when run from source.
APP_ID = "io.github.taara_apps.Din"
PROFILE = "default"  # or "development"
COMMAND = ""  # the installed command, as in /usr/bin/taara-din
APPIMAGE = ""  # the file, if Din runs from its AppImage (build-aux/packages/appimage_start.py)
WEBSITE = "https://taara-apps.github.io/din/"
HELP_URL = WEBSITE + "guide.html"
ISSUE_URL = "https://github.com/taara-apps/din/issues"
DONATE_URL = "https://ko-fi.com/taaraapps"  # Donate to Taara, in the About dialog


def main() -> int:
    import locale
    import sys

    try:
        locale.setlocale(locale.LC_ALL, "")
    except locale.Error:  # the system doesn't have the language it's set to
        locale.setlocale(locale.LC_ALL, "C.UTF-8")
    if sys.argv[1:] == ["--reminders"]:  # waiting while the app is closed: no GTK
        from .waiting import main as wait

        return wait()
    if sys.argv[1:] == ["--quick-add"]:  # if Din is open already, that one shows it
        from .handover import quick_add

        shown = quick_add()
        if shown is None:
            from .frozen import make_way

            shown = make_way() != "ended"
        if shown:
            return 0
    elif not any(arg.startswith("--") for arg in sys.argv[1:]):
        from .handover import replace_older

        if not replace_older():
            from .frozen import make_way

            if make_way() == "cancelled":
                return 1
    import gc

    gc.disable()  # loading makes hardly any garbage, but looking for it takes time (application.py)
    from .application import main as run

    return run()


__all__ = [
    "APPIMAGE",
    "APP_ID",
    "COMMAND",
    "DONATE_URL",
    "HELP_URL",
    "ISSUE_URL",
    "PROFILE",
    "VERSION",
    "WEBSITE",
    "main",
]
