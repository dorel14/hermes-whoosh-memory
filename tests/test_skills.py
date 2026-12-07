"""Index dédié aux skills : parser, scan incrémental, recherche regroupée par skill."""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

import pytest

from whoosh_memory.skills_index import SkillsIndex, parse_skill

DOCKER_SKILL = """---
name: docker-deploy
description: "Déployer une stack docker compose sur le homelab."
version: 1.2.0
metadata:
  hermes:
    tags: [Docker, Homelab, Proxmox]
    related_skills: [ssh-access]
---

# Docker deploy

## Quand l'utiliser
- Mise à jour d'un conteneur.

## Procédure
### Sauvegarde
Faire un snapshot Proxmox avant toute mise à jour.

```bash
## commentaire, pas un titre
docker compose pull
```
"""

REVIEW_SKILL = """---
name: weekly-review
description: Revue hebdomadaire des tâches.
---
# Weekly
## Usage
Planifier la semaine à venir.
"""


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


@pytest.fixture
def skills_root(tmp_path):
    root = tmp_path / "skills"
    _write(root / "devops" / "docker-deploy" / "SKILL.md", DOCKER_SKILL)
    _write(
        root / "devops" / "docker-deploy" / "references" / "troubleshooting.md",
        "# Dépannage\n\n## Réseau\nVérifier le pont vmbr0 et le pare-feu.\n",
    )
    _write(root / "productivity" / "weekly-review" / "SKILL.md", REVIEW_SKILL)
    return root


@pytest.fixture
def index(tmp_path, skills_root):
    ix = SkillsIndex(tmp_path / "idx", lambda: [skills_root], disabled=lambda: set())
    ix.scan()
    return ix


def _skills(results):
    return [r["skill"] for r in results]


def test_parser_sections_tags_and_code_fences(skills_root):
    parsed = parse_skill(
        skills_root / "devops" / "docker-deploy" / "SKILL.md",
        root=skills_root,
        annexes=[skills_root / "devops" / "docker-deploy" / "references" / "troubleshooting.md"],
    )
    assert parsed.name == "docker-deploy"
    assert parsed.category == "devops"
    assert parsed.tags == ["Docker", "Homelab", "Proxmox"]
    assert parsed.related == ["ssh-access"]
    headings = [d.heading for d in parsed.docs if d.kind == "section"]
    assert headings == ["Quand l'utiliser", "Procédure > Sauvegarde"]  # « ## commentaire » ignoré
    refs = [d.heading for d in parsed.docs if d.kind == "reference"]
    assert refs == ["references/troubleshooting.md > Réseau"]


def test_search_finds_the_right_section(index):
    hit = index.search("snapshot")[0]
    assert hit["skill"] == "docker-deploy"
    assert hit["section"] == "Procédure > Sauvegarde"
    assert "snapshot" in hit["snippet"].lower()


def test_search_in_annex_files(index):
    hit = index.search("vmbr0")[0]
    assert hit["kind"] == "reference"
    assert hit["section"].startswith("references/troubleshooting.md")


def test_tag_match_ranks_first(index):
    assert _skills(index.search("homelab"))[0] == "docker-deploy"


def test_accents_are_folded(index):
    assert _skills(index.search("procedure")) == ["docker-deploy"]
    assert _skills(index.search("taches")) == ["weekly-review"]


def test_one_result_per_skill(index):
    results = index.search("docker compose proxmox snapshot mise a jour")
    assert _skills(results).count("docker-deploy") == 1


def test_category_filter(index):
    assert index.search("docker", category="productivity") == []
    assert _skills(index.search("docker", category="devops")) == ["docker-deploy"]


def test_disabled_skills_are_hidden(tmp_path, skills_root, index):
    hidden = SkillsIndex(
        tmp_path / "idx", lambda: [skills_root], disabled=lambda: {"docker-deploy"}
    )
    assert "docker-deploy" not in _skills(hidden.search("docker homelab"))


def test_incremental_scan(index, skills_root):
    assert index.scan() == {"skills": 2, "indexed": 0, "removed": 0, "errors": 0}

    skill_md = skills_root / "productivity" / "weekly-review" / "SKILL.md"
    skill_md.write_text(REVIEW_SKILL.replace("semaine", "quinzaine"), encoding="utf-8")
    os.utime(skill_md, ns=(time.time_ns(), time.time_ns() + 1_000_000))
    assert index.scan()["indexed"] == 1
    assert index.search("semaine") == []
    assert _skills(index.search("quinzaine")) == ["weekly-review"]

    for f in sorted((skills_root / "productivity").rglob("*"), reverse=True):
        f.unlink() if f.is_file() else f.rmdir()
    assert index.scan()["removed"] == 1
    assert index.search("quinzaine") == []
    assert index.stats()["skills"] == 1


def test_full_rebuild_keeps_results(index):
    before = _skills(index.search("snapshot"))
    stats = index.scan(full=True)
    assert stats["indexed"] == 2
    assert _skills(index.search("snapshot")) == before
    # 2 résumés + 3 sections + 1 section d'annexe
    assert index.stats()["documents"] == 6
    assert len(json.loads((index.index_dir / "manifest.json").read_text())) == 2


def test_unreadable_skill_is_counted_not_fatal(tmp_path, skills_root):
    bad = _write(skills_root / "broken" / "bad" / "SKILL.md", "---\nname: bad\n---\n## A\nok\n")
    bad.chmod(0)
    try:
        ix = SkillsIndex(tmp_path / "idx2", lambda: [skills_root], disabled=lambda: set())
        stats = ix.scan()
        if os.geteuid() != 0:  # root lit tout
            assert stats["errors"] == 1
        assert stats["indexed"] >= 2
    finally:
        bad.chmod(0o644)


def test_skill_dirs_and_disabled_from_hermes_config(tmp_path, monkeypatch):
    """Sans import interne de Hermes : config.yaml (create_dir, external_dirs, disabled)."""
    import sys
    import types

    from whoosh_memory import skills_index

    ext = tmp_path / "ext"
    ext.mkdir()
    (tmp_path / "mine").mkdir()
    cfg = {"skills": {"create_dir": "mine", "external_dirs": f"['{ext}', '/absent']",
                      "disabled": ["vieux", "hermes-agent"],
                      "platform_disabled": {"telegram": ["lourd"]}}}
    fake = types.ModuleType("hermes_cli.config")
    fake.load_config_readonly = lambda: cfg
    monkeypatch.setitem(sys.modules, "hermes_cli", types.ModuleType("hermes_cli"))
    monkeypatch.setitem(sys.modules, "hermes_cli.config", fake)
    dirs = skills_index.default_skills_dirs(tmp_path)()
    assert dirs == [tmp_path / "skills", (tmp_path / "mine").resolve(), ext.resolve()]
    monkeypatch.setenv("HERMES_PLATFORM", "telegram")
    assert skills_index.default_disabled_skills() == {"vieux", "lourd"}


def test_support_dirs_are_excluded(tmp_path):
    from whoosh_memory.skills_index import _is_excluded

    root = tmp_path
    (root / "outil").mkdir()
    (root / "outil" / "SKILL.md").write_text("---\nname: outil\n---\n", encoding="utf-8")
    assert _is_excluded(root / "outil" / "references" / "x" / "SKILL.md", root)
    assert _is_excluded(root / ".git" / "a" / "SKILL.md", root)
    assert not _is_excluded(root / "scripts" / "SKILL.md", root)  # pas de SKILL.md au-dessus
    assert not _is_excluded(root / "outil" / "SKILL.md", root)
