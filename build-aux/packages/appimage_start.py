# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Starts Din from its AppImage (see AppRun)."""

import os
import sys
from pathlib import Path

here = os.environ["APPDIR"]
sys.path[1:1] = [f"{here}/usr/share/taara-din", f"{here}/usr/lib/taara-din"]
sys.argv[0] = "din"  # what logs call it
Path("/proc/self/comm").write_text("din")  # and the system monitor: it would say ld-linux
os.environ["DIN_LOCALEDIR"] = f"{here}/usr/share/locale"

from gi.repository import Gio, GLib

import din
from din import i18n  # noqa: F401

din.APPIMAGE = os.environ.get("APPIMAGE") or f"{here}/AppRun"

# GLib reads what AppRun set for Din once, and remembers it. Then it goes, so that the
# browser and other programs opened from Din don't get it.
GLib.get_system_data_dirs()
Gio.SettingsSchemaSource.get_default()
Gio.SettingsBackend.get_default()
Gio.TlsBackend.get_default()
for name in ("XDG_DATA_DIRS", "GI_TYPELIB_PATH", "GIO_MODULE_DIR", "GSETTINGS_BACKEND"):
    before = os.environ.pop(f"DIN_WAS_{name}", None)
    if before is None:
        del os.environ[name]
    else:
        os.environ[name] = before
for name in ("DIN_LOCALEDIR", "APPDIR", "APPIMAGE", "ARGV0", "OWD"):
    os.environ.pop(name, None)

sys.exit(din.main())
