"""Entités et relations (étape 5) avec un modèle auxiliaire simulé."""

from __future__ import annotations

import json

import pytest

from whoosh_memory import governance
from whoosh_memory.entities import EntityStore, valid_graph
from whoosh_memory.facts import FactStore, extract_session

pytest.importorskip("agent.memory_provider")

ME = {"session_id": "s1", "scope": "cli:s1"}
GROUP = {"session_id": "g", "scope": "agent:main:telegram:group:-1", "chat_type": "group",
         "chat_id": "-1"}


def _turns(session="s1", meta=ME, n=2):
    return [{"id": f"turn:{session}:{i}", "text": f"échange {i}",
             "meta": {**meta, "created_at": 1700000000 + i}} for i in range(n)]


class FakeLlm:
    def __init__(self, *payloads):
        self.payloads = list(payloads)
        self.calls = []

    def __call__(self, instructions, text):
        self.calls.append(instructions)
        return (self.payloads.pop(0) if self.payloads else {"facts": []}), "fake"


GRAPH = {
    "facts": [{"text": "Lina travaille sur le projet whoosh-ng.", "kind": "fact",
               "subject": "lina", "attribute": "projet", "certainty": "stated"}],
    "entities": [{"name": "Lina", "type": "person", "aliases": ["l'agent Lina"]},
                 {"name": "whoosh-ng", "type": "project", "aliases": []}],
    "relations": [{"source": "Lina", "relation": "travaille sur", "target": "whoosh-ng"},
                  {"source": "whoosh-ng", "relation": "dépend de", "target": "Python"},
                  {"source": "Lina", "relation": "est", "target": "Lina"}],
}


def test_valid_graph_creates_missing_ends_and_drops_loops():
    found, links = valid_graph(GRAPH)
    assert {e["name"] for e in found} == {"Lina", "whoosh-ng", "Python"}
    assert len(links) == 2


def test_extraction_records_graph_with_provenance_and_reuses_names(tmp_path):
    db = tmp_path / "facts.db"
    store, graph = FactStore(db), EntityStore(db)
    llm = FakeLlm(GRAPH, {"facts": [], "entities": [{"name": "l'agent Lina", "type": "other"}],
                          "relations": [{"source": "l'agent Lina", "relation": "utilise",
                                         "target": "Hermes"}]})
    out = extract_session(store, "s1", _turns(), llm=llm, graph=graph)
    assert out["added"] == 1 and len(out["entities"]) == 3
    lina = graph.find("lina")[0]
    assert lina["type"] == "person" and lina["sources"] == ["turn:s1:0", "turn:s1:1"]
    extract_session(store, "s2", _turns("s2"), llm=llm, graph=graph)
    # L'alias renvoie à la même entité, dont le type n'est pas écrasé par « other ».
    assert len(graph.find("Lina")) == 1 and graph.find("lina")[0]["type"] == "person"
    assert "Lina (person)" in llm.calls[1]
    assert graph.stats() == {"entities": 4, "relations": 3}


def test_owners_are_kept_apart(tmp_path):
    db = tmp_path / "facts.db"
    store, graph = FactStore(db), EntityStore(db)
    llm = FakeLlm(GRAPH, GRAPH)
    extract_session(store, "s1", _turns(), llm=llm, graph=graph)
    extract_session(store, "g", _turns("g", GROUP), llm=llm, graph=graph)
    assert len(graph.find("Lina")) == 2


def test_forgetting_turns_removes_orphans(tmp_path):
    db = tmp_path / "facts.db"
    store, graph = FactStore(db), EntityStore(db)
    extract_session(store, "s1", _turns(), llm=FakeLlm(GRAPH), graph=graph)
    for turn in ("turn:s1:0", "turn:s1:1"):
        removed, _touched = graph.drop_source(turn)
    assert graph.stats() == {"entities": 0, "relations": 0} and len(removed) == 3


def test_no_graph_asked_when_disabled(tmp_path):
    llm = FakeLlm(GRAPH)
    extract_session(FactStore(tmp_path / "f.db"), "s1", _turns(), llm=llm)
    assert "KNOWN ENTITIES" not in llm.calls[0]


