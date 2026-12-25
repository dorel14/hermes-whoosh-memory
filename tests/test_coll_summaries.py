"""Résumé court des documents des collections (option collection_summaries)."""

from __future__ import annotations

import json

import pytest

pytest.importorskip("agent.memory_provider")


@pytest.fixture
def provider(tmp_path, plugin):
    docs = tmp_path / "docs"
    docs.mkdir()
    (docs / "nas.md").write_text("# NAS\nProcédure de sauvegarde du NAS Synology vers le disque "
                                 "USB, chaque dimanche à 3 h, avec rsync.", encoding="utf-8")
    (docs / "wifi.md").write_text("# Wi-Fi\nLe routeur Xiaomi AX1800 diffuse deux réseaux.",
                                  encoding="utf-8")
    (tmp_path / "whoosh-memory").mkdir()
    (tmp_path / "whoosh-memory" / "config.json").write_text(json.dumps(
        {"collection_summaries": True, "collection_summaries_per_run": 1}))
    p = plugin.WhooshMemoryProvider()
    p.initialize("s1", hermes_home=str(tmp_path), platform="cli")
    calls = []

    def llm(instructions, text):
        calls.append(text)
        return {"summary": "Résumé : " + text.split("\n", 1)[0][7:]}, "fake"

    p._summaries_llm = llm
    p.calls = calls
    p.docs = docs
    yield p
    p.shutdown()


def _call(p, tool, **a):
    return json.loads(p.handle_tool_call(tool, a))


def test_summaries_are_built_in_background_and_used(provider):
    assert "error" not in _call(provider, "whoosh_collections", action="create", name="maison",
                                description="Docs de la maison", paths=[str(provider.docs)],
                                recall=True)
    _call(provider, "whoosh_collections", action="index", name="maison")
    provider._flush()
    for _ in range(3):  # un document par passage
        provider._schedule_summaries("maison")
        provider._flush()
    assert len(provider.calls) == 2
    provider._schedule_summaries("maison")
    provider._flush()
    assert len(provider.calls) == 2  # rien de nouveau
    hits = _call(provider, "whoosh_collection_search", query="sauvegarde NAS")["results"]
    assert hits[0]["summary"] == "Résumé : nas.md"
    block = provider.prefetch("comment marche la sauvegarde du NAS ?", session_id="s1")
    assert "Résumé : nas.md" in block


def test_secrets_are_masked_before_the_model(provider):
    secret = "api_key=sk-ABCDEFGHIJKLMNOPQRSTUV123456"
    (provider.docs / "nas.md").write_text(f"# NAS\nmot de passe : {secret}", encoding="utf-8")
    _call(provider, "whoosh_collections", action="create", name="maison",
          description="Docs", paths=[str(provider.docs)])
    provider._flush()
    for _ in range(3):
        provider._schedule_summaries("maison")
        provider._flush()
    assert provider.calls and not any("sk-ABCDEFGHIJ" in c for c in provider.calls)


def test_off_by_default(tmp_path, plugin):
    p = plugin.WhooshMemoryProvider()
    p.initialize("s", hermes_home=str(tmp_path), platform="cli")
    try:
        assert p._summaries_of("x") == {}
    finally:
        p.shutdown()
