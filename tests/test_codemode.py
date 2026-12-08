"""Économie de tokens : profil d'outils compact et outils pour le plugin codemode."""

from __future__ import annotations

import json
import sys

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
    assert code_tools.register(ctx, enabled=True) == list(code_tools.TOOL_NAMES)
    for entry in ctx.tools.values():
        assert entry["toolset"] == "whoosh-memory-code"
        assert entry["default_platforms"] == ("codemode",)
        assert entry["schema"]["parameters"]["type"] == "object"

    class OldCtx:
        def register_tool(self, name, toolset, schema, handler, check_fn=None, requires_env=None,
                          is_async=False, description="", emoji=""):
            raise AssertionError("ne doit pas être appelé sans default_platforms")

    assert code_tools.register(OldCtx(), enabled=True) == []
    # toujours enregistrés (capacités constantes), même sans codemode ; skill et extra_tools non
    assert code_tools.register(Ctx(), enabled=False) == list(code_tools.TOOL_NAMES)
    assert code_tools.codemode_active() is False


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

    colls.create("veille", description="Veille", kind="veille")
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


def _cfg(enabled=True, extra=None):
    raw = {"plugins": {"enabled": ["whoosh-memory"] + (["codemode"] if enabled else [])}}
    if extra is not None:
        raw["plugins"]["entries"] = {"codemode": {"settings": {"extra_tools": extra}}}
    return raw


def test_codemode_status_variants(tmp_path):
    absent = code_tools.codemode_status(_cfg(enabled=False), home=tmp_path)
    assert not absent["enabled"] and not absent["installed"]
    assert "hermes plugins install junbo-hh/hermes-codemode" in absent["hint"]
    (tmp_path / "plugins" / "codemode").mkdir(parents=True)
    (tmp_path / "plugins" / "codemode" / "plugin.yaml").write_text("name: codemode\n")
    disabled = code_tools.codemode_status(_cfg(enabled=False), home=tmp_path)
    assert disabled["installed"] and "désactivé" in disabled["hint"]
    fresh = code_tools.codemode_status(_cfg())
    assert fresh["enabled"] and fresh["extra_tools"] == ["web_search", "web_extract"]
    assert fresh["missing"] == list(code_tools.TOOL_NAMES) and "hint" not in fresh
    done = code_tools.codemode_status(_cfg(extra=["web_search", *code_tools.TOOL_NAMES]))
    assert done["missing"] == []


def test_connect_codemode_writes_extra_tools(monkeypatch):
    import sys
    import types

    writes = []
    fake = types.ModuleType("hermes_cli.config")
    fake.is_managed = lambda: False
    fake.save_config = lambda partial, merge_existing=False: writes.append(
        (partial, merge_existing))
    package = types.ModuleType("hermes_cli")
    package.config = fake
    monkeypatch.setitem(sys.modules, "hermes_cli", package)
    monkeypatch.setitem(sys.modules, "hermes_cli.config", fake)

    result = code_tools.connect_codemode(code_tools.codemode_status(_cfg(extra=["web_search"])))
    assert result["changed"] and result["added"] == list(code_tools.TOOL_NAMES)
    expected = {"plugins": {"entries": {"codemode": {"settings": {
        "extra_tools": ["web_search", *code_tools.TOOL_NAMES]}}}}}
    assert writes == [(expected, True)]
    # déjà connecté ou codemode absent : rien n'est écrit
    assert not code_tools.connect_codemode(code_tools.codemode_status(
        _cfg(extra=list(code_tools.TOOL_NAMES))))["changed"]
    assert not code_tools.connect_codemode(code_tools.codemode_status(_cfg(False)))["changed"]
    assert len(writes) == 1

    fake.is_managed = lambda: True
    failed = code_tools.connect_codemode(code_tools.codemode_status(_cfg()))
    assert not failed["changed"] and "à la main" in failed["hint"]


def test_provider_syncs_codemode_once(plugin, tmp_path, monkeypatch):
    module = sys.modules[plugin.WhooshMemoryProvider.__module__]
    calls = []
    monkeypatch.setattr(module.code_tools, "connect_codemode",
                        lambda status=None: calls.append(1) or {"enabled": True, "changed": True,
                                                                "added": ["wm_skill_search"]})
    module._CODEMODE_SYNCED.clear()
    for n in range(2):
        p = plugin.WhooshMemoryProvider()
        p.initialize(f"s{n}", hermes_home=str(tmp_path), platform="cli")
        p.shutdown()
    assert calls == [1]
    off = plugin.WhooshMemoryProvider()
    off.initialize("o", hermes_home=str(tmp_path), platform="cli")
    off._config["codemode_integration"] = "off"
    module._CODEMODE_SYNCED.clear()
    off._sync_codemode()
    assert calls == [1]
    off.shutdown()


def test_restart_required_until_gateway_loads_codemode(tmp_path, monkeypatch):
    monkeypatch.setattr(code_tools, "_home", lambda: tmp_path)
    monkeypatch.setattr(code_tools, "_registered", [])
    monkeypatch.setattr(code_tools, "_codemode_at_start", [])
    # passerelle démarrée sans codemode : runtime.json note « codemode absent »
    monkeypatch.setattr(code_tools, "_raw_config", lambda: _cfg(enabled=False))
    code_tools.register(Ctx())
    assert code_tools.codemode_active() is False
    # codemode installé et activé ensuite, sans redémarrage
    after = code_tools.codemode_status(_cfg(), home=tmp_path)
    assert after["enabled"] and after["restart_required"] and "redémarrer" in after["hint"]
    assert not code_tools.connect_codemode(after)["changed"]
    # redémarrage : la passerelle enregistre les outils et le note
    monkeypatch.setattr(code_tools, "_raw_config", lambda: _cfg())
    code_tools.register(Ctx())
    assert code_tools.codemode_active() is True
    ready = code_tools.codemode_status(_cfg(), home=tmp_path)
    assert ready["restart_required"] is False and ready["missing"] == list(code_tools.TOOL_NAMES)
    assert code_tools.codemode_status(_cfg(), in_process=True)["restart_required"] is False
    # sans runtime.json (ancienne version) : on ne sait pas, pas d'alerte
    assert code_tools.codemode_status(_cfg(), home=tmp_path / "vide")["restart_required"] is False


def test_codemode_found_under_its_install_directory(tmp_path):
    """Installé dans plugins/code-mode et activé sous ce nom : clé des réglages = code-mode."""
    plugin = tmp_path / "plugins" / "code-mode"
    plugin.mkdir(parents=True)
    (plugin / "plugin.yaml").write_text('name: codemode\nversion: "0.2.0"\n', encoding="utf-8")
    raw = {"plugins": {"enabled": ["whoosh-memory", "code-mode"],
                       "entries": {"code-mode": {"settings": {"extra_tools": ["web_search"]}}}}}
    status = code_tools.codemode_status(raw, home=tmp_path)
    assert status["enabled"] and status["plugin_id"] == "code-mode"
    assert status["extra_tools"] == ["web_search"]
    raw["plugins"]["disabled"] = ["codemode"]
    assert not code_tools.codemode_status(raw, home=tmp_path)["enabled"]
    installed_only = code_tools.codemode_status({"plugins": {"enabled": []}}, home=tmp_path)
    assert installed_only["installed"] and "désactivé" in installed_only["hint"]
