"""Index créés par whoosh-memory v0.16 sous whoosh-ng 5.4 (``tests/fixtures/legacy_home_v016``,
voir ``make_legacy_home.py``) : la version courante les ouvre, y cherche et y écrit sans
reconstruction (critère de la phase A de la SPEC v0.17)."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

FIXTURE = Path(__file__).parent / "fixtures" / "legacy_home_v016" / "home"


@pytest.fixture
def legacy_home(tmp_path):
    home = tmp_path / "home"
    shutil.copytree(FIXTURE, home)
    for path in home.rglob("*.json"):
        text = path.read_text(encoding="utf-8")
        path.write_text(text.replace("@HOME@", str(home)), encoding="utf-8")
    return home


def _call(p, tool, **args):
    out = json.loads(p.handle_tool_call(tool, args))
    assert "error" not in out, out
    return out


def test_v016_indexes_open_search_and_write(plugin, legacy_home):
    p = plugin.WhooshMemoryProvider()
    p.initialize("s2", hermes_home=str(legacy_home), platform="cli")

    hits = _call(p, "whoosh_search", query="optiplex")["results"]
    assert any("optiplex" in (h.get("content") or h.get("snippet") or "") for h in hits)
    assert _call(p, "whoosh_search", query="grenier")["results"]
    assert "optiplex" in p.prefetch("comment s'appelle mon serveur Proxmox ?")

    veille = _call(p, "whoosh_collection_search", collections=["veille"], query="agents")
    assert veille["results"][0]["title"] == "Agents IA"
    books = _call(p, "whoosh_collection_search", collections=["lectures"],
                  where={"status": "read"})["results"]
    assert [b["title"] for b in books] == ["Dune"]
    docs = _call(p, "whoosh_collection_search", collections=["docs"], query="postgresql")
    assert docs["results"][0]["fields"]["auteur"] == "David"
    photos = _call(p, "whoosh_collection_search", collections=["lina"],
                   where={"interieur_exterieur": "extérieur"})["results"]
    assert [r["filename"] for r in photos] == ["plage.png"]

    # Écritures dans les anciens index : mise à jour en place, ajout.
    v = p._collections.veille("veille")
    again = v.add(url="https://ex.com/a?utm_source=x", title="Agents IA", summary="revu")
    assert again["seen_count"] == 2 and v.stats()["documents"] == 1
    _call(p, "whoosh_add", content="La baie de brassage est dans le bureau.")
    p.shutdown()
    p = plugin.WhooshMemoryProvider()
    p.initialize("s3", hermes_home=str(legacy_home), platform="cli")
    assert _call(p, "whoosh_search", query="brassage")["results"]
    p.shutdown()
