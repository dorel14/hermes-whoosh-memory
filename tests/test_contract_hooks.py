"""Crochets du contrat Hermes : compression, délégation, renommage d'un agent."""

from __future__ import annotations

import json

import pytest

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


def test_pre_compress_gives_durable_memories_only(provider):
    _call(provider, "whoosh_add", title="Serveur", content="Le NAS de David est un Synology DS920.")
    provider.sync_turn("le NAS fait du bruit", "Je note.")
    provider._flush()
    out = provider.on_pre_compress([{"role": "user", "content": "Mon NAS Synology fait du bruit"},
                                    {"role": "assistant", "content": "D'accord"}])
    assert "Synology DS920" in out and "Je note" not in out
    assert provider.on_pre_compress([{"role": "user", "content": "ok"}]) == ""
    provider._config["pre_compress_hints"] = False
    assert provider.on_pre_compress([{"role": "user", "content": "NAS Synology"}]) == ""


def test_delegation_is_remembered(provider):
    provider.on_delegation("Comparer les prix des NAS 4 baies", "Le DS923+ est le moins cher.",
                           child_session_id="child-1")
    provider._flush()
    hits = _call(provider, "whoosh_search", query="NAS 4 baies moins cher")["results"]
    assert hits and hits[0]["doc_id"].startswith("delegation:")
    provider._config["index_delegations"] = False
    provider.on_delegation("autre", "rien")
    provider._flush()
    assert not _call(provider, "whoosh_search", query="autre rien")["results"]


def test_profile_rename_updates_share_lists(tmp_path, plugin, monkeypatch):
    import importlib

    root = tmp_path / "hermes"
    for name in ("default", "bob", "lina2"):
        home = root if name == "default" else root / "profiles" / name
        (home / "whoosh-memory").mkdir(parents=True)
    (root / "whoosh-memory" / "config.json").write_text(json.dumps(
        {"shares": {"lina": ["facts"], "bob": ["entities"]}}))
    (root / "profiles" / "bob" / "whoosh-memory" / "config.json").write_text(
        json.dumps({"share_with": ["lina", "default"], "share_facts": True, "top_k": 3}))

    class Fake:
        def list_profile_names(self):
            return ["default", "bob", "lina2"]

        def get_profile_dir(self, name):
            return root if name == "default" else root / "profiles" / name

    loaded = importlib.import_module(plugin.__name__ + ".whoosh_memory.sharing")
    monkeypatch.setattr(loaded, "_profiles_mod", lambda: Fake())
    plugin.WhooshMemoryProvider().on_profile_renamed("lina", "lina2",
                                                     str(root / "profiles" / "lina2"))
    cfg = json.loads((root / "whoosh-memory" / "config.json").read_text())
    assert cfg["shares"] == {"bob": ["entities"], "lina2": ["facts"]}
    bob = json.loads((root / "profiles" / "bob" / "whoosh-memory" / "config.json").read_text())
    assert bob["shares"] == {"default": ["facts"], "lina2": ["facts"]}  # ancien format converti
