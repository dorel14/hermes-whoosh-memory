"""Interfaces générées : à jour par rapport à ui/, et page Desktop limitée au SDK de Hermes."""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_generated_bundles_are_up_to_date():
    res = subprocess.run([sys.executable, str(ROOT / "scripts" / "build_ui.py"), "--check"],
                         capture_output=True, text=True)
    assert res.returncode == 0, res.stderr


def test_desktop_page_imports_only_the_hermes_sdk():
    src = (ROOT / "desktop" / "plugin.js").read_text(encoding="utf-8")
    specifiers = set(re.findall(r"^import\s.*?from\s+'([^']+)'", src, flags=re.M))
    assert specifiers <= {"@hermes/plugin-sdk", "react", "react/jsx-runtime"}
    assert "id: PLUGIN_ID" in src and "const PLUGIN_ID = 'whoosh-memory'" in src
    banned_calls = ("eval(", "new Function(", "hermesDesktop", "querySelector",
                    "__HERMES_PLUGIN_SDK__")
    for banned in banned_calls:
        assert banned not in src


def test_both_interfaces_use_the_same_backend():
    manifest = json.loads((ROOT / "dashboard" / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["name"] == "whoosh-memory" and manifest["api"] == "plugin_api.py"
    core = (ROOT / "ui" / "core.js").read_text(encoding="utf-8")
    for route in ("/status", "/collections", "/settings", "/browse?path=", "/codemode/connect"):
        assert route in core


def test_every_interface_text_has_an_english_translation():
    core = (ROOT / "ui" / "core.js").read_text(encoding="utf-8")
    catalog_src = (ROOT / "ui" / "i18n_en.js").read_text(encoding="utf-8")
    catalog = json.loads(catalog_src[catalog_src.index("= {") + 2: catalog_src.rindex("}") + 1])
    keys = [json.loads(m) for m in re.findall(r'\bT\(("(?:[^"\\]|\\.)*")', core)]
    start = core.index("var HELP_FR = {")
    help_block = core[start: core.index("  };", start)]
    string = r'("(?:[^"\\]|\\.)*")'
    keys += [json.loads(m) for m in re.findall(r"^\s+\w+: " + string + ",?$", help_block, re.M)]
    for block in ("var SCHEMA_LABELS", "var FILLED_BY"):  # T(SCHEMA_LABELS[kind])…
        start = core.index(block)
        part = core[start: core.index("};", start)]
        keys += [json.loads(m) for m in re.findall(r"^\s+\w+: " + string + ",?$", part, re.M)]
    start = core.index("var FIELD_TYPES")  # T(t[1]) : libellés des types de champ
    part = core[start: core.index("]];", start) + 2]
    keys += [json.loads(m) for m in re.findall(r'\["\w+", ("(?:[^"\\]|\\.)*")\]', part)]
    start = core.index("var VEILLE_FIELDS")
    veille = core[start: core.index("];", start)]
    keys += [json.loads(m) for m in re.findall(r'(?:label|help): ("(?:[^"\\]|\\.)*")', veille)]
    for lookup in re.findall(r"T\(\(\{(.*?)\}\)\[", core, re.S):  # T(({ clé: "texte" })[k])
        keys += [json.loads(m) for m in re.findall(r':\s*("(?:[^"\\]|\\.)*")', lookup)]
    for envelope in ("dashboard.js", "desktop.js"):
        src = (ROOT / "ui" / envelope).read_text(encoding="utf-8")
        for key in ("liveText", "settingsWhere"):
            match = re.search(key + r""":\s*['"]([^'"]+)['"]""", src)
            if match:
                keys.append(match.group(1))
    assert len(keys) > 150
    missing = sorted({k for k in keys if k not in catalog})
    assert not missing, missing
    unused = sorted(set(catalog) - set(keys) - {"Index des skills", "Collection {0}", "fichiers",
                                                "skills", "images", "photos"})
    assert not unused, unused


def test_english_catalog_keeps_placeholders():
    src = (ROOT / "ui" / "i18n_en.js").read_text(encoding="utf-8")
    catalog = json.loads(src[src.index("= {") + 2: src.rindex("}") + 1])
    for fr, en in catalog.items():
        assert sorted(re.findall(r"\{\w+\}", fr)) == sorted(re.findall(r"\{\w+\}", en)), fr
