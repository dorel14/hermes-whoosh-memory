"""Oubli par non-usage : poids, archivage, restauration, protections."""

from __future__ import annotations

import time
from types import SimpleNamespace

import pytest

from whoosh_memory.usage import UsageStore, candidates, decay_factor, idle_days

pytest.importorskip("agent.memory_provider")

DAY = 86400


@pytest.fixture
def provider(tmp_path, plugin):
    (tmp_path / "whoosh-memory").mkdir()
    p = plugin.WhooshMemoryProvider()
    p.initialize("s1", hermes_home=str(tmp_path), platform="cli")
    yield p
    p.shutdown()


def test_decay_factor_is_flat_then_linear_with_a_floor():
    assert decay_factor(10, 90, 180) == 1.0
    assert decay_factor(90, 90, 180) == 1.0
    assert 0.3 < decay_factor(135, 90, 180) < 1.0
    assert decay_factor(180, 90, 180) == pytest.approx(0.3)
    assert decay_factor(900, 90, 180) == pytest.approx(0.3)


def test_usage_store_roundtrip_archive_restore_forget(tmp_path):
    store = UsageStore(tmp_path / "usage.json")
    now = time.time()
    store.note_recalled(["turn:s:a", "turn:s:b"], now - 5 * DAY)
    store.note_used("turn:s:a", now - 2 * DAY)
    assert store.counts("turn:s:a") == (1, 1)
    assert store.archive(["turn:s:a"]) == 1
    assert UsageStore(tmp_path / "usage.json").archived() == {"turn:s:a"}
    assert store.restore(["turn:s:a"]) == 1
    assert store.archived() == set()
    assert idle_days("turn:s:a", None, store, time.time()) < 1  # le délai repart de zéro
    store.forget("turn:s:b")
    assert store.counts("turn:s:b") == (0, 0)


def test_candidates_skip_protected_and_recently_used(tmp_path):
    store = UsageStore(tmp_path / "usage.json")
    now = time.time()
    old = {"created_at": now - 400 * DAY}
    docs = [
        {"doc_id": "turn:s:old", "meta": old, "content": "vieux", "type": "session_turn"},
        {"doc_id": "turn:s:pin", "meta": old, "content": "épinglé", "type": "session_turn"},
        {"doc_id": "turn:s:used", "meta": old, "content": "servi", "type": "session_turn"},
        {"doc_id": "fact:1", "meta": old, "content": "fait", "type": "fact"},
        {"doc_id": "turn:s:new", "meta": {"created_at": now - DAY}, "content": "neuf",
         "type": "session_turn"},
    ]
    store.note_used("turn:s:used", now - 3 * DAY)
    found = candidates(docs, store, archive_days=180, protected={"turn:s:pin"}, now=now)
    assert [c["id"] for c in found] == ["turn:s:old"]


def test_unused_memory_weighs_less_only_when_enabled(provider):
    now = time.time()

    def hits():
        return [
            SimpleNamespace(doc_id="turn:s:old", path="x", score=1.0,
                            meta={"created_at": now - 150 * DAY}, coverage=1.0,
                            vector_score=None, source="bm25"),
            SimpleNamespace(doc_id="turn:s:fresh", path="y", score=0.9,
                            meta={"created_at": now - DAY}, coverage=1.0,
                            vector_score=None, source="bm25"),
        ]

    provider._config["recency_boost"] = 0
    assert [h.doc_id for h in provider._adjust(hits(), 1.0)] == ["turn:s:old", "turn:s:fresh"]
    provider._config["usage_decay"] = True
    assert [h.doc_id for h in provider._adjust(hits(), 1.0)] == ["turn:s:fresh", "turn:s:old"]
    assert "unused" in provider._last_why["turn:s:old"]
    provider._usage.note_used("turn:s:old")  # servi : plus d'oubli
    assert [h.doc_id for h in provider._adjust(hits(), 1.0)] == ["turn:s:old", "turn:s:fresh"]


def test_archived_memory_leaves_ranking_and_returns_when_restored(provider):
    hit = SimpleNamespace(doc_id="turn:s:x", path="x", score=1.0, meta={}, coverage=1.0,
                          vector_score=None, source="bm25")
    assert provider._adjust([hit], 1.0)
    provider._usage.archive(["turn:s:x"])
    assert provider._adjust([hit], 1.0) == []
    provider._usage.restore(["turn:s:x"])
    assert provider._adjust([hit], 1.0)


def test_auto_mode_archives_only_candidates(provider):
    from whoosh_memory.tools import whoosh_add

    index = str(provider._index_dir)
    provider._flush()  # les tâches de démarrage touchent l'index : on les attend
    with provider._index_lock:
        whoosh_add(index, path="session:s9", id="turn:s9:aa", title="t",
                   content="vieille question", type="session_turn",
                   meta={"created_at": time.time() - 400 * DAY})
        whoosh_add(index, path="session:s9", id="turn:s9:bb", title="t",
                   content="question récente", type="session_turn",
                   meta={"created_at": time.time()})
    provider._config.update(usage_decay=True, usage_archive_mode="propose")
    assert provider.apply_forgetting() == 0
    found = provider.forgetting_candidates()
    assert [c["id"] for c in found["candidates"]] == ["turn:s9:aa"]
    provider._config["usage_archive_mode"] = "auto"
    assert provider.apply_forgetting() == 1
    assert provider._usage.archived() == {"turn:s9:aa"}
