#!/bin/sh
# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later
# Compiles the Blueprint UI files, CSS and icons into src/din/data/din.gresource, and the
# settings schema into src/din/data/gschemas.compiled (for running from source;
# installed builds compile it into the system's schema folder).
# Run after changing anything listed in src/din/din.gresource.xml or the schema.
set -e
cd "$(dirname "$0")/.."
glib-compile-schemas --strict --targetdir=src/din/data data/
if ! command -v blueprint-compiler >/dev/null; then
    echo "blueprint-compiler is needed: sudo dnf install blueprint-compiler" >&2
    echo "(or run this inside the GNOME SDK: flatpak run --command=sh --filesystem=\$PWD org.gnome.Sdk//51)" >&2
    exit 1
fi
UI=$(mktemp -d)
trap 'rm -rf "$UI"' EXIT
blueprint-compiler batch-compile "$UI/ui" src/din/ui src/din/ui/*.blp
cd src/din
glib-compile-resources --sourcedir="$UI" --sourcedir=. --target=data/din.gresource din.gresource.xml
echo "Built src/din/data/din.gresource and src/din/data/gschemas.compiled"