def test_export_import_round_trip(tmp_path):
    src = tmp_path / "a"
    store, graph = FactStore(src / "facts.db"), EntityStore(src / "facts.db")
    extract_session(store, "s1", _turns(), llm=FakeLlm(GRAPH), graph=graph)
    lines = list(governance.export_lines(src))
    assert sum('"record": "entity"' in line for line in lines) == 3
    counts = governance.import_lines(tmp_path / "b", lines)
    assert counts["entities"] == 5
    assert EntityStore(tmp_path / "b" / "facts.db").stats() == graph.stats()


@pytest.fixture
def provider(tmp_path, plugin):
    (tmp_path / "whoosh-memory").mkdir()
    (tmp_path / "whoosh-memory" / "config.json").write_text(json.dumps(
        {"facts_extraction": True, "entities_extraction": True}))
    p = plugin.WhooshMemoryProvider()
    p.initialize("s1", hermes_home=str(tmp_path), platform="cli")
    p._facts_llm = FakeLlm(GRAPH)
    yield p
    p.shutdown()


def _call(p, tool, **args):
    return json.loads(p.handle_tool_call(tool, args))


def test_provider_indexes_entities_and_tool_shows_them(provider):
    for i in range(2):
        provider.sync_turn(f"question {i} sur Lina", f"réponse {i}")
    provider._flush()
    provider.on_session_end([])
    provider._flush()
    assert "whoosh_entities" in {t["name"] for t in provider.get_tool_schemas()}
    listed = _call(provider, "whoosh_entities", action="list", type="person")
    assert [e["name"] for e in listed["entities"]] == ["Lina"]
    shown = _call(provider, "whoosh_entities", action="show", name="l'agent lina")
    assert "Lina travaille sur whoosh-ng" in shown["relations"]
    assert shown["facts"] and "whoosh-ng" in shown["facts"][0]["text"]
    hits = _call(provider, "whoosh_search", query="Lina travaille whoosh-ng")["results"]
    assert any(h["doc_id"].startswith("entity:") for h in hits)
    # Oublier la conversation retire entités et relations de la base et de l'index.
    _call(provider, "whoosh_forget", path="session:s1")
    assert _call(provider, "whoosh_entities", action="list")["count"] == 0
    hits = _call(provider, "whoosh_search", query="Lina whoosh-ng Python")["results"]
    assert not any(h["doc_id"].startswith("entity:") for h in hits)


def test_tool_delete_refreshes_neighbours(provider):
    for i in range(2):
        provider.sync_turn(f"question {i}", f"réponse {i}")
    provider._flush()
    provider.on_session_end([])
    provider._flush()
    python = _call(provider, "whoosh_entities", action="list", query="python")["entities"][0]
    assert _call(provider, "whoosh_entities", action="delete", id=python["id"])["ok"]
    shown = _call(provider, "whoosh_entities", action="show", name="whoosh-ng")
    assert shown["relations"] == ["Lina travaille sur whoosh-ng"]


def test_path_between_entities_and_graph(tmp_path):
    from whoosh_memory.entities import graph, path_between

    db = tmp_path / "facts.db"
    store, g = FactStore(db), EntityStore(db)
    extract_session(store, "s1", _turns(), llm=FakeLlm(GRAPH), graph=g)
    lina, python = g.find("lina")[0], g.find("python")[0]
    assert path_between(g, lina["id"], python["id"]) == [
        "Lina travaille sur whoosh-ng", "whoosh-ng dépend de Python"]
    assert path_between(g, lina["id"], python["id"], max_depth=1) is None
    assert path_between(g, lina["id"], python["id"], visible=lambda m: False) is None
    view = graph(g)
    assert len(view["nodes"]) == 3 and len(view["edges"]) == 2


def test_tool_path(provider):
    for i in range(2):
        provider.sync_turn(f"question {i}", f"réponse {i}")
    provider._flush()
    provider.on_session_end([])
    provider._flush()
    out = _call(provider, "whoosh_entities", action="path", name="Lina", to="python")
    assert out["path"] == ["Lina travaille sur whoosh-ng", "whoosh-ng dépend de Python"]
    assert "error" in _call(provider, "whoosh_entities", action="path", name="Lina", to="Bob")
