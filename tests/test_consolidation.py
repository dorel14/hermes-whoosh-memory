"""Consolidation des faits (étape 4) avec un modèle auxiliaire simulé."""

from __future__ import annotations

import json

import pytest

from whoosh_memory import consolidation
from whoosh_memory.facts import FactStore

pytest.importorskip("agent.memory_provider")

ME = {"scope": "cli:s", "author_id": "42"}


def _add(store, text, attribute, subject="projet whoosh-ng", meta=ME, sources=("t1",)):
    return store.upsert({"text": text, "kind": "fact", "subject": subject,
                         "attribute": attribute, "certainty": "stated"},
                        sources=list(sources), meta=dict(meta))["fact"]


def test_obvious_duplicates_are_merged_without_a_model(tmp_path):
    store = FactStore(tmp_path / "f.db")
    a = _add(store, "Le projet whoosh-ng utilise PostgreSQL comme base.", "base de données",
             sources=("t1",))
    b = _add(store, "Le projet whoosh-ng utilise PostgreSQL comme base de données.", "sgbd",
             sources=("t2",))
    _add(store, "Le projet whoosh-ng publie sur PyPI.", "publication")
    merged = consolidation.dedupe(store)
    assert len(merged) == 1
    kept = store.get(merged[0][1])
    assert set(kept["sources"]) == {"t1", "t2"} and store.get(merged[0][0])["status"] == \
        "superseded"
    assert {a["id"], b["id"]} == {merged[0][0], merged[0][1]}


def test_other_owner_is_never_merged(tmp_path):
    store = FactStore(tmp_path / "f.db")
    _add(store, "Le projet whoosh-ng utilise PostgreSQL comme base.", "base")
    _add(store, "Le projet whoosh-ng utilise PostgreSQL comme base.", "base",
         meta={"scope": "agent:main:telegram:group:-1", "chat_type": "group", "chat_id": "-1"})
    assert consolidation.dedupe(store) == []


class FakeLlm:
    def __init__(self, make):
        self.make = make
        self.calls = []

    def __call__(self, instructions, text):
        self.calls.append(text)
        return self.make(text), "fake"


def test_model_merges_supersedes_flags_and_summarizes(tmp_path):
    store = FactStore(tmp_path / "f.db")
    old = _add(store, "La migration vers PostgreSQL est prévue pour mars.", "migration")
    new = _add(store, "La migration vers PostgreSQL est terminée depuis avril.", "état migration")
    x = _add(store, "La documentation est en français.", "langue doc")
    y = _add(store, "La documentation est uniquement en anglais.", "langue documentation")
    llm = FakeLlm(lambda text: {
        "merge": [], "supersede": [{"old": old["id"], "new": new["id"]},
                                   {"old": "fact:inconnu", "new": new["id"]}],
        "contradictions": [{"ids": [x["id"], y["id"]], "note": "langue de la doc incertaine"}],
        "summary": "whoosh-ng a migré vers PostgreSQL ; la langue de la doc est à vérifier."})
    report = consolidation.consolidate(store, llm=llm)
    assert report["superseded"] == [(old["id"], new["id"])] and report["contradictions"] == 1
    assert store.get(x["id"])["review"] == "langue de la doc incertaine"
    summary = store.summaries()[0]
    assert summary["subject"] == "projet whoosh-ng" and old["id"] not in summary["sources"]
    assert not consolidation.due(store, 24) and consolidation.due(store, 0.0) is False
    # Un fait retiré supprime le résumé qui le citait.
    store.retract(new["id"])
    assert store.summaries() == [] and store.pop_dropped_summaries() == [summary["id"]]


def test_model_failure_keeps_everything(tmp_path):
    store = FactStore(tmp_path / "f.db")
    _add(store, "Fait un sur le projet.", "a")
    _add(store, "Fait deux sur le projet.", "b")

    def broken(instructions, text):
        raise TimeoutError("lent")

    report = consolidation.review_groups(store, llm=broken)
    assert "TimeoutError" in report["error"] and len(store.active()) == 2


@pytest.fixture
def provider(tmp_path, plugin):
    (tmp_path / "whoosh-memory").mkdir()
    (tmp_path / "whoosh-memory" / "config.json").write_text(json.dumps(
        {"facts_extraction": True, "facts_consolidation": True}))
    p = plugin.WhooshMemoryProvider()
    p.initialize("s", hermes_home=str(tmp_path), platform="cli")
    yield p
    p.shutdown()


def test_provider_indexes_summary_and_drops_superseded(provider):
    store = provider._facts
    a = _add(store, "La migration vers PostgreSQL est prévue pour mars.", "migration")
    b = _add(store, "La migration vers PostgreSQL est terminée depuis avril.", "état")
    _add(store, "Le projet whoosh-ng publie sur PyPI.", "publication")
    _add(store, "Le projet whoosh-ng est sous licence MIT.", "licence")
    provider._consolidation_llm = FakeLlm(lambda text: {
        "merge": [], "supersede": [{"old": a["id"], "new": b["id"]}], "contradictions": [],
        "summary": "Le projet whoosh-ng a terminé sa migration vers PostgreSQL et publie sur "
                   "PyPI."})
    report = provider._maybe_consolidate(force=True)
    assert report["superseded"] == [(a["id"], b["id"])]
    hits = json.loads(provider.handle_tool_call(
        "whoosh_search", {"query": "migration PostgreSQL PyPI"}))["results"]
    assert hits[0]["doc_id"].startswith("summary:")
    assert a["id"] not in {h["doc_id"] for h in hits}
