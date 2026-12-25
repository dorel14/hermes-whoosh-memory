"""Synonymes en plusieurs mots et champs sans positions (KEYWORD)."""

from __future__ import annotations

import json

import pytest

pytest.importorskip("agent.memory_provider")


def test_collection_search_with_multiword_synonym_does_not_fail(tmp_path, plugin):
    docs = tmp_path / "docs"
    docs.mkdir()
    (docs / "nas.md").write_text("# NAS\nLa sauvegarde du NAS part chaque dimanche.",
                                 encoding="utf-8")
    (tmp_path / "whoosh-memory").mkdir()
    p = plugin.WhooshMemoryProvider()
    p.initialize("s1", hermes_home=str(tmp_path), platform="cli")
    try:
        p.handle_tool_call("whoosh_collections", {"action": "create", "name": "maison",
                                                  "description": "Docs", "paths": [str(docs)]})
        p._flush()
        # « sauvegarde » a des synonymes en plusieurs mots (« copie de sécurité ») : la phrase ne
        # doit pas viser le champ « tags », qui ne garde pas les positions.
        out = json.loads(p.handle_tool_call("whoosh_collection_search",
                                            {"query": "sauvegarde NAS"}))
        assert "error" not in out and out["results"][0]["title"] == "nas.md"
    finally:
        p.shutdown()
