# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Tests never touch your real settings: GSettings keeps them in memory. They all run in one
time zone, the one their times are written in, wherever the computer is."""

import os
import time

os.environ["GSETTINGS_BACKEND"] = "memory"
os.environ["TZ"] = "America/Toronto"
time.tzset()
