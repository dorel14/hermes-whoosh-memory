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
    import yaml

    manifest = yaml.safe_load((ROOT / "plugin.yaml").read_text(encoding="utf-8"))
    hooks = manifest["hooks"]
    assert hooks
    for hook in hooks:
        assert hook in vars(plugin.WhooshMemoryProvider), hook


def test_turn_is_indexed_then_recalled(provider):
    provider.sync_turn("Mon serveur Proxmox s'appelle optiplex", "Noté.", session_id="s1")
    provider.on_session_end([])  # attend la fin des écritures
    later = {"session_id": "s2"}  # une conversation suivante
    context = provider.prefetch("comment s'appelle mon serveur Proxmox ?", **later)
    assert "optiplex" in context
    # Ligne d'indicateur masquée par défaut, rappel inchangé ; affichée sur demande.
    assert provider.recall_status() is None
    provider._config["recall_indicator"] = True
    provider.prefetch("comment s'appelle mon serveur Proxmox ?", **later)
    assert provider.recall_status().count >= 1
    provider._config["recall_indicator"] = False
    assert "optiplex" in provider.prefetch("comment s'appelle mon serveur Proxmox ?", **later)
    assert provider.recall_status() is None


def test_recall_skips_current_conversation_and_reads_as_past_notes(provider):
    """Un échange de la conversation en cours n'est pas réinjecté (l'agent le voit déjà et le
    répétait) ; un ancien échange devient une note datée de ce que l'utilisateur a dit, sans
    dialogue « Utilisateur : / Assistant : » ni réponse de l'assistant."""
    provider.sync_turn("Je pars à Lisbonne samedi avec Marc", "Super, bon voyage à Lisbonne !",
                       session_id="s1")
    provider.on_session_end([])
    assert provider.prefetch("où je pars samedi ?", session_id="s1") == ""
    assert provider.recall_status() is None
    recalled = provider.prefetch("où je pars samedi ?", session_id="s2")
    assert "said: «Je pars à Lisbonne samedi avec Marc»" in recalled
    assert "Utilisateur :" not in recalled and "bon voyage" not in recalled
    assert recalled.startswith("Notes from earlier conversations") and "do not repeat" in recalled
    provider._config["prefetch_current_session"] = True  # réglage : ancien comportement
    assert "Lisbonne" in provider.prefetch("où je pars samedi ?", session_id="s1")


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
    """Une entrée retirée de MEMORY.md / USER.md est archivée, pas effacée (défaut)."""
    provider.on_memory_write("add", "user", "Préfère le français")
    provider.on_memory_write(
        "replace", "user", "Préfère le français et les réponses courtes",
        {"previous_content": "Préfère le français"},
    )
    provider.on_session_end([])
    assert _call(provider, "whoosh_stats")["by_type"] == {"memory": 1, "memory_archive": 1}
    provider.on_memory_write(
        "remove", "user", "", {"previous_content": "Préfère le français et les réponses courtes"}
    )
    provider.on_session_end([])
    assert _call(provider, "whoosh_stats")["by_type"] == {"memory_archive": 2}
    hits = _call(provider, "whoosh_search", query="réponses courtes")["results"]
    assert hits and hits[0]["doc_id"].startswith("memory:user:")
    # L'oubli explicite efface vraiment.
    assert _call(provider, "whoosh_forget", id=hits[0]["doc_id"]) == {"removed": 1}


def test_memory_write_without_archive(plugin, tmp_path):
    data = tmp_path / "whoosh-memory"
    data.mkdir()
    (data / "config.json").write_text('{"memory_archive": false}', encoding="utf-8")
    p = plugin.WhooshMemoryProvider()
    p.initialize("s", hermes_home=str(tmp_path), platform="cli", agent_context="primary")
    p.on_memory_write("add", "memory", "Le NAS est un Synology")
    p.on_memory_write("remove", "memory", "", {"previous_content": "Le NAS est un Synology"})
    p.on_session_end([])
    assert _call(p, "whoosh_stats")["documents"] == 0
    p.shutdown()


def _write_memories(home, memory, user=None):
    folder = home / "memories"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "MEMORY.md").write_text("\n§\n".join(memory), encoding="utf-8")
    if user is not None:
        (folder / "USER.md").write_text("\n§\n".join(user), encoding="utf-8")


