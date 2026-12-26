"""Vue par conversation du tableau de bord."""

from __future__ import annotations

import pytest

from whoosh_memory import sessions_view

pytest.importorskip("agent.memory_provider")


@pytest.fixture
def provider(tmp_path, plugin):
    (tmp_path / "whoosh-memory").mkdir()
    p = plugin.WhooshMemoryProvider()
    p.initialize("s1", hermes_home=str(tmp_path), platform="telegram", chat_name="Famille",
                 user_name="Marie", user_id="7")
    yield p
    p.shutdown()


def test_sessions_list_and_detail(provider, tmp_path):
    msgs = [{"role": "user", "content": "sauvegarde"},
            {"role": "assistant", "tool_calls": [{"id": "a", "function": {
                "name": "terminal", "arguments": {"command": "rsync -a /data nas:"}}}]},
            {"role": "tool", "tool_call_id": "a", "content": '{"exit_code": 23}'}]
    provider.sync_turn("lance la sauvegarde du NAS", "Échec.", session_id="s1", messages=msgs)
    provider.sync_turn("et la météo ?", "Soleil.", session_id="s2")
    provider._flush()
    provider.handle_tool_call("whoosh_search", {"query": "sauvegarde NAS"})
    data = tmp_path / "whoosh-memory"
    rows = sessions_view.list_sessions(data)
    assert {r["session_id"] for r in rows} == {"s1", "s2"}
    s1 = next(r for r in rows if r["session_id"] == "s1")
    assert s1["turns"] == 1 and s1["failures"] == 1 and s1["chat"] == "Famille"
    assert [r["session_id"] for r in sessions_view.list_sessions(data, query="météo")] == ["s2"]
    detail = sessions_view.session_detail(data, "s1")
    assert len(detail["turns"]) == 1 and detail["actions"][0]["title"].startswith("Échec")
    assert any(a["action"] == "whoosh_search" for a in detail["accesses"])
