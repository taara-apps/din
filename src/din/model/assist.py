# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""The place for an optional language model that makes Quick Add smarter.

Din works fully without one: quickadd.py's rules understand the text, and always
have the last word. A model, if one is installed, only says what was typed in
other words ("grab a bite w/ Sam tmrw noonish" → "grab a bite Sam tomorrow noon"),
and the rules read that. It can only use words and numbers that were typed, and words the
rules know. It never touches the calendar: the person sees what was understood, and
adds it or not. With no answer, a late or a made-up one, the text is read as typed.

Models are swappable: each is a file with a Manifest that says where it's from and
its checksum. The program that runs one is separate from Din (see Helper), so if it
hangs, crashes or runs out of memory, Din carries on.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import resource
import signal
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from .quickadd import MAX_TEXT

TIMEOUT_S = 4.0
MAX_MEMORY = 3 * 1024**3
MAX_ANSWER = 16_384  # bytes
MAX_MODEL = 2 * 1024**3
FORMATS = ("gguf",)  # only data: never a format that can hold code, like pickle


@dataclass(frozen=True)
class Manifest:
    """What Din knows about a model before running (or downloading) it."""

    id: str
    name: str
    url: str
    size: int
    sha256: str
    format: str
    license: str

    @classmethod
    def from_json(cls, text: str) -> Manifest:
        """Raises ValueError if anything about it isn't as it should be."""
        try:
            data = json.loads(text)
            manifest = cls(**{name: data[name] for name in cls.__dataclass_fields__})
        except (KeyError, RecursionError, TypeError) as e:
            raise ValueError("Not a model's manifest") from e
        texts = (manifest.id, manifest.name, manifest.url, manifest.sha256, manifest.format, manifest.license)
        if not all(isinstance(t, str) and 0 < len(t) <= 1000 for t in texts):
            raise ValueError("Not a model's manifest")
        if not re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,63}", manifest.id):  # it names a file
            raise ValueError("Bad model id")
        url = urlsplit(manifest.url)
        if url.scheme != "https" or not url.hostname:
            raise ValueError("Models only come over HTTPS")
        if type(manifest.size) is not int or not 0 < manifest.size <= MAX_MODEL:
            raise ValueError("Bad model size")
        if not re.fullmatch(r"[0-9a-f]{64}", manifest.sha256):
            raise ValueError("Bad checksum")
        if manifest.format not in FORMATS:
            raise ValueError("Unknown model format")
        return manifest


def install(manifest: Manifest, download: Path, folder: Path) -> Path:
    """Move a downloaded model into the models folder, if it's exactly the file the
    manifest promises. Raises ValueError (and deletes the download) if not.
    Slow for a big file: call it on a worker thread."""
    digest = hashlib.sha256()
    with open(download, "rb") as f:
        right = os.fstat(f.fileno()).st_size == manifest.size
        while right and (chunk := f.read(1 << 20)):
            digest.update(chunk)
    if not right or digest.hexdigest() != manifest.sha256:
        download.unlink()
        raise ValueError("The model is not the file it should be")
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{manifest.id}.{manifest.format}"
    os.replace(download, path)
    return path


class Helper:
    """The program that runs a model: started for each question with the text as JSON
    on its input, it writes {"text": "…"} and ends."""

    def __init__(self, argv: list[str], timeout: float = TIMEOUT_S, memory: int = MAX_MEMORY):
        self.argv, self.timeout, self.memory = argv, timeout, memory

    def ask(self, text: str) -> str | None:
        """What it answered, or None for any kind of trouble. Waits for the answer:
        call it on a worker thread."""
        question = json.dumps({"version": 1, "text": text[:MAX_TEXT]}).encode()
        # Into a file, whose size the system limits: the answer can't fill the memory.
        with tempfile.TemporaryFile() as out:
            try:
                process = subprocess.Popen(  # noqa: S603 (the program Din comes with)
                    self.argv,
                    stdin=subprocess.PIPE,
                    stdout=out,
                    stderr=subprocess.DEVNULL,
                    start_new_session=True,  # so what it starts can be ended with it
                )
            except (OSError, ValueError):
                return None
            try:
                for limit, value in (
                    (resource.RLIMIT_AS, self.memory),
                    (resource.RLIMIT_FSIZE, MAX_ANSWER),
                    (resource.RLIMIT_CORE, 0),
                ):
                    resource.prlimit(process.pid, limit, (value, value))
                process.communicate(question, timeout=self.timeout)
            except (OSError, ValueError, subprocess.TimeoutExpired):
                return None
            finally:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except (ProcessLookupError, PermissionError):
                    pass
                process.wait()
            if process.returncode != 0:
                return None
            out.seek(0)
            try:
                answer = json.loads(out.read(MAX_ANSWER))
            except (ValueError, RecursionError):
                return None
        said = answer.get("text") if isinstance(answer, dict) else None
        return said if isinstance(said, str) else None


# Words an answer may add: those the rules know. Anything else must have been typed.
_RULE_WORDS = frozenset(
    """today tomorrow monday tuesday wednesday thursday friday saturday sunday january february
    march april may june july august september october november december am pm noon midnight
    morning afternoon evening night tonight next this week weekend month year day days weeks
    months years hour hours minute minutes every other weekday weekdays all at on in from to
    for until the of and times""".split()
)


def _words(text: str) -> list[str]:
    return re.findall(r"\d+|[^\W\d_]+", text.casefold())


def rephrase(text: str, helper: Helper | None) -> str:
    """The text for Quick Add's rules to read: the model's wording if there's a model
    and its answer can be trusted, otherwise what was typed."""
    if helper is None or not text.strip():
        return text
    try:
        said = helper.ask(text)
    except Exception:  # whatever is wrong with the add-on, Quick Add works
        return text
    if not said or not said.strip() or len(said) > MAX_TEXT or not said.isprintable():
        return text
    if set(_words(said)) - set(_words(text)) - _RULE_WORDS:
        return text  # it made something up
    return said
