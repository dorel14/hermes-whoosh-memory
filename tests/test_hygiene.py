"""Petits gains (veille de décembre 2026) : secrets masqués, dates relatives, confiance."""

from __future__ import annotations

import json
from datetime import date

import pytest

from whoosh_memory.collections import Collections
from whoosh_memory.feedback import FeedbackStore
from whoosh_memory.relative_dates import period_from_query
from whoosh_memory.secrets_mask import MASK, mask_secrets


def test_mask_secrets_common_shapes():
    text = (
        "clé openai sk-proj-abcdefghijklmnopqrstuvwxyz123456\n"
        "AWS AKIAABCDEFGHIJKLMNOP\n"
        "GITHUB_TOKEN=ghp_abcdefghijklmnopqrstuvwxyz0123456789\n"
        "password: Sup3rS3cret!\n"
        "db = postgres://david:motdepasse@localhost/base\n"
        "-----BEGIN OPENSSH PRIVATE KEY-----\nabc\n-----END OPENSSH PRIVATE KEY-----\n"
        "Authorization: Bearer abcdefghijklmnopqrstuvwxyz0123\n"
        "le mot passe-partout reste, comme token de présence."
    )
    out, n = mask_secrets(text)
    for secret in ("sk-proj-", "AKIAABCD", "ghp_", "Sup3rS3cret", "motdepasse", "OPENSSH",
                   "Bearer abc"):
        assert secret not in out, secret
    assert n >= 7 and out.count(MASK) >= 7
    assert "passe-partout" in out and "token de présence" in out


def test_collection_documents_are_masked(tmp_path):
    root = tmp_path / "docs"
    root.mkdir()
    (root / "notes.md").write_text("Serveur : clé API_KEY=abcd1234efgh5678 pour le NAS.",
                                   encoding="utf-8")
    colls = Collections(tmp_path / "store", allowed_roots=[tmp_path])
    colls.create("docs", description="Docs", paths=[str(root)])
    stats = colls.scan("docs")
    assert stats["secrets_masked"] == 1
    hit = colls.search("serveur NAS", names=["docs"])[0]
    assert "abcd1234" not in hit["snippet"] and MASK in hit["snippet"]
    off = Collections(tmp_path / "store2", allowed_roots=[tmp_path], redact_secrets=False)
    off.create("docs", description="Docs", paths=[str(root)])
    off.scan("docs")
    assert "abcd1234" in off.search("serveur NAS", names=["docs"])[0]["snippet"]


TODAY = date(2026, 12, 22)  # mardi


def _days(span):
    from datetime import datetime
    return [datetime.fromtimestamp(t).date() for t in span]


@pytest.mark.parametrize("query,expected", [
    ("qu'ai-je dit hier ?", (date(2026, 12, 21), date(2026, 12, 21))),
    ("réunion de la semaine dernière", (date(2026, 12, 14), date(2026, 12, 20))),
    ("what did I do last week", (date(2026, 12, 14), date(2026, 12, 20))),
    ("ce mois-ci", (date(2026, 12, 1), date(2026, 12, 22))),
    ("le mois dernier", (date(2026, 11, 1), date(2026, 11, 30))),
    ("il y a 3 jours", (date(2026, 12, 18), date(2026, 12, 20))),
    ("two weeks ago", (date(2026, 12, 6), date(2026, 12, 10))),
])
def test_period_from_query(query, expected):
    assert tuple(_days(period_from_query(query, TODAY))) == expected


def test_no_period_without_date_words():
    assert period_from_query("le serveur proxmox", TODAY) is None


def test_feedback_store(tmp_path):
    store = FeedbackStore(tmp_path / "feedback.json")
    assert store.weight("a") == 1.0
    assert store.record("a", "helpful")["weight"] == 1.05
    assert store.record("b", "outdated")["weight"] == 0.75
    with pytest.raises(ValueError):
        store.record("a", "bof")

    class Hit:
        def __init__(self, doc_id, score):
            self.doc_id, self.score = doc_id, score

    ranked = store.apply([Hit("b", 1.0), Hit("a", 0.9)])
    assert [h.doc_id for h in ranked] == ["a", "b"]
    assert json.loads((tmp_path / "feedback.json").read_text())["a"]["votes"] == {"helpful": 1}


def test_provider_dates_and_feedback(tmp_path, plugin):
    import time as _time

    from whoosh_memory.tools import whoosh_add

    p = plugin.WhooshMemoryProvider()
    p.initialize("s", hermes_home=str(tmp_path), platform="cli")
    idx = p._index_dir
    p._flush()
    now = int(_time.time())
    for doc_id, text, age in (("old", "sauvegarde proxmox ancienne", 40),
                              ("new", "sauvegarde proxmox hier soir", 1),
                              ("x1", "recette de crêpes", 3), ("x2", "jardin et tomates", 5)):
        with p._index_lock:  # le thread d'écriture du fournisseur peut écrire en même temps
            whoosh_add(idx, id=doc_id, path=f"explicit:{doc_id}", title="note", content=text,
                       meta={"platform": "cli", "created_at": now - age * 86400})
    out = json.loads(p.handle_tool_call("whoosh_search", {"query": "sauvegarde proxmox d'hier"}))
    assert [r["doc_id"] for r in out["results"]] == ["new"] and "period" in out
    out = json.loads(p.handle_tool_call("whoosh_search", {"query": "sauvegarde proxmox"}))
    assert {r["doc_id"] for r in out["results"]} == {"old", "new"}
    first = out["results"][0]["doc_id"]
    other = ({"old", "new"} - {first}).pop()
    fb = json.loads(p.handle_tool_call("whoosh_feedback", {"id": first, "verdict": "outdated"}))
    assert fb["weight"] == 0.75
    out = json.loads(p.handle_tool_call("whoosh_search", {"query": "sauvegarde proxmox"}))
    assert out["results"][0]["doc_id"] == other
    bad = json.loads(p.handle_tool_call("whoosh_feedback", {"id": "x", "verdict": "bof"}))
    assert "error" in bad
    p.shutdown()
