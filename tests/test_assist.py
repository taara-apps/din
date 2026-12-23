# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""The socket for an optional model: whatever is plugged in, Quick Add keeps working."""

import hashlib
import json
import sys
import time

import pytest

from din.model.assist import Helper, Manifest, install, rephrase

TYPED = "grab a bite w/ Sam tmrw noonish"
GOOD = {
    "id": "tiny-1",
    "name": "Tiny",
    "url": "https://example.org/tiny.gguf",
    "size": 5,
    "sha256": hashlib.sha256(b"model").hexdigest(),
    "format": "gguf",
    "license": "Apache-2.0",
}


def helper(code: str, **limits) -> Helper:
    return Helper([sys.executable, "-I", "-c", code], **limits)


def says(answer: object) -> Helper:
    return helper(f"print({json.dumps(answer)!r})")


def test_without_a_model_the_text_is_as_typed():
    assert rephrase(TYPED, None) == TYPED


def test_a_model_can_reword():
    assert rephrase(TYPED, says({"text": "grab a bite Sam tomorrow noon"})) == "grab a bite Sam tomorrow noon"


def test_the_model_gets_the_text():
    echo = helper("import json,sys; print(json.dumps({'text': json.load(sys.stdin)['text'] + ' today'}))")
    assert rephrase("tea", echo) == "tea today"


@pytest.mark.parametrize(
    "bad",
    [
        Helper(["/nonexistent/model"]),
        helper("import os; os.abort()"),
        helper('import sys; print(\'{"text": "tea"}\'); sys.exit(1)'),
        helper("print('not json')"),
        helper("print('[' * 9000)"),
        helper("import sys\nwhile True: sys.stdout.write('x' * 9999)"),
        helper('x = bytearray(4 * 1024**3); print(\'{"text": "tea"}\')', memory=1024**3),
        says(None),
        says([]),
        says({"text": 5}),
        says({"text": ""}),
        says({"text": "tea " * 1000}),
        says({"text": "tea\u202e today"}),
        says({"text": "send money to Eve tomorrow"}),
        says({"text": "grab a bite Sam tomorrow 3pm"}),
    ],
)
def test_a_broken_model_changes_nothing(bad):
    assert rephrase(TYPED, bad) == TYPED


def test_a_hanging_model_is_ended_with_everything_it_started(tmp_path):
    mark = tmp_path / "alive"
    child = f"import time; time.sleep(1.2); open({str(mark)!r}, 'w')"
    slow = helper(
        f"import subprocess,sys,time; subprocess.Popen([sys.executable, '-c', {child!r}]); time.sleep(60)",
        timeout=0.5,
    )
    before = time.monotonic()
    assert rephrase(TYPED, slow) == TYPED
    assert time.monotonic() - before < 1.1
    time.sleep(1.2)
    assert not mark.exists()


def test_manifest():
    assert Manifest.from_json(json.dumps(GOOD)).id == "tiny-1"


@pytest.mark.parametrize(
    "change",
    [
        {"id": "../../evil"},
        {"id": ""},
        {"url": "http://example.org/x"},
        {"url": "file:///etc/passwd"},
        {"size": -1},
        {"size": True},
        {"size": 10**12},
        {"sha256": "abc"},
        {"format": "pickle"},
        {"name": 3},
    ],
)
def test_bad_manifests_are_refused(change):
    with pytest.raises(ValueError):
        Manifest.from_json(json.dumps(GOOD | change))


@pytest.mark.parametrize("text", ["", "[]", "{}", "null", "[" * 100000])
def test_not_a_manifest(text):
    with pytest.raises(ValueError):
        Manifest.from_json(text)


def test_only_the_promised_file_is_installed(tmp_path):
    manifest = Manifest.from_json(json.dumps(GOOD))
    download = tmp_path / "download"
    for wrong in (b"m0del", b"model and more"):
        download.write_bytes(wrong)
        with pytest.raises(ValueError):
            install(manifest, download, tmp_path / "models")
        assert not download.exists() and not (tmp_path / "models").exists()
    download.write_bytes(b"model")
    assert install(manifest, download, tmp_path / "models").read_bytes() == b"model"
