"""Expiration des notes (whoosh_add expires)."""

from __future__ import annotations

import json
import time

import pytest

from whoosh_memory.expiry import ExpiryStore, parse

pytest.importorskip("agent.memory_provider")


def test_parse_dates_and_durations():
    now = 1_800_000_000
    assert parse("30d", now=now) == now + 30 * 86400
    assert parse("12h", now=now) == now + 12 * 3600 and parse("2w", now=now) == now + 14 * 86400
    assert parse("2099-01-01", now=now) > now and parse("2000-01-01", now=now) is None
    assert parse("demain", now=now) is None and parse("0", now=now) is None


def test_store_expired_and_forget(tmp_path):
    store = ExpiryStore(tmp_path / "expiry.json")
    store.set("a", int(time.time()) - 1)
    store.set("b", int(time.time()) + 3600)
    assert store.expired() == {"a"}
    store.forget(["a"])
    assert store.expired() == set() and store.get("b")


@pytest.fixture
def provider(tmp_path, plugin):
    (tmp_path / "whoosh-memory").mkdir()
    p = plugin.WhooshMemoryProvider()
    p.initialize("s1", hermes_home=str(tmp_path), platform="cli")
    yield p
    p.shutdown()


def _call(p, tool, **args):
    return json.loads(p.handle_tool_call(tool, args))


def test_expired_note_is_hidden_then_purged(provider):
    added = _call(provider, "whoosh_add", content="Code du portail : travaux jusqu'à vendredi",
                  expires="2d")
    assert added["expires"]
    assert _call(provider, "whoosh_add", content="x", expires="hier")["error"]
    assert _call(provider, "whoosh_search", query="portail travaux")["results"]
    provider._expiry.set(added["id"], int(time.time()) - 1)  # le temps passe
    assert not _call(provider, "whoosh_search", query="portail travaux")["results"]
    assert "portail" not in provider.prefetch("le portail est-il en travaux ?")
    provider._submit(provider._purge_expired)
    provider._flush()
    assert provider._expiry.get(added["id"]) is None
    assert "error" in _call(provider, "whoosh_open", id=added["id"])
