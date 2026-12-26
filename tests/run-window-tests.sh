#!/bin/bash
# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later
# Runs the tests that use Din's real window, on a hidden desktop (see hidden-desktop.sh).
cd "$(dirname "$0")/.."
export PYTHONPATH=$PWD/src  # the code beside these tests
export DIN_WINDOW_TEST=1
[[ "$*" == *tests/* ]] || set -- tests/window "$@"
exec tests/hidden-desktop.sh .venv/bin/python -m pytest -q "$@"
