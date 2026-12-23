# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Din: plan your days. A Taara app for GNOME."""

VERSION = "1.0.0"
# Set by the installed launcher (src/bin/din.in); these are the values when run from source.
APP_ID = "io.github.taara_apps.Din"
PROFILE = "default"  # or "development"
WEBSITE = "https://taara-apps.github.io/din/"
HELP_URL = WEBSITE + "guide.html"
ISSUE_URL = "https://github.com/taara-apps/din/issues"
DONATE_URL = "https://ko-fi.com/taaraapps"  # Donate to Taara, in the About dialog


def main() -> int:
    import locale

    locale.setlocale(locale.LC_ALL, "")
    from .application import main as run

    return run()


__all__ = ["APP_ID", "DONATE_URL", "HELP_URL", "ISSUE_URL", "PROFILE", "VERSION", "WEBSITE", "main"]
