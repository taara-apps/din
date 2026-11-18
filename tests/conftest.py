# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Tests never touch your real settings: GSettings keeps them in memory."""

import os

os.environ["GSETTINGS_BACKEND"] = "memory"
