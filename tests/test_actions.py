"""Mémoire des actions de l'agent."""

from __future__ import annotations

import json

import pytest

from whoosh_memory.actions import error_of, summary, turn_actions

pytest.importorskip("agent.memory_provider")


def _messages(result_ok: str, result_ko: str):
    return [
        {"role": "user", "content": "ancien message"},
        {"role": "assistant", "tool_calls": [{"id": "x", "function": {"name": "old"}}]},
        {"role": "user", "content": "sauvegarde le NAS"},
        {"role": "assistant", "content": None, "tool_calls": [
            {"id": "a", "function": {"name": "terminal", "arguments": json.dumps(
                {"command": "rsync -a /data nas:/backup"})}},
            {"id": "b", "function": {"name": "whoosh_search", "arguments": "{}"}},
            {"id": "c", "function": {"name": "web_search", "arguments": {"query": "rsync"}}}]},
        {"role": "tool", "tool_call_id": "a", "content": result_ko},
        {"role": "tool", "tool_call_id": "b", "content": "{}"},
        {"role": "tool", "tool_call_id": "c", "content": result_ok},
        {"role": "assistant", "content": "La sauvegarde a échoué."},
    ]


def test_turn_actions_keep_last_turn_skip_own_tools_and_detect_errors():
    msgs = _messages("résultats trouvés", json.dumps({"exit_code": 23, "stderr": "Permission "
                                                     "denied (publickey)"}))
    done = turn_actions(msgs, ignore=frozenset({"whoosh_search"}))
    assert [a["tool"] for a in done] == ["terminal", "web_search"]
    assert "Permission denied" in done[0]["error"] and done[1]["error"] is None
    doc = summary(done, "sauvegarde le NAS")
    assert doc["title"] == "Échec d'outil — terminal" and "rsync -a /data" in doc["content"]
    assert summary([], "x") is None
    assert error_of('{"error": "délai dépassé"}') == "délai dépassé"
    assert error_of("Traceback (most recent call last):\n  ...") is not None
    assert error_of("Tout va bien, 3 fichiers copiés.") is None


@pytest.fixture
def provider(tmp_path, plugin):
    (tmp_path / "whoosh-memory").mkdir()
    p = plugin.WhooshMemoryProvider()
    p.initialize("s1", hermes_home=str(tmp_path), platform="cli")
    yield p
    p.shutdown()


def test_failures_come_back_in_recall_successes_only_on_demand(provider):
    ko = json.dumps({"exit_code": 23, "stderr": "Permission denied (publickey)"})
    provider.sync_turn("sauvegarde le NAS avec rsync", "Échec.", session_id="s0",
                       messages=_messages("ok", ko))
    ok_msgs = [{"role": "user", "content": "météo"},
               {"role": "assistant", "tool_calls": [{"id": "z", "function": {
                   "name": "weather", "arguments": {"city": "Caen"}}}]},
               {"role": "tool", "tool_call_id": "z", "content": "Soleil, 12 degrés"}]
    provider.sync_turn("météo à Caen", "Soleil.", session_id="s0", messages=ok_msgs)
    provider._flush()
    hits = json.loads(provider.handle_tool_call("whoosh_search", {"query": "weather Caen"}))
    assert any(h["doc_id"].startswith("action:") for h in hits["results"])
    block = provider.prefetch("refaire la sauvegarde rsync du NAS", session_id="s1")
    assert "Permission denied" in block
    assert "weather" not in provider.prefetch("weather à Caen demain ?", session_id="s1")
    provider._config["index_actions"] = False
    provider.sync_turn("x", "y", session_id="s0", messages=_messages("ok", ko))
    provider._flush()
    found = json.loads(provider.handle_tool_call("whoosh_search", {"query": "rsync"}))["results"]
    assert sum(h["doc_id"].startswith("action:") for h in found) == 1


def test_secrets_in_tool_arguments_are_masked(provider):
    msgs = [{"role": "user", "content": "appelle l'API"},
            {"role": "assistant", "tool_calls": [{"id": "k", "function": {
                "name": "terminal", "arguments": {"command": "curl -H 'Authorization: Bearer "
                "sk-ant-api03-ABCDEFGHIJKLMNOPQRSTUVWX12345678' https://api.example.com"}}}]},
            {"role": "tool", "tool_call_id": "k", "content": "Error: 401"}]
    provider.sync_turn("appelle l'API", "Erreur 401.", session_id="s0", messages=msgs)
    provider._flush()
    hits = json.loads(provider.handle_tool_call("whoosh_search", {"query": "curl api example"}))
    doc_id = next(h["doc_id"] for h in hits["results"] if h["doc_id"].startswith("action:"))
    text = json.loads(provider.handle_tool_call("whoosh_open", {"id": doc_id}))["content"]
    assert "ABCDEFGHIJKLMNOP" not in text and "curl" in text
