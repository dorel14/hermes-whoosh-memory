"""Graphe de la mémoire (façon Obsidian)."""

from __future__ import annotations

import json

import pytest

from whoosh_memory import memory_graph

pytest.importorskip("agent.memory_provider")


class FakeLlm:
    def __call__(self, instructions, text):
        return {"facts": [{"text": "David utilise un NAS Synology.", "kind": "fact",
                           "subject": "nas", "attribute": "marque", "certainty": "stated"}],
                "entities": [{"name": "NAS", "type": "tool", "aliases": []},
                             {"name": "David", "type": "person", "aliases": []}],
                "relations": [{"source": "David", "relation": "utilise", "target": "NAS"}]}, "m"


@pytest.fixture
def provider(tmp_path, plugin):
    (tmp_path / "whoosh-memory").mkdir()
    (tmp_path / "whoosh-memory" / "config.json").write_text(json.dumps(
        {"facts_extraction": True, "entities_extraction": True}))
    p = plugin.WhooshMemoryProvider()
    p.initialize("s1", hermes_home=str(tmp_path), platform="cli", user_id="1")
    p._facts_llm = FakeLlm()
    yield p
    p.shutdown()


def test_graph_links_facts_entities_sessions_and_notes(provider, tmp_path):
    provider.sync_turn("mon NAS Synology est plein", "Je vois.", session_id="s1")
    provider.sync_turn("il faut le vider", "D'accord.", session_id="s1")
    provider.handle_tool_call("whoosh_add", {"title": "Disques", "content": "Le NAS a 4 baies."})
    provider._flush()
    provider._extract_facts("s1")
    provider._flush()
    g = memory_graph.build(tmp_path / "whoosh-memory")
    by_type = {}
    for n in g["nodes"]:
        by_type.setdefault(n["type"], []).append(n["id"])
    assert by_type["session"] == ["session:s1"] and "session_turn" not in by_type
    kinds = {e["kind"] for e in g["edges"]}
    assert {"tiré de", "utilise", "citée dans", "sujet de", "cité dans"} <= kinds
    fact = by_type["fact"][0]
    local = memory_graph.build(tmp_path / "whoosh-memory", focus=fact, depth=1)
    assert fact in {n["id"] for n in local["nodes"]} and len(local["nodes"]) < len(g["nodes"])
    assert len(memory_graph.build(tmp_path / "whoosh-memory", limit=2)["nodes"]) == 2
