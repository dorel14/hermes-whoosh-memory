"""Réécriture des messages longs pour le rappel (helper Hermes memory_query_rewrite)."""

from __future__ import annotations

import json
import sys
import types

import pytest

pytest.importorskip("agent.memory_provider")

LONG = ("Voici le log complet de la sauvegarde de cette nuit, peux-tu regarder ? " + "x " * 200 +
        " rsync error code 23")


@pytest.fixture
def provider(tmp_path, plugin, monkeypatch):
    calls = []
    mod = types.ModuleType("plugins.memory.query_rewrite")

    def rewrite(message):
        calls.append(message)
        return "Quel problème de sauvegarde rsync du NAS a déjà été vu ?"

    mod.rewrite_memory_query = rewrite
    monkeypatch.setitem(sys.modules, "plugins", types.ModuleType("plugins"))
    monkeypatch.setitem(sys.modules, "plugins.memory", types.ModuleType("plugins.memory"))
    monkeypatch.setitem(sys.modules, "plugins.memory.query_rewrite", mod)
    (tmp_path / "whoosh-memory").mkdir()
    (tmp_path / "whoosh-memory" / "config.json").write_text(json.dumps({"query_rewrite": True}))
    p = plugin.WhooshMemoryProvider()
    p.initialize("s1", hermes_home=str(tmp_path), platform="cli")
    p.calls = calls
    yield p
    p.shutdown()


def test_long_message_is_rewritten_once_short_one_is_not(provider):
    provider.handle_tool_call("whoosh_add", {"content": "La sauvegarde rsync du NAS échoue avec "
                                             "le code 23 quand le disque USB est absent."})
    provider._flush()
    block = provider.prefetch(LONG, session_id="s1")
    assert "code 23" in block and len(provider.calls) == 1
    provider.prefetch(LONG, session_id="s1")
    assert len(provider.calls) == 1  # en cache
    provider.prefetch("sauvegarde rsync ?", session_id="s1")
    assert len(provider.calls) == 1


def test_failure_falls_back_to_the_message(provider, monkeypatch):
    import plugins.memory.query_rewrite as qr

    monkeypatch.setattr(qr, "rewrite_memory_query", lambda m: "")
    assert provider._recall_query(LONG + " autre") == LONG + " autre"
