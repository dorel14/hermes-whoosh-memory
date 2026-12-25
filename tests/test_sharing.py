"""Partage de collections entre agents et journal des accès (étape 6)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from whoosh_memory import access_log, sharing
from whoosh_memory.collections import Collections

pytest.importorskip("agent.memory_provider")


class FakeProfiles:
    """``hermes_cli.profiles`` réduit : ``default`` (racine) et les dossiers de profiles/."""

    def __init__(self, root: Path) -> None:
        self.root = root

    def list_profile_names(self):
        sub = self.root / "profiles"
        return ["default", *sorted(p.name for p in sub.iterdir())] if sub.is_dir() else [
            "default"]

    def get_profile_dir(self, name):
        return self.root if name == "default" else self.root / "profiles" / name


@pytest.fixture
def homes(tmp_path, monkeypatch, plugin):
    root = tmp_path / "hermes"
    lina = root / "profiles" / "lina"
    bob = root / "profiles" / "bob"
    for home in (root, lina, bob):
        (home / "whoosh-memory").mkdir(parents=True)
    docs = root / "docs"
    docs.mkdir()
    (docs / "recettes.md").write_text("# Tarte\nLa tarte aux pommes de grand-mère, four à 180.",
                                      encoding="utf-8")
    colls = Collections(root / "whoosh-memory" / "collections", allowed_roots=[root])
    colls.create("recettes", description="Recettes", paths=[str(docs)])
    colls.scan("recettes")
    colls.create("secret", description="Privé", paths=[str(docs)], private=True)
    colls.scan("secret")
    import importlib

    loaded = importlib.import_module(plugin.__name__ + ".whoosh_memory.sharing")
    for module in {sharing, loaded}:  # paquet des tests et paquet chargé comme Hermes
        monkeypatch.setattr(module, "_profiles_mod", lambda: FakeProfiles(root))
    return root, lina, bob, colls


def _share(root, colls, *, agents, names):
    (root / "whoosh-memory" / "config.json").write_text(json.dumps({"share_with": agents}))
    registry = colls._load()
    for name in names:
        registry[name]["shared"] = True
    colls._save(registry)


def test_incoming_needs_both_agent_and_collection(homes):
    root, lina, bob, colls = homes
    assert sharing.profile_name(lina) == "lina" and sharing.profile_name(root) == "default"
    _share(root, colls, agents=["lina"], names=[])
    assert sharing.incoming(lina) == []
    _share(root, colls, agents=["lina"], names=["recettes", "secret"])
    got = sharing.incoming(lina)
    assert [(s["agent"], s["collections"]) for s in got] == [("default", ["recettes"])]
    assert sharing.incoming(bob) == []


@pytest.fixture
def provider_of(plugin):
    made = []

    def make(home, **config):
        (home / "whoosh-memory" / "config.json").write_text(json.dumps(config))
        p = plugin.WhooshMemoryProvider()
        p.initialize("s", hermes_home=str(home), platform="telegram", user_name="David")
        made.append(p)
        return p

    yield make
    for p in made:
        p.shutdown()


def _call(p, tool, **args):
    return json.loads(p.handle_tool_call(tool, args))


def test_shared_collection_is_searchable_read_only_and_logged(homes, provider_of):
    root, lina, _bob, colls = homes
    _share(root, colls, agents=["lina"], names=["recettes"])
    p = provider_of(lina)
    listed = _call(p, "whoosh_collections", action="list")["collections"]
    assert [c["name"] for c in listed] == ["default/recettes"] and listed[0]["read_only"]
    hits = _call(p, "whoosh_collection_search", query="tarte pommes")["results"]
    assert hits and hits[0]["collection"] == "default/recettes"
    assert hits[0]["shared_from"] == "default"
    assert "error" in _call(p, "whoosh_collection_search", query="x",
                            collections=["default/secret"])
    assert "lecture seule" in _call(p, "whoosh_collection_add", collection="default/recettes",
                                    title="t", content="c")["error"]
    # Journal de l'agent qui lit, et journal du propriétaire (accès entrant).
    mine = access_log.read(lina / "whoosh-memory")
    assert mine["entries"][0]["agent"] == "lina"
    owner = access_log.read(root / "whoosh-memory", direction="in")
    assert owner["total"] == 1 and owner["entries"][0]["agent"] == "lina"
    assert owner["entries"][0]["target"] == "recettes" and owner["entries"][0]["count"] >= 1
    # Le partage retiré, la collection disparaît (après le cache de 30 s).
    _share(root, colls, agents=[], names=[])
    p._shared.invalidate()
    assert _call(p, "whoosh_collections", action="list")["collections"] == []


def test_access_log_masks_secrets_and_can_be_disabled(homes, provider_of):
    _root, lina, bob, _colls = homes
    p = provider_of(lina)
    _call(p, "whoosh_search", query="mon token sk-ant-api03-ABCDEFGHIJKLMNOPQRSTUVWX12345678")
    entry = access_log.read(lina / "whoosh-memory")["entries"][0]
    assert entry["action"] == "whoosh_search" and "ABCDEFGHIJKLMNOP" not in entry["query"]
    q = provider_of(bob, access_log=False)
    _call(q, "whoosh_search", query="rien")
    assert access_log.read(bob / "whoosh-memory")["total"] == 0


def test_log_rotates(tmp_path, monkeypatch):
    monkeypatch.setattr(access_log, "MAX_BYTES", 300)
    for i in range(20):
        access_log.write(tmp_path, {"agent": "a", "action": "whoosh_search", "query": f"q{i}"})
    assert (tmp_path / "access.1.jsonl").exists()
    page = access_log.read(tmp_path, limit=5)
    assert page["entries"][0]["query"] == "q19" and len(page["entries"]) == 5


def test_dashboard_sharing_routes(homes, monkeypatch):
    pytest.importorskip("fastapi")
    pytest.importorskip("httpx")
    import importlib.util

    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    root, lina, _bob, _colls = homes
    monkeypatch.setenv("WHOOSH_MEMORY_DASHBOARD_HOME", str(root))
    spec = importlib.util.spec_from_file_location(
        "whoosh_dash_sharing", Path(__file__).resolve().parents[1] / "dashboard" / "plugin_api.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module._sharing(), "_profiles_mod", lambda: FakeProfiles(root))
    app = FastAPI()
    app.include_router(module.router, prefix="/api")
    c = TestClient(app)
    got = c.get("/api/sharing").json()
    assert got["profile"] == "default" and got["profiles"] == ["bob", "lina"]
    assert c.put("/api/sharing", json={"share_with": ["inconnu"]}).status_code == 400
    assert c.put("/api/sharing", json={"share_with": ["lina"]}).json()["share_with"] == ["lina"]
    assert c.put("/api/sharing/collections/secret", json={"shared": True}).status_code == 400
    assert c.put("/api/sharing/collections/recettes", json={"shared": True}).json()["shared"]
    got = c.get("/api/sharing").json()
    assert got["share_with"] == ["lina"]
    assert [x["name"] for x in got["collections"] if x["shared"]] == ["recettes"]
    assert [s["agent"] for s in sharing.incoming(lina)] == ["default"]
    access_log.write(root / "whoosh-memory", {"agent": "lina", "action": "whoosh_search",
                                              "direction": "in", "query": "tarte"})
    log = c.get("/api/access-log?direction=in").json()
    assert log["total"] == 1 and log["agents"] == ["lina"]
