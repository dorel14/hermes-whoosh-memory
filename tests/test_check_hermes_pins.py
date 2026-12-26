"""scripts/check_hermes_pins.py : nos dépendances face aux versions figées de Hermes."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

pytest.importorskip("packaging")
ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("check_hermes_pins",
                                              ROOT / "scripts" / "check_hermes_pins.py")
pins = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pins)


def _lock(tmp_path, **versions):
    body = "".join(f'[[package]]\nname = "{n}"\nversion = "{v}"\n\n' for n, v in versions.items())
    path = tmp_path / "uv.lock"
    path.write_text("version = 1\n\n" + body, encoding="utf-8")
    return path


def _project(tmp_path, deps):
    path = tmp_path / "pyproject.toml"
    path.write_text("[project]\nname = 'x'\nversion = '1'\ndependencies = [\n"
                    + "".join(f"  {d!r},\n" for d in deps) + "]\n", encoding="utf-8")
    return path


def test_our_dependencies_are_bounded(tmp_path):
    project = pins.tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    deps = project["project"]["dependencies"]
    assert any(d.startswith("whoosh-ng[vector]") for d in deps)
    assert pins.check(ROOT / "pyproject.toml", _lock(tmp_path)) == []  # bornes seulement


def test_conflicts_with_hermes_pins_are_reported(tmp_path):
    lock = _lock(tmp_path, numpy="1.26.4", pillow="13.0.0")
    project = _project(tmp_path, ["whoosh-ng[vector]>=8,<9", "Pillow>=10,<13", "requests>=2"])
    errors = pins.check(project, lock)
    assert any(e.startswith("numpy>=2") for e in errors)  # extra whoosh-ng[vector]
    assert any(e.startswith("pillow<13,>=10") or e.startswith("Pillow") for e in errors)
    assert any("requests>=2: pas de borne haute" == e for e in errors)
    ok = _lock(tmp_path, numpy="2.5.5", pillow="12.1.0")
    assert pins.check(_project(tmp_path, ["whoosh-ng[vector]>=8,<9", "Pillow>=10,<14"]), ok) == []
