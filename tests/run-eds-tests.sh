#!/bin/bash
# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later
# Runs the EDS integration tests against a private, throwaway calendar service.
# Your real calendars are never touched: D-Bus, config, data and cache are all
# isolated in a temporary directory.
set -e
cd "$(dirname "$0")/.."
export PYTHONPATH=$PWD/src  # the code beside these tests
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT
export XDG_CONFIG_HOME=$TMP/config XDG_DATA_HOME=$TMP/data XDG_CACHE_HOME=$TMP/cache
# The desktop's own services listen in this folder: never the real one.
export XDG_RUNTIME_DIR=$TMP/run && mkdir -m 700 "$XDG_RUNTIME_DIR"
export DIN_EDS_TEST=1 GDK_DEBUG=no-portals ADW_DISABLE_PORTAL=1 GTK_A11Y=none
[[ "$*" == *tests/* ]] || set -- tests/test_eds.py tests/test_accounts.py "$@"
dbus-run-session -- .venv/bin/python -m pytest -q "$@"
