#!/bin/bash
# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later
# Are there known security problems in the Python packages Din comes with? Asks PyPI's
# database (pip-audit is fetched by uvx and not kept in the project). Run before a release.
set -e
cd "$(dirname "$0")/.."
uv export -q --no-dev --no-emit-project | uvx pip-audit --strict --require-hashes --disable-pip -r /dev/stdin
