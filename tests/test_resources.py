# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""The compiled GResource must be rebuilt after UI, CSS or icon changes."""

import gettext
import re
import shutil
import subprocess
from pathlib import Path

import pytest

PKG = Path(__file__).resolve().parents[1] / "src" / "din"


def test_gresource_is_up_to_date():
    manifest = (PKG / "din.gresource.xml").read_text()
    bundle = PKG / "data" / "din.gresource"
    assert bundle.exists(), "run tools/build-resources.sh"
    # The .ui files are compiled from Blueprint: the .blp is the source to compare.
    listed = [re.sub(r"^ui/(.+)\.ui$", r"ui/\1.blp", f) for f in re.findall(r">([^<]+)</file>", manifest)]
    sources = [PKG / f for f in listed] + [PKG / "din.gresource.xml"]
    stale = [str(s.relative_to(PKG)) for s in sources if s.stat().st_mtime > bundle.stat().st_mtime]
    assert not stale, f"run tools/build-resources.sh (changed: {', '.join(stale)})"


def test_settings_schema_is_compiled():
    schema = PKG.parents[1] / "data" / "io.github.taara_apps.Din.gschema.xml"
    compiled = PKG / "data" / "gschemas.compiled"
    assert compiled.exists() and compiled.stat().st_mtime >= schema.stat().st_mtime, (
        "run tools/build-resources.sh"
    )


def test_ui_text_uses_typographic_characters():
    """HIG writing style: “…” not "...", ’ not ' in user-visible UI files."""
    for blp in (PKG / "ui").glob("*.blp"):
        for label in re.findall(r'_\("([^"]*)"\)', blp.read_text()):
            assert "..." not in label, f"{blp.name}: use … in {label!r}"
            assert "'" not in label, f"{blp.name}: use ’ in {label!r}"


def test_ui_text_is_translatable():
    """Every visible text property in the Blueprint files is marked for translation."""
    visible = (
        "label",
        "title",
        "subtitle",
        "description",
        "tooltip-text",
        "placeholder-text",
        "button-label",
        "text",
    )
    for blp in (PKG / "ui").glob("*.blp"):
        text = blp.read_text()
        assert 'translation-domain "din";' in text, blp.name
        for name, value in re.findall(r'^\s*([a-z-]+): "([^"]*)";', text, re.M):
            if name in visible and value.strip() and value != "Din":
                raise AssertionError(f"{blp.name}: {name}: {value!r} isn't translatable: use _(…)")


def test_translation_function_is_never_shadowed():
    """`_` is gettext; using it as a throwaway variable hides it (and crashes in
    any language but English)."""
    import ast

    for path in PKG.rglob("*.py"):
        tree = ast.parse(path.read_text())
        imports_gettext = any(
            isinstance(n, ast.ImportFrom) and any(a.name == "_" for a in n.names) for n in ast.walk(tree)
        )
        if not imports_gettext:
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Name) and node.id == "_" and isinstance(node.ctx, ast.Store):
                raise AssertionError(f"{path.name}:{node.lineno} assigns to _")
            if isinstance(node, ast.arg) and node.arg == "_":
                raise AssertionError(f"{path.name}:{node.lineno} uses _ as a parameter")


def test_every_icon_is_in_the_resources():
    listed = (PKG / "din.gresource.xml").read_text()
    icons = [p.relative_to(PKG).as_posix() for p in (PKG / "icons").rglob("*.svg")]
    assert icons and [i for i in icons if i not in listed] == []


@pytest.mark.skipif(not shutil.which("msgfmt"), reason="needs gettext")
def test_the_compiled_translations_are_the_ones_in_po(tmp_path):
    """After changing one: tools/update-translations.sh."""
    for lang in (PKG.parents[1] / "po" / "LINGUAS").read_text().split():
        new = tmp_path / f"{lang}.mo"
        subprocess.run(["msgfmt", "-o", new, PKG.parents[1] / "po" / f"{lang}.po"], check=True)
        texts = []
        for path in (new, PKG / "locale" / lang / "LC_MESSAGES" / "din.mo"):
            with path.open("rb") as file:
                texts.append(gettext.GNUTranslations(file)._catalog)
            texts[-1].pop("")  # when it was made
        assert texts[0] == texts[1]
