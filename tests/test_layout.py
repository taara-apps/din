# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""din.model holds Din's data and storage with no GTK, so it can be tested on its own."""

import pkgutil
import subprocess
import sys
from pathlib import Path

import din.model

MODEL = sorted(m.name for m in pkgutil.iter_modules(din.model.__path__))


def test_model_imports_no_gtk():
    code = (
        "import sys, importlib\n"
        f"for name in {MODEL!r}:\n"
        "    importlib.import_module('din.model.' + name)\n"
        "ui = [m for m in sys.modules if m.split('.')[-1] in ('Gtk', 'Gdk', 'Adw', 'Pango', 'PangoCairo')]\n"
        "print(ui)\n"
        "sys.exit(1 if ui else 0)\n"
    )
    src = Path(din.__file__).parents[1]
    result = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, env={"PYTHONPATH": str(src)}
    )
    assert result.returncode == 0, result.stdout + result.stderr
