"""Toutes les déclarations de version suivent celle de pyproject.toml (gérées par
python-semantic-release, ``[tool.semantic_release].version_variables``)."""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _config():
    return tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))


def test_every_version_declaration_matches_pyproject():
    data = _config()
    version = data["project"]["version"]
    declared = data["tool"]["semantic_release"]["version_variables"]
    for item in declared:
        path, var = item.rsplit(":", 1)
        text = (ROOT / path).read_text(encoding="utf-8")
        match = re.search(rf"""["']?{re.escape(var)}["']?\s*[:=]\s*["']?([0-9][^"'\s,]*)""", text)
        assert match, f"{path} : {var} introuvable"
        assert match.group(1) == version, f"{path} : {match.group(1)} au lieu de {version}"


def test_all_bundled_skills_are_versioned():
    variables = _config()["tool"]["semantic_release"]["version_variables"]
    declared = {i.rsplit(":", 1)[0] for i in variables}
    for skill in (ROOT / "whoosh_memory" / "skills").glob("*/SKILL.md"):
        assert str(skill.relative_to(ROOT)) in declared, f"ajouter {skill} à version_variables"


def test_commit_checker():
    import importlib.util

    script = ROOT / "scripts" / "check_commits.py"
    spec = importlib.util.spec_from_file_location("check_commits", script)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    ok = ["feat(photos): filtre where", "fix: réglage vide", "feat!: renomme un outil",
          "chore(release): v0.12.0 [skip ci]", "Merge pull request #10 from dorel14/x",
          "docs(readme): section release"]
    bad = ["Ajout photos", "feat:sans espace", "Feat: majuscule", "fixup! feat: x",
           "feat(photos) : espace avant", "wip: en cours", "feat: " + "x" * 120]
    assert all(mod.check_header(h) is None for h in ok)
    assert all(mod.check_header(h) for h in bad)
    assert mod.check_message("# commentaire\n\nfeat: ok\n\ncorps") is None
