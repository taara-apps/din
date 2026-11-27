#!/bin/sh
# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later
# Shows Din events in the GNOME Activities search.
# GNOME Shell only reads search providers from system folders, so this one
# file needs administrator rights. Log out and back in afterwards.
set -e
cd "$(dirname "$0")/.."
sed -e 's|@APP_ID@|io.github.taara_apps.Din|g' -e 's|@OBJECT_PATH@|/io/github/taara_apps/Din|g' \
    data/io.github.taara_apps.Din.search-provider.ini.in > /tmp/din-search-provider.ini
sudo install -Dm644 /tmp/din-search-provider.ini \
    /usr/local/share/gnome-shell/search-providers/io.github.taara_apps.Din.search-provider.ini
rm -f /tmp/din-search-provider.ini
echo "Installed. Log out and back in, then search for an event in Activities."
