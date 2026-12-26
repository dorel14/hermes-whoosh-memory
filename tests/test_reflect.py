"""Synthèse sur plusieurs souvenirs (whoosh_reflect)."""

from __future__ import annotations

import json

import pytest

from whoosh_memory.reflect import excerpts, reflect

pytest.importorskip("agent.memory_provider")


def test_unknown_ids_are_dropped_and_empty_recall_answers_nothing():
    lines = [{"id": "fact:a", "text": "- [fact:a] Fait : le <b>NAS</b> est un DS920"}]
    assert excerpts(lines) == [{"id": "fact:a", "text": "Fait : le NAS est un DS920"}]
    out = reflect("quel NAS ?", lines, llm=lambda i, t: (
        {"answer": "Un DS920.", "used": ["fact:a", "fact:inventé"], "confidence": "high"}, "m"))
    assert out["answer"] == "Un DS920." and [s["id"] for s in out["sources"]] == ["fact:a"]
    assert reflect("x", [], llm=None)["confidence"] == "none"

    def broken(i, t):
        raise TimeoutError("lent")

    assert "TimeoutError" in reflect("q", lines, llm=broken)["error"]


@pytest.fixture
def provider(tmp_path, plugin):
    (tmp_path / "whoosh-memory").mkdir()
    (tmp_path / "whoosh-memory" / "config.json").write_text(json.dumps({"reflect_tool": True}))
    p = plugin.WhooshMemoryProvider()
    p.initialize("s1", hermes_home=str(tmp_path), platform="cli")
    yield p
    p.shutdown()


def test_tool_answers_from_visible_memories(provider):
    provider.handle_tool_call("whoosh_add", {"title": "NAS", "content": "En mars le NAS était un "
                                             "DS218, remplacé en juin par un DS920."})
    provider._flush()
    seen = {}

    def llm(instructions, text):
        seen["text"] = text
        ids = [line.split("]")[0][1:] for line in text.splitlines() if line.startswith("[")]
        return {"answer": "DS218 puis DS920.", "used": ids[:1], "confidence": "medium"}, "m"

    provider._reflect_llm = llm
    assert "whoosh_reflect" in {t["name"] for t in provider.get_tool_schemas()}
    out = json.loads(provider.handle_tool_call("whoosh_reflect",
                                               {"question": "Comment a changé le NAS ?"}))
    assert out["answer"] == "DS218 puis DS920." and out["sources"][0]["id"].startswith("explicit:")
    assert "DS218" in seen["text"]
    assert "error" in json.loads(provider.handle_tool_call("whoosh_reflect", {}))


def test_tool_hidden_by_default(tmp_path, plugin):
    p = plugin.WhooshMemoryProvider()
    p.initialize("s", hermes_home=str(tmp_path), platform="cli")
    try:
        assert "whoosh_reflect" not in {t["name"] for t in p.get_tool_schemas()}
    finally:
        p.shutdown()
