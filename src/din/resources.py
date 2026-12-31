# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Registers the compiled GResource bundle (UI files, CSS, icons).

Must be imported before any module that defines a Gtk.Template class.
Rebuild the bundle with tools/build-resources.sh.
"""

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("PangoCairo", "1.0")
from gi.repository import Adw, Gio, PangoCairo

from .i18n import FOLDER

RESOURCE_BASE = "/io/github/taara_apps/Din"

Gio.Resource.load(str(FOLDER / "data/din.gresource"))._register()
Adw.init()  # template classes may use Adw widgets


def load_font() -> None:
    """Taara's font, Lexend, from Din's own files. Before Pango 1.56 an installed
    Lexend is used, or else the system's font."""
    fonts = PangoCairo.FontMap.get_default()
    if hasattr(fonts, "add_font_file"):
        fonts.add_font_file(str(FOLDER / "data/fonts/Lexend.ttf"))
