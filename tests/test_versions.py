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


def test_manifest_declares_every_tool(plugin):
    """Règle 6 du catalogue : provides_tools = outils réellement enregistrés."""
    import yaml

    from whoosh_memory import code_tools

    manifest = yaml.safe_load((ROOT / "plugin.yaml").read_text(encoding="utf-8"))
    provider_tools = [s["name"] for s in plugin.WhooshMemoryProvider().get_tool_schemas()]
    expected = sorted(provider_tools + list(code_tools.TOOL_NAMES))
    assert sorted(manifest["provides_tools"]) == expected


def test_secret_goes_through_hermes_secret_scope(monkeypatch):
    import sys
    import types

    from whoosh_memory.hermes_config import secret

    scope = types.ModuleType("agent.secret_scope")
    scope.get_secret = lambda name, default=None: "jeton-du-profil"
    monkeypatch.setitem(sys.modules, "agent.secret_scope", scope)
    monkeypatch.setenv("WHOOSH_MEMORY_VISION_TOKEN", "autre-profil")
    assert secret("WHOOSH_MEMORY_VISION_TOKEN") == "jeton-du-profil"


def test_catalog_entry_template_matches_manifest():
    import importlib.util

    import yaml

    script = ROOT / "scripts" / "catalog_entry.py"
    spec = importlib.util.spec_from_file_location("catalog_entry", script)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod.check() == []
    entry = yaml.safe_load(mod.render("a" * 40, "1.2.3"))
    assert entry["sha"] == "a" * 40 and entry["version"] == "1.2.3"
    assert entry["tier"] == "community" and entry["category"] == "memory"
    assert len(entry["description"]) > 80 and "Disclosure" in entry["description"]