def test_builtin_memory_imported_at_startup(plugin, tmp_path):
    """Entrées écrites avant le plugin (ou à la main) : indexées au démarrage, sans doublon."""
    _write_memories(tmp_path, ["Le NAS est un Synology", "Lina tourne sur la VM Oracle"],
                    ["Préfère le français"])
    p = plugin.WhooshMemoryProvider()
    p.initialize("s", hermes_home=str(tmp_path), platform="cli", agent_context="primary")
    p.on_session_end([])
    assert _call(p, "whoosh_stats")["by_type"] == {"memory": 3}
    # Une écriture de l'outil memory sur une entrée déjà importée ne crée pas de doublon.
    p.on_memory_write("add", "memory", "Le NAS est un Synology")
    p.on_session_end([])
    assert _call(p, "whoosh_stats")["documents"] == 3
    # Entrée retirée du fichier à la main : archivée au prochain passage.
    _write_memories(tmp_path, ["Lina tourne sur la VM Oracle"])
    with p._index_lock:
        result = p._sync_builtin_memory()
    assert result["archived"] == 1 and result["unchanged"] == 2
    assert _call(p, "whoosh_stats")["by_type"] == {"memory": 2, "memory_archive": 1}
    p.shutdown()


def test_builtin_memory_unreadable_file_archives_nothing(plugin, tmp_path):
    _write_memories(tmp_path, ["Le NAS est un Synology"])
    p = plugin.WhooshMemoryProvider()
    p.initialize("s", hermes_home=str(tmp_path), platform="cli", agent_context="primary")
    p.on_session_end([])
    (tmp_path / "memories" / "MEMORY.md").unlink()
    with p._index_lock:
        result = p._sync_builtin_memory()
    assert result["archived"] == 0 and result["files"]["memory"]["ok"] is False
    assert _call(p, "whoosh_stats")["by_type"] == {"memory": 1}
    p.shutdown()


def test_archives_weigh_less_in_recall(provider):
    from types import SimpleNamespace

    hits = [
        SimpleNamespace(doc_id="a", path="memory-archive:memory", score=1.0, meta={}),
        SimpleNamespace(doc_id="b", path="memory:memory", score=0.8, meta={}),
    ]
    ranked = provider._adjust(hits, 0.5)
    assert [h.path for h in ranked] == ["memory:memory", "memory-archive:memory"]
    assert provider._last_why["a"]["archive"] == 0.5
    assert [h.path for h in provider._adjust(hits, 1.0)] == [h.path for h in hits]


def test_recent_memories_get_a_small_bonus_and_a_reason(provider):
    import time
    from types import SimpleNamespace

    now = time.time()
    hits = [
        SimpleNamespace(doc_id="old", path="x", score=1.0, meta={"created_at": now - 400 * 86400},
                        coverage=1.0, vector_score=None, source="bm25"),
        SimpleNamespace(doc_id="new", path="y", score=0.9, meta={"created_at": now - 3600},
                        coverage=0.5, vector_score=0.86, source="hybrid"),
    ]
    assert [h.doc_id for h in provider._adjust(hits, 1.0)] == ["new", "old"]
    why = provider._last_why["new"]
    assert why["recency"] > 1.19 and why["coverage"] == 0.5 and why["similarity"] == 0.86
    provider._config["recency_boost"] = 0
    assert [h.doc_id for h in provider._adjust(hits, 1.0)] == ["old", "new"]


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
        "whoosh_feedback",
        "whoosh_add",
        "whoosh_forget",
        "whoosh_stats",
        "whoosh_skill_search",
        "whoosh_reindex",
        "whoosh_vision_test",
        "whoosh_vision_mcp_list",
        "whoosh_veille_add",
        "whoosh_veille_search",
        "whoosh_collections",
        "whoosh_collection_add",
        "whoosh_collection_search",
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


def test_settings_live_only_in_the_dashboard_tab(provider):
    # Un seul endroit : rien dans Configuration › Mémoire ni dans hermes memory setup.
    assert provider.get_config_schema() == []
    tab = {s["id"]: {f["key"] for f in s["fields"]} for s in provider.tab_settings_schema()}
    assert {"vision_backend", "vision_token", "vision_mcp_url", "vision_openai_model",
            "photos_batch_size"} <= tab["vision"]
    grouped = {f["key"] for g in provider.grouped_settings_schema() for f in g["fields"]}
    assert {"index_sessions", "prefetch_top_k", "tools_profile", "recall_indicator"} <= grouped


def test_secret_never_written_to_config_json(provider, tmp_path):
    provider.save_config({"vision_backend": "mcp", "vision_token": "s3cret"}, str(tmp_path))
    data = json.loads((tmp_path / "whoosh-memory" / "config.json").read_text())
    assert data == {"vision_backend": "mcp"}


