# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""User preferences, stored in GSettings (schema io.github.taara_apps.Din), so
`gsettings`, dconf Editor and desktop backups see them.

The schema is data/io.github.taara_apps.Din.gschema.xml. Installed builds find
it in the system's schema folder; run from the source folder, Din uses the copy
tools/build-resources.sh compiles into din/data/.
"""

from __future__ import annotations

import copy
from importlib.resources import files
from pathlib import Path

from gi.repository import Gio, GLib

from .i18n import _

SCHEMA_ID = "io.github.taara_apps.Din"


def _schema() -> Gio.SettingsSchema:
    default = Gio.SettingsSchemaSource.get_default()
    local = Path(str(files("din").joinpath("data")))
    if (local / "gschemas.compiled").exists():  # run from the source folder
        source = Gio.SettingsSchemaSource.new_from_directory(str(local), default, False)
    else:
        source = default
    schema = source.lookup(SCHEMA_ID, True) if source else None
    if schema is None:
        raise RuntimeError(f"GSettings schema {SCHEMA_ID} not found; run tools/build-resources.sh")
    return schema


def _plain(value: object) -> GLib.Variant:
    """A value inside an a{sv} dictionary."""
    if isinstance(value, bool):
        return GLib.Variant("b", value)
    if isinstance(value, int):
        return GLib.Variant("x", value)
    if isinstance(value, float):
        return GLib.Variant("d", value)
    return GLib.Variant("s", str(value))


def to_variant(type_string: str, value: object) -> GLib.Variant:
    """A Python value as the GVariant type a key stores. None means empty or nothing."""
    if type_string == "a{sv}":
        return GLib.Variant(type_string, {k: _plain(v) for k, v in (value or {}).items()})
    if type_string == "ms":
        return GLib.Variant(type_string, value or None)
    if type_string == "d":
        return GLib.Variant(type_string, float(value))
    if type_string in ("as", "aa{ss}"):
        return GLib.Variant(type_string, list(value or []))
    return GLib.Variant(type_string, value)


class Config:
    """Settings by name: config["view"], config["view"] = "week". Values are plain
    Python: None for an unset optional string, {} for an empty dictionary."""

    def __init__(self, settings: Gio.Settings | None = None):
        if settings is None:
            settings = Gio.Settings.new_full(_schema(), None, None)
        self.settings = settings
        self._schema = settings.props.settings_schema
        # Values are read often (while drawing, for every event), and reading
        # GSettings each time is slow: keep them, and forget one when it changes,
        # here or from outside (gsettings, dconf Editor, another copy of Din).
        self._cache: dict[str, object] = {}
        settings.connect("changed", lambda _s, key: self._cache.pop(key, None))

    def _type(self, key: str) -> str:
        return self._schema.get_key(key).get_value_type().dup_string()

    @property
    def online(self) -> bool:
        """May Din look up places and weather?"""
        return bool(self["online"] and not self["work-offline"])

    @property
    def app_name(self) -> str:
        """What the window calls the app: Din, or Calendar if that's easier to recognise."""
        return _("Calendar") if self["app-name"] == "calendar" else "Din"

    def __getitem__(self, key):
        try:
            value = self._cache[key]
        except KeyError:
            value = self._cache[key] = self.settings.get_value(key).unpack()
        # Lists and dictionaries are copied, so changing one never changes the setting.
        return copy.deepcopy(value) if isinstance(value, (list, dict)) else value

    def __setitem__(self, key, value):
        self.settings.set_value(key, to_variant(self._type(key), value))
        self._cache.pop(key, None)
