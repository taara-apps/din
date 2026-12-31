# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""vendor.py MANIFEST FOLDER: unpacks the Python packages of the Flatpak manifest into
FOLDER, so the RPM and deb bring the versions the Flatpak has. Each file is checked against
the manifest's checksum. The ones made for a single Python version come from the system."""

import hashlib
import json
import platform
import shutil
import sys
import urllib.request
import zipfile
from pathlib import Path

FROM_THE_SYSTEM = ("lxml", "pyyaml")
manifest, folder = json.loads(Path(sys.argv[1]).read_text()), Path(sys.argv[2])
for module in manifest["modules"]:
    for source in module["sources"]:
        url = source.get("url", "")
        if not url.endswith(".whl") or platform.machine() not in source.get(
            "only-arches", [platform.machine()]
        ):
            continue
        name = url.rsplit("/", 1)[1]
        if name.startswith(FROM_THE_SYSTEM):
            continue
        assert name.endswith("-none-any.whl") or "-abi3-" in name, f"{name} is for one Python version"
        with urllib.request.urlopen(url, timeout=60) as r:
            data = r.read()
        assert hashlib.sha256(data).hexdigest() == source["sha256"], f"{name}: wrong checksum"
        wheel = folder / name
        wheel.parent.mkdir(parents=True, exist_ok=True)
        wheel.write_bytes(data)
        with zipfile.ZipFile(wheel) as z:
            assert not any(
                ".data/" in n for n in z.namelist() if not n.endswith("/") and "/scripts/" not in n
            ), name
            z.extractall(folder)
        wheel.unlink()
        print("  ", name)
# holidays/financial: when stock exchanges are closed, which Din doesn't show.
unused = ("*/tests", "*/test", "*.data", "bin", "holidays/financial", "*.dist-info/sboms")
for path in [path for pattern in unused for path in folder.glob(pattern)]:
    shutil.rmtree(path, ignore_errors=True)
for path in folder.glob("*.dist-info/RECORD"):  # only pip reads it
    path.unlink()
