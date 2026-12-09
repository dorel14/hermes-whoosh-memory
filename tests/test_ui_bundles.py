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
