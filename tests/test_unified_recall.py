"""Rappel unifié (SPEC v0.17, phase C) : une recherche, un bloc, un budget, sans fuite."""

from __future__ import annotations

import json
import time

import pytest

pytest.importorskip("agent.memory_provider")

GROUP = dict(platform="telegram", chat_id="-100", chat_name="Famille", chat_type="group",
             gateway_session_key="agent:main:telegram:group:-100")
DM_DAVID = dict(platform="telegram", chat_id="42", chat_type="dm", user_id="42",
                user_name="David", gateway_session_key="agent:main:telegram:dm:42")


@pytest.fixture
def make(tmp_path, plugin):
    created = []

    def _make(**kw):
        p = plugin.WhooshMemoryProvider()
        p.initialize(kw.pop("session", "s"), hermes_home=str(tmp_path), **kw)
        created.append(p)
        return p

    yield _make
    for p in created:
        p.shutdown()


def _call(p, tool, **args):
    return json.loads(p.handle_tool_call(tool, args))


def _setup(p):
    _call(p, "whoosh_add", content="Le serveur Proxmox de la maison a 32 Go de mémoire.")
    _call(p, "whoosh_veille_add", url="https://ex.com/pve9", title="Sortie de Proxmox 9",
          summary="Proxmox 9 apporte un nouveau noyau.", published_at=time.strftime("%Y-%m-%d"))
    _call(p, "whoosh_collections", action="update", name="veille", settings={"prefetch": True})
    _call(p, "whoosh_collections", action="create", name="faq", description="FAQ", recall=True)
    _call(p, "whoosh_collection_add", collection="faq", title="Proxmox",
          content="Proxmox se met à jour le dimanche.")
    p.on_session_end([])


def test_blocks_mode_is_unchanged(make):
    p = make(platform="cli")
    _setup(p)
    context = p.prefetch("et proxmox alors ?", session_id="autre")
    assert "Recent research" in context and "Collection excerpts" in context
    assert "whoosh_recall" not in {t["name"] for t in p.get_tool_schemas()}


def test_unified_mode_one_block_ordered_by_weights(make):
    p = make(platform="cli")
    _setup(p)
    p.save_config({"recall_mode": "unified"}, p._hermes_home)
    context = p.prefetch("et proxmox alors ?", session_id="autre")
    assert "Recent research" not in context and "Collection excerpts" not in context
    lines = context.splitlines()[1:]
    assert len(lines) == 3 and p.recall_status().count == 3
    assert lines[0].startswith("- [memory]")  # poids 2 : avant les autres sources
    assert {lines[1].split("]")[0], lines[2].split("]")[0]} == {"- [faq", "- [research: veille"}
    p.save_config({"recall_weights": "memory: 1, faq: 3"}, p._hermes_home)
    first = p.prefetch("et proxmox alors ?", session_id="autre").splitlines()[1]
    assert first.startswith("- [faq]")
    p.save_config({"recall_weights": "memory: 0"}, p._hermes_home)
    assert "- [memory]" not in p.prefetch("et proxmox alors ?", session_id="autre")


def test_unified_budget_is_never_exceeded(make):
    p = make(platform="cli")
    _setup(p)
    for i in range(10):
        _call(p, "whoosh_add", content=f"Note {i} sur proxmox : " + "détail " * 40)
    p.on_session_end([])
    p.save_config({"recall_mode": "unified", "prefetch_max_chars": 700}, p._hermes_home)
    context = p.prefetch("proxmox", session_id="autre")
    assert context and len(context) <= 700


def test_whoosh_recall_tool_and_explain(make):
    p = make(platform="cli")
    _setup(p)
    p.save_config({"recall_mode": "unified"}, p._hermes_home)
    assert "whoosh_recall" in {t["name"] for t in p.get_tool_schemas()}
    out = _call(p, "whoosh_recall", query="proxmox")["results"]
    assert {r["source"] for r in out} == {"memory", "veille", "faq"}
    assert set(out[0]) == {"source", "id", "text"}
    only = _call(p, "whoosh_recall", query="proxmox", sources=["faq"], explain=True)["results"]
    assert [r["source"] for r in only] == ["faq"]
    assert only[0]["rank_in_source"] == 1 and only[0]["weight"] == 1.0 and only[0]["score"] > 0


def test_unified_recall_never_leaks_private_memories(make):
    dm = make(session="dm", **DM_DAVID)
    dm.sync_turn("Mon code de portail est 4521, le portail du jardin",
                 "Noté", turn_author={"id": "42", "name": "David"})
    dm.on_session_end([])
    group = make(session="g", **GROUP)
    group.save_config({"admin_user_ids": "42", "recall_mode": "unified"}, group._hermes_home)
    group.on_turn_start(1, "x", author_id="42", author_name="David")  # même l'admin
    assert "4521" not in group.prefetch("quel est le code du portail du jardin ?")
    assert _call(group, "whoosh_recall", query="code portail jardin")["results"] == []


def test_private_collection_stays_out_of_unified_recall(make):
    admin = make(platform="cli")
    _call(admin, "whoosh_collections", action="create", name="rh", description="RH",
          recall=True, private=True)
    _call(admin, "whoosh_collection_add", collection="rh", title="Salaires",
          content="Grille des salaires confidentielle 2027.")
    admin.save_config({"recall_mode": "unified"}, admin._hermes_home)
    assert "confidentielle" in admin.prefetch("grille des salaires", session_id="x")
    other = make(session="o", **DM_DAVID)
    assert "confidentielle" not in other.prefetch("grille des salaires")
    assert _call(other, "whoosh_recall", query="grille salaires")["results"] == []
