# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Daily backups: a folder a day with a copy of every calendar file as it was.

A file that didn't change since the backup before is a hard link to that copy, so a
month of backups takes little more room than the calendars themselves. All of this is
for the worker that writes the calendars, so a copy is never of a half-made change."""

from __future__ import annotations

import filecmp
import os
import shutil
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from .files import atomic_write, fsync_dir

FOLDER = "daily"
STAMP = "%Y-%m-%dT%H%M%S"


@dataclass(frozen=True)
class Backup:
    path: Path
    at: datetime
    calendars: int
    task_lists: int = 0


def _files(folder: Path) -> list[Path]:
    try:
        return sorted(p for p in folder.iterdir() if p.suffix == ".ics" and not p.name.startswith("."))
    except (FileNotFoundError, NotADirectoryError):
        return []


def _stamp(name: str) -> datetime | None:
    try:
        return datetime.strptime(name, STAMP)
    except ValueError:
        return None


def _is_task_list(path: Path) -> bool:
    try:
        with path.open("rb") as f:
            return b"X-DIN-KIND:TASKS" in f.read(4096)
    except OSError:
        return False


class Backups:
    def __init__(self, calendars: Path, backups: Path):
        self.calendars = calendars
        self.folder = backups / FOLDER

    def _folders(self) -> list[tuple[datetime, Path]]:
        """Newest first; only folders Din named."""
        try:
            found = [(_stamp(p.name), p) for p in self.folder.iterdir() if p.is_dir()]
        except FileNotFoundError:
            return []
        return sorted(((at, p) for at, p in found if at), reverse=True)

    def list(self) -> list[Backup]:
        backups = []
        for at, path in self._folders():
            files = _files(path)
            tasks = sum(map(_is_task_list, files))
            if files:
                backups.append(Backup(path, at, len(files) - tasks, tasks))
        return backups

    def due(self, now: datetime) -> bool:
        """Once a day. A clock that was wrong (a backup from the future) doesn't stop them."""
        folders = self._folders()
        return not any(at.date() == now.date() for at, _path in folders)

    def make(self, now: datetime | None = None) -> Path | None:
        """Copy every calendar file. None if there are none."""
        files = _files(self.calendars)
        if not files:
            return None
        before = next((path for _at, path in self._folders()), None)
        now = now or datetime.now()
        while (target := self.folder / now.strftime(STAMP)).exists():
            now += timedelta(seconds=1)
        staged = self.folder / f".{target.name}.new"  # so half a backup never looks like one
        shutil.rmtree(staged, ignore_errors=True)
        staged.mkdir(parents=True, mode=0o700)
        try:
            for file in files:
                same = before / file.name if before else None
                if same and same.exists() and filecmp.cmp(file, same, shallow=False):
                    try:
                        os.link(same, staged / file.name)
                        continue
                    except OSError:
                        pass  # this disk has no hard links
                shutil.copyfile(file, staged / file.name)
                os.chmod(staged / file.name, 0o600)
                with open(staged / file.name, "rb") as f:
                    os.fsync(f.fileno())
            os.replace(staged, target)
        except OSError:
            shutil.rmtree(staged, ignore_errors=True)
            raise
        fsync_dir(self.folder)
        return target

    def purge(self, days: int, now: datetime | None = None) -> None:
        """Remove the ones older than that, but never the newest."""
        oldest = (now or datetime.now()) - timedelta(days=days)
        for at, path in self._folders()[1:]:
            if at < oldest:
                shutil.rmtree(path, ignore_errors=True)

    def restore(self, backup: Path, readable) -> list[str]:
        """Put its calendars back, after backing up what's there now. Calendars made since
        stay as they are. readable: called with each file first; raising stops everything
        before anything is written. Returns the names of the files that changed."""
        files = _files(backup)
        if not files:
            raise FileNotFoundError(str(backup))
        for file in files:
            readable(file)
        texts = {file.name: file.read_bytes().decode("utf-8") for file in files}
        self.make()
        changed = []
        for name, text in texts.items():
            path = self.calendars / name
            if not path.exists() or path.read_bytes() != text.encode():
                atomic_write(path, text)
                changed.append(name)
        return changed
