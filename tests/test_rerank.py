"""Reclassement par cross-encoder (réglage rerank_model)."""

from __future__ import annotations

import importlib
import json

import pytest

pytest.importorskip("agent.memory_provider")


class FakeReranker:
    def __init__(self):
        self.calls = 0

    def score(self, query, documents):
        self.calls += 1
        return [1.0 if "voiture" in d else 0.0 for d in documents]


@pytest.fixture
def provider(tmp_path, plugin):
    (tmp_path / "whoosh-memory").mkdir()
    (tmp_path / "whoosh-memory" / "config.json").write_text(json.dumps({"rerank_model": "fake"}))
    mod = importlib.import_module(plugin.__name__ + ".whoosh_memory.rerank")
    fake = FakeReranker()
    mod._MODELS["fake"] = fake
    p = plugin.WhooshMemoryProvider()
    p.initialize("s1", hermes_home=str(tmp_path), platform="cli")
    p.fake = fake
    yield p
    p.shutdown()
    mod._MODELS.pop("fake", None)


def _search(p, **a):
    return json.loads(p.handle_tool_call("whoosh_search", a))["results"]


def test_search_is_reordered_by_the_reranker(provider):
    for text in ("Le garage du centre a des horaires réduits.",
                 "Le garage a réparé la voiture hier.",
                 "Le garage vend aussi des vélos."):
        provider.handle_tool_call("whoosh_add", {"content": text})
    provider._flush()
    hits = _search(provider, query="garage", limit=2)
    assert len(hits) == 2 and "voiture" in hits[0]["snippet"] and hits[0]["rerank_score"] == 1.0
    assert provider.fake.calls == 1
    calls = provider.fake.calls
    provider.prefetch("garage horaires vélos voiture", session_id="autre")
    assert provider.fake.calls == calls  # rappel automatique : pas de reclassement par défaut


def test_errors_keep_original_order(provider, plugin):
    mod = importlib.import_module(plugin.__name__ + ".whoosh_memory.rerank")

    class Broken:
        def score(self, query, documents):
            raise RuntimeError("modèle introuvable")

    mod._MODELS["fake"] = Broken()
    provider.handle_tool_call("whoosh_add", {"content": "un garage"})
    provider.handle_tool_call("whoosh_add", {"content": "un autre garage"})
    provider._flush()
    assert len(_search(provider, query="garage")) == 2
