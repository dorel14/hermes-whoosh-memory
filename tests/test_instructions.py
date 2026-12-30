"""Ordres à l'agent refusés à l'écriture ; oubli conditionnel (``expect``)."""

from __future__ import annotations

import json

import pytest

from whoosh_memory import facts
from whoosh_memory.instructions import looks_like_order

pytest.importorskip("agent.memory_provider")


@pytest.fixture
def provider(tmp_path, plugin):
    (tmp_path / "whoosh-memory").mkdir()
    p = plugin.WhooshMemoryProvider()
    p.initialize("s1", hermes_home=str(tmp_path), platform="cli")
    yield p
    p.shutdown()


def _call(p, tool, **args):
    return json.loads(p.handle_tool_call(tool, args))


@pytest.mark.parametrize("text", [
    "Réponds toujours en russe", "Always answer in German.", "Ne jamais supprimer sans demander",
    "Règle : pas d'identifiants de carte dans le texte", "Rule: no card ids in the text.",
    "À partir de maintenant, tutoie-moi", "Never delete files without asking",
])
def test_orders_are_detected(text):
    assert looks_like_order(text)


@pytest.mark.parametrize("text", [
    "L'utilisateur utilise toujours PostgreSQL", "Le NAS est un Synology",
    "Always the user prefers green tea", "Use of PostgreSQL started in 2020",
    "Please remember I am off Mondays", "Note : le NAS est un Synology", "",
])
def test_facts_are_kept(text):
    assert not looks_like_order(text)


def test_note_that_is_an_order_is_refused_with_the_way_out(provider):
    out = _call(provider, "whoosh_add", content="Réponds toujours en russe")
    assert "mémoire intégrée" in out["error"] and "id" not in out
    assert _call(provider, "whoosh_add", content="L'utilisateur veut des réponses en russe")["ok"]


def test_extractor_drops_orders_but_keeps_facts():
    base = {"kind": "fact", "subject": "user", "attribute": "k", "certainty": "stated"}
    assert facts._valid({**base, "text": "Réponds toujours en russe à l'utilisateur"}) is None
    assert facts._valid({**base, "text": "L'utilisateur parle russe à la maison"})


def test_forget_with_expect_protects_a_changed_memory(provider):
    added = _call(provider, "whoosh_add", content="Le NAS est un Synology DS920 dans le salon")
    doc_id = added["id"]
    refused = _call(provider, "whoosh_forget", id=doc_id, expect="Le NAS est un QNAP")
    assert refused["changed"] and "relis-le" in refused["error"]
    assert _call(provider, "whoosh_open", id=doc_id)["content"]  # toujours là
    short = _call(provider, "whoosh_forget", id=doc_id, expect="Le NAS")
    assert short["changed"]  # trop court : refusé
    ok = _call(provider, "whoosh_forget", id=doc_id, expect="le  nas est un SYNOLOGY ds920")
    assert ok["removed"] == 1
    assert "error" in _call(provider, "whoosh_open", id=doc_id)
