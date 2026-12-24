# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Where Din keeps its files, and writing them safely. Small on purpose: the reminder
helper (waiting.py) uses it without loading any calendar code."""

from __future__ import annotations

import os
import shutil
from pathlib import Path

from gi.repository import GLib

CALENDARS_DIR = "calendars"
ACCOUNTS_DIR = "accounts"  # the copies of the calendars on servers


def data_dir() -> Path:
    """Din's data folder (in a Flatpak: ~/.var/app/io.github.taara_apps.Din/data/din)."""
    return Path(GLib.get_user_data_dir()) / "din"


def fsync_dir(path: Path) -> None:
    try:
        fd = os.open(path, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def atomic_write(path: Path, text: str, backup: Path | None = None, sync: bool = True) -> None:
    """Replace path with text in one step. With backup, the file's previous
    version is kept there first (as a hard link when possible: instant, and
    the old content stays exactly as it was). New files are only readable by
    their owner; others keep their permissions. A link stays a link: the file it
    points to is replaced. sync: wait until it's safely on the disk."""
    path = Path(os.path.realpath(path))
    path.parent.mkdir(parents=True, exist_ok=True)
    if backup is not None and path.exists():
        backup.parent.mkdir(parents=True, exist_ok=True)
        staged = backup.with_name(f".{backup.name}.new")
        staged.unlink(missing_ok=True)
        try:
            os.link(path, staged)
        except OSError:
            shutil.copy2(path, staged)
        os.replace(staged, backup)
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.unlink(missing_ok=True)  # left by a crash (or put there: never write through it)
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with open(fd, "w", encoding="utf-8", newline="") as f:
        if path.exists():
            os.fchmod(fd, path.stat().st_mode & 0o777)
        f.write(text)
        f.flush()
        if sync:
            os.fsync(fd)
    os.replace(tmp, path)
    if sync:
        fsync_dir(path.parent)
