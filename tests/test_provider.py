"""Fournisseur de mémoire, testé contre le vrai ``agent.memory_provider`` de Hermes."""

from __future__ import annotations

import importlib.util
import inspect
import json
import os
import sys
import time
from pathlib import Path

import pytest

if os.environ.get("CI"):  # en CI le contrat est obligatoire : pas de skip silencieux
    import agent.memory_provider as memory_provider
else:
    memory_provider = pytest.importorskip("agent.memory_provider")

ROOT = Path(__file__).resolve().parents[1]


class FakeCtx:
    def __init__(self):
        self.providers = []
        self.aux_tasks = {}

    def register_memory_provider(self, provider):
        self.providers.append(provider)

    def register_auxiliary_task(self, key, **kwargs):
        self.aux_tasks[key] = kwargs


def _load_plugin_like_hermes():
    """Charge la racine du dépôt comme Hermes charge un plugin répertoire :
    un package au nom synthétique, imports relatifs compris."""
    import types

    sys.modules.setdefault("hermes_user_plugins", types.ModuleType("hermes_user_plugins"))
    sys.modules["hermes_user_plugins"].__path__ = []  # namespace synthétique, comme Hermes
    name = "hermes_user_plugins.whoosh_memory__source_test"
    spec = importlib.util.spec_from_file_location(
        name, ROOT / "__init__.py", submodule_search_locations=[str(ROOT)]
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def plugin():
    return _load_plugin_like_hermes()


@pytest.fixture
def provider(plugin, tmp_path):
    ctx = FakeCtx()
    plugin.register(ctx)
    p = ctx.providers[0]
    p.initialize("s1", hermes_home=str(tmp_path), platform="cli", agent_context="primary")
    yield p
    p.shutdown()


def _call(p, tool, **args):
    return json.loads(p.handle_tool_call(tool, args))


def test_register_gives_a_new_provider_each_time(plugin):
    ctx = FakeCtx()
    plugin.register(ctx)
    plugin.register(ctx)
    a, b = ctx.providers
    assert a is not b
    assert isinstance(a, memory_provider.MemoryProvider)
    assert a.name == "whoosh-memory"


def test_overrides_keep_the_base_signatures(plugin):
    cls = plugin.WhooshMemoryProvider
    base = memory_provider.MemoryProvider
    for name, member in vars(cls).items():
        if name.startswith("_") or not callable(member) or not hasattr(base, name):
            continue
        ours = list(inspect.signature(member).parameters)
        theirs = list(inspect.signature(getattr(base, name)).parameters)
        assert ours == theirs, f"{name}: {ours} != {theirs}"


def test_hooks_in_manifest_are_implemented(plugin):
    import re

    text = (ROOT / "plugin.yaml").read_text(encoding="utf-8")
    hooks = re.findall(r"^\s+-\s+(\w+)\s*$", text.split("hooks:", 1)[1], re.M)
    assert hooks
    for hook in hooks:
        assert hook in vars(plugin.WhooshMemoryProvider), hook


def test_turn_is_indexed_then_recalled(provider):
    provider.sync_turn("Mon serveur Proxmox s'appelle optiplex", "Noté.", session_id="s1")
    provider.on_session_end([])  # attend la fin des écritures
    context = provider.prefetch("comment s'appelle mon serveur Proxmox ?")
    assert "optiplex" in context
    assert provider.recall_status().count >= 1


def test_trivial_prompt_skips_recall(provider):
    assert provider.prefetch("ok") == ""
    assert provider.recall_status() is None


def test_sync_turn_does_not_block(provider):
    start = time.perf_counter()
    for i in range(20):
        provider.sync_turn(f"question {i}", f"réponse {i}")
    assert time.perf_counter() - start < 0.5
    provider.on_session_end([])
    assert _call(provider, "whoosh_stats")["documents"] == 20


@pytest.mark.parametrize("agent_context", ["subagent", "cron", "flush"])
def test_no_writes_outside_primary_context(plugin, tmp_path, agent_context):
    p = plugin.WhooshMemoryProvider()
    p.initialize("s", hermes_home=str(tmp_path), platform="cli", agent_context=agent_context)
    p.sync_turn("secret du cron", "ok")
    p.on_memory_write("add", "memory", "entrée")
    p.on_session_end([])
    assert _call(p, "whoosh_stats")["documents"] == 0
    p.shutdown()


def test_memory_write_add_replace_remove(provider):
    provider.on_memory_write("add", "user", "Préfère le français")
    provider.on_memory_write(
        "replace", "user", "Préfère le français et les réponses courtes",
        {"previous_content": "Préfère le français"},
    )
    provider.on_session_end([])
    assert _call(provider, "whoosh_stats")["by_type"] == {"memory": 1}
    provider.on_memory_write(
        "remove", "user", "", {"previous_content": "Préfère le français et les réponses courtes"}
    )
    provider.on_session_end([])
    assert _call(provider, "whoosh_stats")["documents"] == 0


def test_tools_round_trip(provider):
    added = _call(provider, "whoosh_add", title="Matériel", content="Le NAS est un Synology")
    assert added["ok"] and added["id"].startswith("explicit:")
    hits = _call(provider, "whoosh_search", query="Synology")["results"]
    assert hits[0]["doc_id"] == added["id"]
    assert "Synology" in _call(provider, "whoosh_open", id=added["id"])["content"]
    assert _call(provider, "whoosh_forget", id=added["id"]) == {"removed": 1}


def test_tool_errors_are_json(provider):
    assert "error" in _call(provider, "outil_inconnu")
    assert "error" in _call(provider, "whoosh_search")
    assert "error" in _call(provider, "whoosh_open", id="absent")


def test_tool_names_match_schemas(provider):
    names = {s["name"] for s in provider.get_tool_schemas()}
    assert names == {
        "whoosh_search",
        "whoosh_open",
        "whoosh_add",
        "whoosh_forget",
        "whoosh_stats",
        "whoosh_skill_search",
        "whoosh_reindex",
        "whoosh_vision_test",
        "whoosh_vision_mcp_list",
        "whoosh_veille_add",
        "whoosh_veille_search",
    }
    for schema in provider.get_tool_schemas():
        assert "index_dir" not in schema["parameters"]["properties"]


def test_profiles_are_isolated(plugin, tmp_path):
    a, b = plugin.WhooshMemoryProvider(), plugin.WhooshMemoryProvider()
    a.initialize("s", hermes_home=str(tmp_path / "a"), platform="cli")
    b.initialize("s", hermes_home=str(tmp_path / "b"), platform="cli")
    _call(a, "whoosh_add", content="seulement dans A")
    assert _call(b, "whoosh_search", query="seulement")["results"] == []
    assert (tmp_path / "a" / "whoosh-memory" / "index").is_dir()
    a.shutdown()
    b.shutdown()


def test_save_config_merges_flat_json(provider, tmp_path):
    provider.save_config({"prefetch_top_k": 5}, str(tmp_path))
    provider.save_config({"index_sessions": False}, str(tmp_path))
    data = json.loads((tmp_path / "whoosh-memory" / "config.json").read_text())
    assert data == {"prefetch_top_k": 5, "index_sessions": False}


def _install_skill(home: Path, name: str, body: str) -> Path:
    path = home / "skills" / "devops" / name / "SKILL.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"---\nname: {name}\ndescription: test\n---\n{body}", encoding="utf-8")
    return path


def test_skill_search_through_provider(plugin, tmp_path):
    _install_skill(tmp_path, "backup-nas", "## Restauration\nRestaurer castor du snapshot.\n")
    p = plugin.WhooshMemoryProvider()
    p.initialize("s", hermes_home=str(tmp_path), platform="cli")
    p.on_session_end([])  # le scan initial passe par la file d'écriture
    res = _call(p, "whoosh_skill_search", query="restaurer castor")
    assert res["results"][0]["skill"] == "backup-nas"
    assert res["results"][0]["section"] == "Restauration"
    assert "skill_view" in res["hint"]
    assert _call(p, "whoosh_stats")["skills_index"]["skills"] == 1
    p.shutdown()


def test_new_skill_is_seen_without_restart(plugin, tmp_path, monkeypatch):
    plugin_module = sys.modules[plugin.WhooshMemoryProvider.__module__]
    monkeypatch.setattr(plugin_module, "_SKILLS_CHECK_INTERVAL", 0.0)
    p = plugin.WhooshMemoryProvider()
    p.initialize("s", hermes_home=str(tmp_path), platform="cli")
    p.on_session_end([])
    assert _call(p, "whoosh_skill_search", query="zigbee")["results"] == []
    _install_skill(tmp_path, "domotique", "## Appairage\nAppairer un capteur zigbee.\n")
    assert _call(p, "whoosh_skill_search", query="zigbee")["results"][0]["skill"] == "domotique"
    p.shutdown()


def test_reindex_tool_and_subagent_guard(plugin, tmp_path):
    _install_skill(tmp_path, "backup-nas", "## A\nTexte.\n")
    p = plugin.WhooshMemoryProvider()
    p.initialize("s", hermes_home=str(tmp_path), platform="cli")
    assert _call(p, "whoosh_reindex", target="skills", full=True)["indexed"] == 1
    assert "error" in _call(p, "whoosh_reindex", target="photos")
    p.shutdown()

    sub = plugin.WhooshMemoryProvider()
    sub.initialize("s", hermes_home=str(tmp_path), platform="cli", agent_context="subagent")
    assert "error" in _call(sub, "whoosh_reindex", target="skills")
    # lecture seule : l'index construit par la session principale reste interrogeable
    assert _call(sub, "whoosh_skill_search", query="texte")["results"][0]["skill"] == "backup-nas"
    sub.shutdown()


def test_register_declares_the_vision_aux_task(plugin):
    ctx = FakeCtx()
    plugin.register(ctx)
    assert ctx.aux_tasks["whoosh_memory_vision"]["inherit_from"] == "vision"


def test_register_survives_hermes_without_aux_tasks(plugin):
    class OldCtx:
        def __init__(self):
            self.providers = []

        def register_memory_provider(self, provider):
            self.providers.append(provider)

    ctx = OldCtx()
    plugin.register(ctx)
    assert len(ctx.providers) == 1


def test_vision_fields_in_config_schema(provider):
    keys = [f["key"] for f in provider.get_config_schema()]
    assert {"vision_backend", "vision_token", "vision_mcp_url", "vision_openai_model"} <= set(keys)


def test_secret_never_written_to_config_json(provider, tmp_path):
    provider.save_config({"vision_backend": "mcp", "vision_token": "s3cret"}, str(tmp_path))
    data = json.loads((tmp_path / "whoosh-memory" / "config.json").read_text())
    assert data == {"vision_backend": "mcp"}


def test_vision_test_tool_errors_are_json(provider, tmp_path):
    assert "aucun backend" in _call(provider, "whoosh_vision_test", path="/x.jpg")["error"]
    provider.save_config({"vision_backend": "openai"}, str(tmp_path))
    err = _call(provider, "whoosh_vision_test", path=str(tmp_path / "absent.jpg"))
    assert "vision_openai_base_url" in err["error"]


def test_vision_test_tool_round_trip(provider, tmp_path, monkeypatch):
    from whoosh_memory import vision as vision_pkg

    calls = []

    class FakeBackend:
        name = "openai"

        def describe(self, image, mime):
            calls.append((len(image), mime))
            return vision_pkg.VisionResult(
                caption="Un carré noir", tags=["carré"], backend="openai"
            )

    plugin_module = sys.modules[type(provider).__module__]
    monkeypatch.setattr(plugin_module.vision, "build_backend", lambda *a, **k: FakeBackend())
    img = tmp_path / "a.png"
    img.write_bytes(
        bytes.fromhex(
            "89504e470d0a1a0a0000000d4948445200000001000000010806000000"
            "1f15c4890000000d49444154789c63f8cfc0500f000484018084a98c21"
            "0000000049454e44ae426082"
        )
    )
    res = _call(provider, "whoosh_vision_test", path=str(img))
    assert res["ok"] and res["caption"] == "Un carré noir" and res["backend"] == "openai"
    assert calls == [(len(img.read_bytes()), "image/png")]


def test_vision_mcp_list_reads_hermes_config(provider, tmp_path):
    (tmp_path / "config.yaml").write_text(
        "mcp_servers:\n"
        "  moondream:\n"
        "    url: http://127.0.0.1:9/sse\n"
        "    transport: sse\n"
        "    headers: {Authorization: 'Bearer x'}\n"
        "  local-fs:\n"
        "    command: npx\n",
        encoding="utf-8",
    )
    servers = {s["name"]: s for s in _call(provider, "whoosh_vision_mcp_list")["servers"]}
    assert servers["moondream"]["usable"] and servers["moondream"]["headers"] == ["Authorization"]
    assert not servers["local-fs"]["usable"]
    assert "Bearer" not in json.dumps(servers)  # aucun secret exposé
    choices = {f["key"]: f for f in provider.get_config_schema()}["vision_mcp_server"]["choices"]
    assert choices == ["manuel", "moondream"]
    err = _call(provider, "whoosh_vision_mcp_list", server="moondream")
    assert "error" in err and "servers" in err  # serveur injoignable : erreur propre


def test_veille_written_from_cron_and_read_in_primary(plugin, tmp_path):
    cron = plugin.WhooshMemoryProvider()
    cron.initialize("c", hermes_home=str(tmp_path), platform="cron", agent_context="cron")
    added = _call(
        cron,
        "whoosh_veille_add",
        url="https://ex.com/npu?utm_source=rss",
        title="Raspberry Pi et NPU",
        summary="Les NPU arrivent sur les cartes ARM grand public.",
        topics=["raspberry", "ia"],
        published_at="2026-11-25",
    )
    assert added["created"] and added["url"] == "https://ex.com/npu"
    cron.sync_turn("tâche cron", "fait")  # le dialogue du cron n'est pas mémorisé
    cron.shutdown()

    main = plugin.WhooshMemoryProvider()
    main.initialize("s", hermes_home=str(tmp_path), platform="telegram")
    res = _call(main, "whoosh_veille_search", query="npu arm")["results"]
    assert res[0]["collected_by"] == "cron" and res[0]["topics"] == ["raspberry", "ia"]
    stats = _call(main, "whoosh_stats")
    assert stats["veille_index"]["documents"] == 1 and stats["documents"] == 0
    main.shutdown()


def test_veille_prefetch_is_opt_in(plugin, tmp_path):
    p = plugin.WhooshMemoryProvider()
    p.initialize("s", hermes_home=str(tmp_path), platform="cli")
    _call(p, "whoosh_veille_add", url="https://ex.com/a", title="Sortie de Proxmox 9",
          summary="Proxmox 9 apporte un nouveau noyau.", published_at=time.strftime("%Y-%m-%d"))
    assert "Proxmox" not in p.prefetch("quoi de neuf pour proxmox ?")
    p.save_config({"veille_prefetch": True}, str(tmp_path))
    context = p.prefetch("quoi de neuf pour proxmox ?")
    assert "Veille récente" in context and "Proxmox 9" in context
    assert p.recall_status().count == 1
    p.shutdown()


def test_veille_errors_are_json(provider):
    assert "error" in _call(provider, "whoosh_veille_add", url="ftp://x", title="t", summary="s")