def test_vision_test_tool_errors_are_json(provider, tmp_path):
    img = tmp_path / "x.jpg"
    img.write_bytes(b"\xff\xd8\xff")
    assert "aucun backend" in _call(provider, "whoosh_vision_test", path=str(img))["error"]
    provider.save_config({"vision_backend": "openai"}, str(tmp_path))
    err = _call(provider, "whoosh_vision_test", path=str(img))
    assert "vision_openai_base_url" in err["error"]


def test_vision_test_tool_is_confined_to_allowed_roots(provider, tmp_path, tmp_path_factory):
    """Même règle que les collections : HERMES_HOME et collections_allowed_roots, liens résolus."""
    outside = tmp_path_factory.mktemp("ailleurs") / "secret.jpg"
    outside.write_bytes(b"\xff\xd8\xff")
    err = _call(provider, "whoosh_vision_test", path=str(outside))["error"]
    assert "hors des racines autorisées" in err
    link = tmp_path / "lien.jpg"
    link.symlink_to(outside)
    assert "hors des racines autorisées" in _call(provider, "whoosh_vision_test",
                                                  path=str(link))["error"]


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
    assert servers["moondream"]["usable"] and "headers" not in servers["moondream"]
    assert servers["local-fs"]["usable"] and servers["local-fs"]["transport"] == "stdio"
    dumped = json.dumps(servers)  # ce que le modèle reçoit : aucun détail de connexion
    for hidden in ("Bearer", "127.0.0.1", "npx", "Authorization", "url", "command"):
        assert hidden not in dumped, hidden
    fields = {f["key"]: f for s in provider.tab_settings_schema() for f in s["fields"]}
    choices = fields["vision_mcp_server"]["choices"]
    assert choices == ["manuel", "local-fs", "moondream"]
    err = _call(provider, "whoosh_vision_mcp_list", server="moondream")
    assert "error" in err and "servers" in err  # serveur injoignable : erreur propre


def test_vision_mcp_list_error_hides_urls(provider, tmp_path, monkeypatch):
    vision_mod = sys.modules[type(provider).__module__].vision
    (tmp_path / "config.yaml").write_text(
        "mcp_servers:\n  moondream:\n    url: http://127.0.0.1:9/sse?token=abc\n", encoding="utf-8")

    def boom(*_a, **_k):
        raise vision_mod.VisionError("401 pour http://127.0.0.1:9/sse?token=abc (jeton refusé)")

    monkeypatch.setattr(vision_mod, "build_backend", boom)
    out = _call(provider, "whoosh_vision_mcp_list", server="moondream")
    assert "abc" not in json.dumps(out) and "127.0.0.1" not in json.dumps(out)
    assert "<adresse>" in out["error"]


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
    assert res[0]["collection"] == "veille"  # créée à la volée par le cron (contexte autorisé)
    stats = _call(main, "whoosh_stats")
    assert stats["veille"]["veille"]["documents"] == 1 and stats["documents"] == 0
    main.shutdown()


def test_veille_prefetch_is_opt_in(plugin, tmp_path):
    p = plugin.WhooshMemoryProvider()
    p.initialize("s", hermes_home=str(tmp_path), platform="cli")
    _call(p, "whoosh_veille_add", url="https://ex.com/a", title="Sortie de Proxmox 9",
          summary="Proxmox 9 apporte un nouveau noyau.", published_at=time.strftime("%Y-%m-%d"))
    assert "Proxmox" not in p.prefetch("quoi de neuf pour proxmox ?")
    _call(p, "whoosh_collections", action="update", name="veille", settings={"prefetch": True})
    context = p.prefetch("quoi de neuf pour proxmox ?")
    assert "Recent research" in context and "Proxmox 9" in context
    assert p._last_recall_count == 1
    p.shutdown()


def test_veille_errors_are_json(provider):
    assert "error" in _call(provider, "whoosh_veille_add", url="ftp://x", title="t", summary="s")


def _docs(tmp_path):
    root = tmp_path / "docs" / "acme"
    root.mkdir(parents=True)
    (root / "cgv.md").write_text("Les pénalités de retard ACME sont de 3 fois le taux légal.")
    return root


