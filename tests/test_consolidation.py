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


# -- rangement annulable --------------------------------------------------------------


def _pair(store):
    a = _add(store, "La migration vers PostgreSQL est prévue pour mars.", "migration")
    b = _add(store, "La migration vers PostgreSQL est terminée depuis avril.", "état")
    _add(store, "Le projet whoosh-ng publie sur PyPI.", "publication")
    return a, b


def _llm_for(a, b):
    return FakeLlm(lambda text: {
        "merge": [], "supersede": [{"old": a["id"], "new": b["id"]}], "contradictions": [],
        "summary": "Résumé du projet whoosh-ng avec sa migration terminée vers PostgreSQL."})


def test_applied_tidying_is_journaled_and_undone(tmp_path):
    store = FactStore(tmp_path / "f.db")
    a, b = _pair(store)
    before_sources = store.get(b["id"])["sources"]
    store.upsert({"text": "x", "kind": "fact", "subject": "projet whoosh-ng",
                  "attribute": "z", "certainty": "stated"}, sources=["t9"], meta=dict(ME))
    report = consolidation.consolidate(store, llm=_llm_for(a, b))
    assert report["superseded"] == [(a["id"], b["id"])] and report["batch"]
    assert store.get(a["id"])["status"] == "superseded" and store.summaries()
    done = consolidation.undo(store, report["batch"])
    assert done["undone"] >= 2 and done["skipped"] == 0
    assert store.get(a["id"])["status"] == "active" and store.get(a["id"])["superseded_by"] in (
        "", None)
    assert store.get(b["id"])["sources"] == before_sources
    assert store.summaries() == []
    # Une seconde annulation ne change plus rien.
    assert consolidation.undo(store, report["batch"])["undone"] == 0
    assert store.journal_batches()[0]["undone"] == store.journal_batches()[0]["ops"]


def test_undo_skips_a_fact_that_changed_since(tmp_path):
    store = FactStore(tmp_path / "f.db")
    a, b = _pair(store)
    report = consolidation.consolidate(store, llm=None, use_llm=False)
    a2 = _add(store, "La migration vers PostgreSQL est prévue pour mars prochain.", "migr2")
    report = consolidation.consolidate(store, llm=_llm_for(a2, b))
    store.retract(a2["id"])  # retiré à la main depuis : l'annulation n'y touche plus
    done = consolidation.undo(store, report["batch"])
    assert store.get(a2["id"])["status"] == "retracted" and done["skipped"] >= 1


def test_max_ops_caps_a_pass_and_the_rest_waits(tmp_path):
    store = FactStore(tmp_path / "f.db")
    for i in range(3):
        _add(store, f"Le serveur numéro{i} tourne sous Debian stable avec Docker.", f"srv{i}",
             subject=f"serveur {i}", sources=(f"t{i}",))
        _add(store, f"Le serveur numéro{i} tourne sous Debian stable avec Docker aussi.",
             f"srv{i}b", subject=f"serveur {i}", sources=(f"u{i}",))
    first = consolidation.consolidate(store, use_llm=False, max_ops=2)
    assert len(first["deduped"]) == 2 and first["deferred"] >= 1
    second = consolidation.consolidate(store, use_llm=False, max_ops=2)
    assert len(second["deduped"]) == 1
    assert len(store.active()) == 3


def test_plan_mode_changes_nothing_until_applied(tmp_path):
    store = FactStore(tmp_path / "f.db")
    a, b = _pair(store)
    llm = _llm_for(a, b)
    plan = consolidation.consolidate(store, llm=llm, mode="plan")
    assert plan["planned"] >= 1 and store.get(a["id"])["status"] == "active"
    assert store.summaries() == [] and store.journal_batches() == []
    calls = len(llm.calls)
    again = consolidation.consolidate(store, llm=llm, mode="plan")
    assert again["pending"] and len(llm.calls) == calls  # pas de nouvel appel au modèle
    report = consolidation.apply_plan(store)
    assert report["applied"] >= 1 and report["removed"] == [a["id"]]
    assert store.get(a["id"])["status"] == "superseded"
    assert consolidation.pending_plan(store) is None
    assert store.journal_batches()[0]["batch"] == report["batch"]
    undone = consolidation.undo(store, report["batch"])
    assert undone["skipped"] == 0 and store.get(a["id"])["status"] == "active"


def test_plan_is_rechecked_and_can_be_discarded(tmp_path):
    store = FactStore(tmp_path / "f.db")
    a, b = _pair(store)
    consolidation.consolidate(store, llm=_llm_for(a, b), mode="plan")
    store.retract(a["id"])  # le fait n'existe plus quand on applique
    report = consolidation.apply_plan(store)
    assert report["removed"] == [] and report["skipped"] >= 1
    c = _add(store, "La migration vers PostgreSQL est terminée depuis avril dernier.", "etat2")
    consolidation.consolidate(store, llm=_llm_for(b, c), mode="plan")
    assert consolidation.pending_plan(store) is not None
    assert consolidation.discard_plan(store) is True
    assert consolidation.pending_plan(store) is None and consolidation.discard_plan(store) is False


def test_provider_plan_mode_syncs_the_index_on_apply_and_undo(tmp_path, plugin):
    (tmp_path / "whoosh-memory").mkdir()
    (tmp_path / "whoosh-memory" / "config.json").write_text(json.dumps(
        {"facts_extraction": True, "facts_consolidation": True, "consolidation_mode": "plan"}))
    p = plugin.WhooshMemoryProvider()
    p.initialize("s", hermes_home=str(tmp_path), platform="cli")
    try:
        store = p._facts
        a, b = _pair(store)
        _add(store, "Le projet whoosh-ng est sous licence MIT.", "licence")
        p._consolidation_llm = _llm_for(a, b)
        assert p._maybe_consolidate(force=True)["mode"] == "plan"
        assert store.get(a["id"])["status"] == "active"
        view = p.consolidation_overview()
        assert view["plan"] and not view["batches"]
        applied = p.apply_consolidation_plan()
        assert applied["removed"] == [a["id"]]
        batch = p.consolidation_overview()["batches"][0]["batch"]
        assert p.undo_consolidation(batch)["undone"] >= 1
        assert store.get(a["id"])["status"] == "active"
    finally:
        p.shutdown()
