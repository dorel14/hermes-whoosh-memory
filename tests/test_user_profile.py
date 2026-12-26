"""Profil de l'utilisateur en tête du rappel."""

from __future__ import annotations

import json

import pytest

from whoosh_memory import profile
from whoosh_memory.facts import FactStore

pytest.importorskip("agent.memory_provider")

ME = {"author_id": "42", "user_id": "42", "scope": "telegram:dm:42"}


def _fact(store, text, kind, attribute, *, subject="user", meta=ME, certainty="stated"):
    return store.upsert({"text": text, "kind": kind, "subject": subject, "attribute": attribute,
                         "certainty": certainty}, sources=["t1"], meta=dict(meta))["fact"]


def test_profile_orders_by_kind_and_respects_budget_and_owner(tmp_path):
    store = FactStore(tmp_path / "f.db")
    _fact(store, "David habite en Normandie.", "fact", "lieu")
    _fact(store, "David ne veut pas de notifications le soir.", "constraint", "notifications")
    _fact(store, "David préfère les réponses en français.", "preference", "langue")
    _fact(store, "Bob aime le jazz.", "preference", "musique", meta={"author_id": "7"})
    _fact(store, "Le projet utilise Python.", "fact", "langage", subject="projet x")
    out = profile.build(store, ME, max_chars=500)
    lines = out["text"].splitlines()[1:]
    assert lines[0].endswith("notifications le soir.") and "français" in lines[1]
    assert "jazz" not in out["text"] and "Python" not in out["text"] and len(out["ids"]) == 3
    assert len(profile.build(store, ME, max_chars=120)["ids"]) == 1
    group = {"chat_type": "group", "scope": "g", "author_id": "42"}
    assert profile.build(store, group)["text"] == ""


def test_consolidated_user_summary_is_preferred(tmp_path):
    from whoosh_memory.consolidation import summary_id

    store = FactStore(tmp_path / "f.db")
    _fact(store, "David habite en Normandie.", "fact", "lieu")
    store.put_summary(summary_id("who:42", "user"), "user", "David, consultant ERP en Normandie.",
                      [], {})
    out = profile.build(store, ME)
    assert "consultant ERP" in out["text"] and out["ids"][0].startswith("summary:")


@pytest.fixture
def provider(tmp_path, plugin):
    (tmp_path / "whoosh-memory").mkdir()
    (tmp_path / "whoosh-memory" / "config.json").write_text(json.dumps({"facts_extraction": True}))
    p = plugin.WhooshMemoryProvider()
    p.initialize("s1", hermes_home=str(tmp_path), platform="telegram", user_id="42",
                 chat_type="dm", chat_id="42")
    yield p
    p.shutdown()


def test_profile_is_injected_in_private_and_not_duplicated(provider):
    _fact(provider._facts, "David préfère les réponses courtes en français.", "preference",
          "style", meta=provider._meta())
    block = provider.prefetch("quelle météo demain à Caen pour la randonnée ?")
    assert block.startswith(profile.HEADER) and "réponses courtes" in block
    assert block.count("réponses courtes") == 1
    provider._config["recall_mode"] = "unified"
    block = provider.prefetch("quelle météo demain à Caen pour la randonnée ?")
    assert block.startswith(profile.HEADER) and block.count("réponses courtes") == 1
    provider._config["user_profile"] = False
    assert "réponses courtes" not in provider.prefetch("quelle météo demain à Caen ?")