def test_admin_creates_and_indexes_a_collection(plugin, tmp_path):
    root = _docs(tmp_path)
    p = plugin.WhooshMemoryProvider()
    p.initialize("s", hermes_home=str(tmp_path), platform="cli")  # session locale = admin
    created = _call(p, "whoosh_collections", action="create", name="acme",
                    description="Contrats ACME", paths=[str(root)])
    assert created["scan"]["queued"]  # session principale : scan en arrière-plan
    p.on_session_end([])  # attend le scan en arrière-plan
    hits = _call(p, "whoosh_collection_search", query="pénalités")["results"]
    assert hits[0]["collection"] == "acme" and hits[0]["title"] == "cgv.md"
    listing = _call(p, "whoosh_collections", action="list")["collections"]
    assert listing[0]["documents"] == 1 and listing[0]["last_scan"]["indexed"] == 1
    assert "acme: Contrats ACME" in p.system_prompt_block()
    p.shutdown()


def test_telegram_user_needs_to_be_listed_as_admin(plugin, tmp_path):
    p = plugin.WhooshMemoryProvider()
    p.initialize("s", hermes_home=str(tmp_path), platform="telegram", user_id="42")
    p.on_turn_start(1, "crée une collection", author_id="42")
    assert "error" in _call(p, "whoosh_collections", action="create", name="acme", description="d")
    p.save_config({"admin_user_ids": "7, 42"}, str(tmp_path))
    assert _call(p, "whoosh_collections", action="create", name="acme", description="d")["name"]
    # tour suivant écrit par quelqu'un d'autre dans le même groupe : plus admin
    p.on_turn_start(2, "supprime-la", author_id="99")
    p._user_id = ""
    assert "error" in _call(p, "whoosh_collections", action="drop", name="acme", confirm="acme")
    p.shutdown()


def test_cron_agent_can_manage_but_not_drop(plugin, tmp_path):
    root = _docs(tmp_path)
    cron = plugin.WhooshMemoryProvider()
    cron.initialize("c", hermes_home=str(tmp_path), platform="cron", agent_context="cron")
    created = _call(cron, "whoosh_collections", action="create", name="acme",
                    description="Contrats ACME", paths=[str(root)], private=True)
    assert created["scan"]["indexed"] == 1  # hors session principale : scan immédiat
    added = _call(cron, "whoosh_collection_add", collection="acme", title="Note",
                  content="Renégociation prévue en janvier.", tags=["acme"])
    assert added["chunks"] == 1
    assert "admin" in _call(cron, "whoosh_collections", action="drop", name="acme",
                            confirm="acme")["error"]
    cron.shutdown()

    viewer = plugin.WhooshMemoryProvider()
    viewer.initialize("s", hermes_home=str(tmp_path), platform="telegram", user_id="5")
    assert _call(viewer, "whoosh_collections", action="list")["collections"] == []  # privée
    assert "inaccessible" in _call(viewer, "whoosh_collection_search", query="x",
                                   collections=["acme"])["error"]
    viewer.shutdown()


def test_drop_requires_confirmation(plugin, tmp_path):
    p = plugin.WhooshMemoryProvider()
    p.initialize("s", hermes_home=str(tmp_path), platform="cli")
    _call(p, "whoosh_collections", action="create", name="acme", description="d")
    assert "confirmation" in _call(p, "whoosh_collections", action="drop", name="acme")["error"]
    assert _call(p, "whoosh_collections", action="drop", name="acme", confirm="acme") == {
        "dropped": "acme"
    }
    p.shutdown()


def test_paths_outside_allowed_roots_are_refused(plugin, tmp_path):
    p = plugin.WhooshMemoryProvider()
    home = tmp_path / "home"
    home.mkdir()
    outside = _docs(tmp_path)
    p.initialize("s", hermes_home=str(home), platform="cli")
    res = _call(p, "whoosh_collections", action="create", name="acme", description="d",
                paths=[str(outside)])
    assert "hors des racines" in res["error"]
    p.save_config({"collections_allowed_roots": str(tmp_path / "docs")}, str(home))
    p.shutdown()
    p = plugin.WhooshMemoryProvider()
    p.initialize("s", hermes_home=str(home), platform="cli")
    assert _call(p, "whoosh_collections", action="create", name="acme", description="d",
                 paths=[str(outside)])["name"] == "acme"
    p.shutdown()


def test_recall_collections_in_prefetch(plugin, tmp_path):
    p = plugin.WhooshMemoryProvider()
    p.initialize("s", hermes_home=str(tmp_path), platform="cli")
    _call(p, "whoosh_collections", action="create", name="faq", description="FAQ", recall=True)
    _call(p, "whoosh_collection_add", collection="faq", title="Horaires",
          content="Le dépôt de Caen ouvre à 7 h 30.")
    context = p.prefetch("à quelle heure ouvre le dépôt de Caen ?")
    assert "Collection excerpts" in context and "7 h 30" in context
    p.shutdown()


