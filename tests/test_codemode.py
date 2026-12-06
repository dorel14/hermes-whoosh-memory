"""Économie de tokens : profil d'outils compact et outils pour le plugin codemode."""

from __future__ import annotations

import json

import pytest

from whoosh_memory import code_tools
from whoosh_memory.collections import Collections


def _names(p):
    return {s["name"] for s in p.get_tool_schemas()}


def _size(p):
    return len(json.dumps(p.get_tool_schemas(), ensure_ascii=False))


def test_compact_profile_by_context(plugin, tmp_path):
    before = plugin.WhooshMemoryProvider()
    assert "whoosh_vision_test" in _names(before)  # avant initialize : table de routage complète

    tg = plugin.WhooshMemoryProvider()
    tg.initialize("t", hermes_home=str(tmp_path / "a"), platform="telegram")
    names = _names(tg)
    assert "whoosh_search" in names and "whoosh_collection_search" in names
    assert not names & {"whoosh_vision_test", "whoosh_vision_mcp_list", "whoosh_reindex",
                        "whoosh_veille_add"}
    tg.shutdown()

    cli = plugin.WhooshMemoryProvider()
    cli.initialize("c", hermes_home=str(tmp_path / "b"), platform="cli")
    assert {"whoosh_vision_test", "whoosh_veille_add"} <= _names(cli)
    compact = _size(cli)
    cli._config["tools_profile"] = "full"
    assert _size(cli) > compact * 1.3
    cli.shutdown()

    cron = plugin.WhooshMemoryProvider()
    cron.initialize("k", hermes_home=str(tmp_path / "c"), platform="cron", agent_context="cron")
    assert "whoosh_veille_add" in _names(cron) and "whoosh_vision_test" not in _names(cron)
    cron._config["diagnostic_tools"] = "always"
    assert "whoosh_vision_test" in _names(cron)
    cron.shutdown()


def test_compact_keeps_format_descriptions(plugin, tmp_path):
    p = plugin.WhooshMemoryProvider()
    p.initialize("c", hermes_home=str(tmp_path), platform="cli")
    search = next(s for s in p.get_tool_schemas() if s["name"] == "whoosh_collection_search")
    props = search["parameters"]["properties"]
    assert "description" in props["where"] and "description" not in props["fields"]
    p.shutdown()


class Ctx:
    def __init__(self):
        self.tools = {}

    def register_tool(self, name, toolset, schema, handler, **kwargs):
        self.tools[name] = {"toolset": toolset, "schema": schema, "handler": handler, **kwargs}


def test_code_tools_registered_off_by_default():
    ctx = Ctx()
    assert code_tools.register(ctx) == list(code_tools.TOOL_NAMES)
    for entry in ctx.tools.values():
        assert entry["toolset"] == "whoosh-memory-code"
        assert entry["default_platforms"] == ("codemode",)
        assert entry["schema"]["parameters"]["type"] == "object"

    class OldCtx:
        def register_tool(self, name, toolset, schema, handler, check_fn=None, requires_env=None,
                          is_async=False, description="", emoji=""):
            raise AssertionError("ne doit pas être appelé sans default_platforms")

    assert code_tools.register(OldCtx()) == []


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(code_tools, "_home", lambda: tmp_path)
    code_tools._cache.clear()
    yield tmp_path
    code_tools._cache.clear()


def _call(fn, **args):
    return json.loads(fn(args, task_id="t"))


def test_code_tools_handlers(home):
    docs = home / "docs"
    docs.mkdir()
    (docs / "a.md").write_text("Le dépôt de Caen ouvre à 7 h 30.", encoding="utf-8")
    colls = Collections(home / "whoosh-memory" / "collections", allowed_roots=[home])
    colls.create("faq", description="FAQ", paths=[str(docs)])
    colls.scan("faq")
    colls.create("secret", description="privé", private=True)
    colls.add("secret", title="Code", content="Le code du dépôt de Caen est 1234")

    found = _call(code_tools.collection_search, query="dépôt Caen")
    assert [r["collection"] for r in found["results"]] == ["faq"]  # privée exclue
    refused = _call(code_tools.collection_search, query="x", collections=["secret"])
    assert "privée" in refused["error"]
    assert "obligatoire" in _call(code_tools.collection_search)["error"]

    added = _call(code_tools.veille_add, url="https://exemple.org/a", title="Moondream 3",
                  summary="Nouveau modèle de vision léger.", topics=["ia"])
    assert "error" not in added
    hits = _call(code_tools.veille_search, query="vision")["results"]
    assert hits and hits[0]["url"] == "https://exemple.org/a"
    assert "obligatoire" in _call(code_tools.skill_search)["error"]


def test_collection_search_fields_filter(tmp_path):
    root = tmp_path / "allowed" / "p"
    root.mkdir(parents=True)
    (root / "a.jpg").write_bytes(b"\xff\xd8a")
    colls = Collections(tmp_path / "store", allowed_roots=[tmp_path / "allowed"])
    colls.create("pp", description="d", paths=[str(root)],
                 photo_schema={"niveau": "soft / nsfw", "tenue": "texte", "lieu": "texte"})
    colls.scan("pp", describe=lambda path, fields: (
        {"niveau": "soft", "tenue": "robe", "lieu": "plage"}, "fake"))
    [hit] = colls.search("", names=["pp"], where={"niveau": "soft"}, return_fields=["tenue"])
    assert hit["fields"] == {"tenue": "robe"}
