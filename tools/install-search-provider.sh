#!/bin/sh
# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later
# Shows Din events in the GNOME Activities search.
# GNOME Shell only reads search providers from system folders, so this one
# file needs administrator rights. Log out and back in afterwards.
set -e
cd "$(dirname "$0")/.."
sudo install -Dm644 src/din/data/search-provider.ini \
    /usr/local/share/gnome-shell/search-providers/io.github.taara_apps.Din.search-provider.ini
echo "Installed. Log out and back in, then search for an event in Activities."
