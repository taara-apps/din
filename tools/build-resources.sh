#!/bin/sh
# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later
# Compiles UI files, CSS and icons into src/din/data/din.gresource, and the
# settings schema into src/din/data/gschemas.compiled (for running from source;
# installed builds compile it into the system's schema folder).
# Run after changing anything listed in src/din/din.gresource.xml or the schema.
set -e
cd "$(dirname "$0")/.."
glib-compile-schemas --strict --targetdir=src/din/data data/
cd src/din
glib-compile-resources --target=data/din.gresource din.gresource.xml
echo "Built src/din/data/din.gresource and src/din/data/gschemas.compiled"