def test_register_ships_the_bundled_skills(plugin, monkeypatch):
    import re

    import yaml

    seen = {}

    class Ctx(FakeCtx):
        def register_skill(self, name, path, description=""):
            seen[name] = (Path(path), description)

        def register_tool(self, name, toolset, schema, handler, **kwargs):
            pass

    module = sys.modules[plugin.WhooshMemoryProvider.__module__]
    monkeypatch.setattr(module.code_tools, "codemode_status", lambda *a, **k: {"enabled": True})
    plugin.register(Ctx())
    assert set(seen) == {"memoire", "faits", "recap", "collections", "photos", "veille",
                         "recherche-skills", "diagnostic", "code-mode"}
    for name, (path, description) in seen.items():
        assert re.fullmatch(r"[a-zA-Z0-9_-]+", name) and description
        text = path.read_text(encoding="utf-8")
        meta = yaml.safe_load(text.split("---")[1])
        assert meta["name"] == name == path.parent.name
        assert 20 < len(meta["description"]) <= 1024
        for related in meta["metadata"]["hermes"]["related_skills"]:
            assert related.split(":", 1)[1] in seen  # les liens pointent vers des skills livrés
        for other in re.findall(r"whoosh-memory:([a-z-]+)", text):
            assert other in seen, f"{name} cite un skill inconnu : {other}"
    seen.clear()
    monkeypatch.setattr(module.code_tools, "codemode_status", lambda *a, **k: {"enabled": False})
    plugin.register(Ctx())
    assert "code-mode" not in seen and "photos" in seen  # sans codemode : mode normal


def test_every_setting_text_has_an_english_translation(provider):
    from whoosh_memory.i18n import EN

    texts = set()
    for field in provider._all_settings():
        texts |= {field.get("label"), field.get("description")}
        texts |= set((field.get("choice_labels") or {}).values())
    for section in provider.tab_settings_schema():
        texts.add(section["title"])
    missing = sorted(t for t in texts - {None} if t not in EN and t.upper() != t)
    assert not missing, missing


def test_other_agents_messages_are_not_recalled_as_the_users(provider):
    """Dans un groupe, le message d'un autre bot n'est pas réinjecté comme un souvenir de
    l'utilisateur (l'agent confondait ses skills et consignes avec celles des autres)."""
    provider.sync_turn("J'utilise mon skill de traduction japonaise pour ça", "D'accord.",
                       session_id="g1", turn_author={"id": "99", "name": "Kenji", "is_bot": True})
    provider.on_session_end([])
    assert provider.prefetch("skill de traduction japonaise", session_id="s9") == ""
    provider._config["prefetch_bot_turns"] = True
    recalled = provider.prefetch("skill de traduction japonaise", session_id="s9")
    assert "another agent (Kenji), not the user, said" in recalled


def test_prefetch_skips_memories_sharing_a_single_common_word(provider):
    """Seuil de pertinence : une question sans rapport qui partage un seul mot courant avec des
    souvenirs (« sud ») n'injecte rien ; une question qui reprend le souvenir l'injecte."""
    for i in range(30):
        _call(provider, "whoosh_add", content=f"Le module {i} archive les fiches de la cour sud.")
    _call(provider, "whoosh_add", content="La base de préproduction est réinitialisée le dimanche.")
    later = {"session_id": "autre"}
    off_topic = "quelle est la capitale d'un pays de l'hémisphère sud ?"
    assert provider.prefetch(off_topic, **later) == ""
    assert "préproduction" in provider.prefetch("réinitialisation de la base de préproduction",
                                                **later)
    # L'outil de recherche de l'agent n'est pas filtré.
    assert _call(provider, "whoosh_search", query=off_topic)["results"]
    provider._config["prefetch_min_coverage"] = 0
    assert provider.prefetch(off_topic, **later)


def test_every_setting_is_in_exactly_one_group(plugin):
    p = plugin.WhooshMemoryProvider()
    groups = p.grouped_settings_schema("fr")
    keys = [f["key"] for g in groups for f in g["fields"]]
    assert sorted(keys) == sorted(f["key"] for f in p._all_settings())
    assert len(keys) == len(set(keys))
    by_area = {g["area"] for g in groups}
    assert by_area == {"settings", "vision"}
    vision = [f["key"] for g in groups if g["area"] == "vision" for f in g["fields"]]
    assert all(k.startswith(("vision_", "photos_")) for k in vision)
