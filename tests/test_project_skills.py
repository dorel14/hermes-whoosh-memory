"""Skills du dossier de travail : comme Hermes, ceux d'un dépôt git approuvé
(``skills.trusted_project_dirs``) sont cherchés avec ceux du profil, dans un index à part."""

from __future__ import annotations

import json

import pytest

from whoosh_memory.skills_index import (
    active_project,
    find_project_root,
    project_skills_dirs,
)


def _skill(root, name, text):
    d = root / name
    d.mkdir(parents=True)
    (d / "SKILL.md").write_text(
        f"---\nname: {name}\ndescription: {text}\n---\n# {name}\n## Usage\n{text}\n",
        encoding="utf-8")


@pytest.fixture
def setup(tmp_path):
    home = tmp_path / "home"
    _skill(home / "skills", "deploiement", "Déployer le serveur Proxmox du profil.")
    _skill(home / "skills", "facturation", "Facturation générale du profil.")
    project = tmp_path / "erp"
    (project / ".git").mkdir(parents=True)
    _skill(project / ".hermes" / "skills", "facturation", "Facturation ERP du projet, export SQL.")
    _skill(project / ".agents" / "skills", "migration-sql", "Migration SQL Server vers PostgreSQL.")
    (project / "src").mkdir()
    return home, project


def _config(home, trusted):
    home.mkdir(parents=True, exist_ok=True)
    lines = "skills:\n  trusted_project_dirs:\n" + "".join(f"    - {t}\n" for t in trusted)
    (home / "config.yaml").write_text(lines if trusted else "skills: {}\n", encoding="utf-8")


def test_project_rules(setup):
    home, project = setup
    assert find_project_root(project / "src") == project.resolve()
    assert len(project_skills_dirs(project, home / "skills")) == 2
    _config(home, [])
    assert active_project(home, project / "src") is None  # non approuvé : ignoré, comme Hermes
    _config(home, [str(project)])
    assert active_project(home, project / "src") == project.resolve()


def test_provider_searches_project_and_profile(plugin, setup):
    home, project = setup
    _config(home, [str(project)])
    p = plugin.WhooshMemoryProvider()
    p.initialize("s", hermes_home=str(home), platform="cli", cwd=str(project / "src"))
    p.on_session_end([])

    def search(q):
        return json.loads(p.handle_tool_call("whoosh_skill_search", {"query": q}))["results"]

    migration = search("migration postgresql")
    assert migration[0]["skill"] == "migration-sql" and migration[0]["source"] == "project"
    assert migration[0]["project"] == str(project.resolve())
    billing = [r for r in search("facturation") if r["skill"] == "facturation"]
    assert [r["source"] for r in billing] == ["project"]  # le projet masque le profil
    assert search("proxmox")[0]["source"] == "profile"
    p._config["skills_project_dirs"] = False
    p._project_skills = None
    assert all(r["source"] == "profile" for r in search("facturation migration"))
    p.shutdown()
