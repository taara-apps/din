#!/bin/bash
# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later
# Runs the tests that use Din's real window, on a hidden desktop of their own (it needs
# mutter). Your desktop, settings and calendars are never touched: D-Bus, config, data,
# cache and the runtime folder are all in a temporary folder.
set -e
cd "$(dirname "$0")/.."
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT
export XDG_CONFIG_HOME=$TMP/config XDG_DATA_HOME=$TMP/data XDG_CACHE_HOME=$TMP/cache XDG_STATE_HOME=$TMP/state
export XDG_RUNTIME_DIR=$TMP/run && mkdir -m 700 "$XDG_RUNTIME_DIR"
export DIN_WINDOW_TEST=1 GSETTINGS_BACKEND=memory GDK_DEBUG=no-portals ADW_DISABLE_PORTAL=1 GTK_A11Y=none
export LC_ALL=en_US.UTF-8 LANGUAGE=en TZ=Europe/Paris
unset DISPLAY WAYLAND_DISPLAY
dbus-run-session -- mutter --headless --no-x11 --wayland-display=din-tests --virtual-monitor 1600x1000 -- \
  "${PYTHON:-.venv/bin/python}" -m pytest -q tests/window "$@"
