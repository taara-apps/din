# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""appimage_libs.py APPDIR: copies every library Din's AppImage uses into APPDIR/lib: those its
programs and modules name, those GTK's descriptions for Python name, and what these need."""

import re
import shutil
import subprocess
import sys
from pathlib import Path

# Finds its other half in the system's own folders. The rest of the graphics libraries only pass
# on what they're asked, to the system's driver.
NOT_OURS = re.compile(r"libgbm\b.*")

app = Path(sys.argv[1])
seeds = [app / "usr/bin/python3", *app.rglob("*.so"), *app.rglob("*.so.*")]
cache = {
    line.split(" (")[0].strip(): line.split("=> ")[1]
    for line in reversed(
        subprocess.run(["ldconfig", "-p"], capture_output=True, text=True).stdout.splitlines()
    )
    if "x86-64" in line
}
for typelib in (app / "girepository-1.0").glob("*.typelib"):
    names = {n.decode() for n in re.findall(rb"lib[\w.+-]+\.so\.[\d.]+", typelib.read_bytes())}
    if any(name not in cache for name in names):  # about something that isn't installed here
        typelib.unlink()
        continue
    seeds += [Path(cache[name]) for name in names if not NOT_OURS.match(name)]

(app / "lib").mkdir(exist_ok=True)
done, missing = {}, set()
while seeds:
    file = seeds.pop()
    if file.name in done:
        continue
    done[file.name] = file
    out = subprocess.run(["ldd", file], capture_output=True, text=True).stdout
    for soname, path in re.findall(r"^\s*(\S+) => (\S+)", out, re.M):
        if path == "not":
            missing.add(f"{soname} (for {file.name})")
        elif NOT_OURS.match(soname):
            print(f"   {file.name} wants the system's {soname}")
        else:
            seeds.append(Path(path).parent / soname)
    if app not in file.parents:
        shutil.copy(file, app / "lib" / file.name)
shutil.copy("/lib64/ld-linux-x86-64.so.2", app / "lib")
print(f"   {len(list((app / 'lib').iterdir()))} libraries", *sorted(missing))
