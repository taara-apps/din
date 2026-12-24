# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""The accounts' passwords, in the computer's own password store (libsecret: GNOME
Keyring, KWallet, or in a Flatpak a store of Din's own that the system unlocks). Never in
Din's files, and never printed. All of this waits, so it's for the sync threads."""

from __future__ import annotations

import sys

import gi
from gi.repository import GLib

try:
    gi.require_version("Secret", "1")
    from gi.repository import Secret
except (ImportError, ValueError):  # not installed: Din asks again each time it starts
    Secret = None


class Passwords:
    def __init__(self):
        self._now: dict[str, str] = {}  # those that couldn't be stored, until Din quits
        self._schema = Secret and Secret.Schema.new(
            "io.github.taara_apps.Din.Account",
            Secret.SchemaFlags.NONE,
            {"account": Secret.SchemaAttributeType.STRING},
        )

    def get(self, account: str) -> str | None:
        if account in self._now or Secret is None:
            return self._now.get(account)
        try:
            return Secret.password_lookup_sync(self._schema, {"account": account}, None)
        except GLib.Error as e:
            print(f"Din: couldn't read from the password store: {e.message}", file=sys.stderr)
            return None

    def set(self, account: str, password: str, label: str) -> bool:
        """False: it couldn't be stored, so Din knows it only until it quits."""
        try:
            if Secret is not None and Secret.password_store_sync(
                self._schema, {"account": account}, Secret.COLLECTION_DEFAULT, label, password, None
            ):
                self._now.pop(account, None)
                return True
        except GLib.Error as e:
            print(f"Din: couldn't write to the password store: {e.message}", file=sys.stderr)
        self._now[account] = password
        return False

    def forget(self, account: str) -> None:
        self._now.pop(account, None)
        if Secret is None:
            return
        try:
            Secret.password_clear_sync(self._schema, {"account": account}, None)
        except GLib.Error as e:
            print(f"Din: couldn't remove a password from the store: {e.message}", file=sys.stderr)
