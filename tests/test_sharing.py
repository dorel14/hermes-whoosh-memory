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
    items = ["coll:" + n for n in names]
    (root / "whoosh-memory" / "config.json").write_text(
        json.dumps({"shares": {a: items for a in agents if items}}))


def test_what_to_whom_is_per_agent(homes):
    root, lina, bob, colls = homes
    (root / "whoosh-memory" / "config.json").write_text(json.dumps(
        {"shares": {"lina": ["coll:recettes"], "bob": ["facts"]}}))
    assert [(s["agent"], s["collections"]) for s in sharing.incoming(lina)] == [
        ("default", ["recettes"])]
    assert sharing.incoming(bob) == []  # faits sans base de faits : rien


def test_legacy_format_is_read_and_converted(homes):
    root, lina, _bob, colls = homes
    (root / "whoosh-memory" / "config.json").write_text(json.dumps(
        {"share_with": ["lina", "bob"], "share_facts": True}))
    registry = colls._load()
    registry["recettes"]["shared"] = True
    registry["secret"]["shared"] = True  # privée : ignorée
    colls._save(registry)
    config = json.loads((root / "whoosh-memory" / "config.json").read_text())
    assert sharing.shares_of({**config, "shares": {}}, colls._load()) == {
        "bob": ["coll:recettes", "facts"], "lina": ["coll:recettes", "facts"]}
    assert [s["collections"] for s in sharing.incoming(lina)] == [["recettes"]]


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
    config = root / "whoosh-memory" / "config.json"
    config.write_text(json.dumps({"share_with": ["lina"], "share_facts": True}))
    assert c.get("/api/sharing").json()["shares"] == {"lina": ["facts"]}  # ancien format lu
    bad = ({"shares": {"inconnu": ["facts"]}}, {"shares": {"lina": ["coll:secret"]}},
           {"shares": {"lina": ["coll:absente"]}}, {"shares": {"lina": ["tout"]}},
           {"shares": ["lina"]})
    for body in bad:
        assert c.put("/api/sharing", json=body).status_code == 400, body
    want = {"lina": ["coll:recettes", "facts"], "bob": ["entities"]}
    assert c.put("/api/sharing", json={"shares": want}).json()["shares"] == {
        "bob": ["entities"], "lina": ["coll:recettes", "facts"]}
    saved = json.loads(config.read_text())
    assert "share_with" not in saved and "share_facts" not in saved  # ancien format retiré
    got = c.get("/api/sharing").json()
    assert got["shares"]["lina"] == ["coll:recettes", "facts"]
    assert [x["name"] for x in got["collections"] if x["private"]] == ["secret"]
    assert [s["agent"] for s in sharing.incoming(lina)] == ["default"]
    access_log.write(root / "whoosh-memory", {"agent": "lina", "action": "whoosh_search",
                                              "direction": "in", "query": "tarte"})
    log = c.get("/api/access-log?direction=in").json()
    assert log["total"] == 1 and log["agents"] == ["lina"]


def _owner_memory(root):
    """Faits et entités du propriétaire (profil default) : un de l'utilisateur 42, un d'un autre."""
    from whoosh_memory.entities import EntityStore
    from whoosh_memory.facts import FactStore

    db = root / "whoosh-memory" / "facts.db"
    facts = FactStore(db)
    for text, attr, uid in (("Préfère le thé vert.", "boisson", "42"),
                            ("Habite à Lyon.", "ville", "99")):
        facts.upsert({"text": text, "kind": "preference", "subject": "user", "attribute": attr,
                      "certainty": "stated"}, sources=["t1"], meta={"user_id": uid})
    ents = EntityStore(db)
    ents.record([{"name": "Lina", "type": "person", "aliases": []},
                 {"name": "whoosh-ng", "type": "project", "aliases": []}],
                [{"source": "Lina", "relation": "travaille sur", "target": "whoosh-ng"}],
                sources=["t1"], meta={"user_id": "42"})
    return db


def test_facts_and_entities_shared_by_owner_choice(homes, plugin):
    root, lina, _bob, _colls = homes
    db = _owner_memory(root)
    config = root / "whoosh-memory" / "config.json"
    config.write_text(json.dumps({"shares": {"lina": []}}))
    (lina / "whoosh-memory" / "config.json").write_text(json.dumps(
        {"facts_extraction": False, "entities_extraction": False}))
    p = plugin.WhooshMemoryProvider()
    p.initialize("s", hermes_home=str(lina), platform="telegram", user_id="42",
                 user_name="David")
    try:
        # Rien de coché chez le propriétaire : rien de partagé, outils masqués.
        assert "error" in _call(p, "whoosh_facts", action="list")
        names = {t["name"] for t in p.get_tool_schemas()}
        assert not {"whoosh_facts", "whoosh_entities"} & names
        config.write_text(json.dumps({"shares": {"lina": ["facts", "entities"]}}))
        p._shared.invalidate()
        names = {t["name"] for t in p.get_tool_schemas()}
        assert {"whoosh_facts", "whoosh_entities"} <= names
        got = _call(p, "whoosh_facts", action="list")
        # Seulement ce que les règles de visibilité de Lina autorisent (utilisateur 42).
        assert [f["text"] for f in got["facts"]] == ["Préfère le thé vert."]
        fact = got["facts"][0]
        assert fact["agent"] == "default" and fact["id"].startswith("default/")
        assert "lecture seule" in _call(p, "whoosh_facts", action="retract",
                                        id=fact["id"])["error"]
        hist = _call(p, "whoosh_facts", action="history", id=fact["id"])["facts"]
        assert [f["text"] for f in hist] == ["Préfère le thé vert."]
        ents = _call(p, "whoosh_entities", action="list")["entities"]
        assert {e["name"] for e in ents} == {"Lina", "whoosh-ng"}
        assert all(e["agent"] == "default" for e in ents)
        shown = _call(p, "whoosh_entities", action="show", name="Lina")
        assert shown["relations"] and "travaille sur" in shown["relations"][0]
        path = _call(p, "whoosh_entities", action="path", name="Lina", to="whoosh-ng")
        assert path["path"]
        assert "lecture seule" in _call(p, "whoosh_entities", action="delete",
                                        id=ents[0]["id"])["error"]
        # Chaque accès est noté chez le propriétaire ; sa base n'a pas été modifiée.
        owner = access_log.read(root / "whoosh-memory", direction="in")
        assert {e["action"] for e in owner["entries"]} == {"whoosh_facts", "whoosh_entities"}
        assert all(e["agent"] == "lina" for e in owner["entries"])
        import sqlite3

        with sqlite3.connect(db) as conn:
            row = conn.execute("SELECT COUNT(*) FROM facts WHERE status='active'").fetchone()
        assert row[0] == 2
    finally:
        p.shutdown()


def test_read_only_store_refuses_writes(tmp_path):
    from whoosh_memory.facts import FactStore

    db = tmp_path / "facts.db"
    FactStore(db).upsert({"text": "x", "kind": "fact", "subject": "user", "attribute": "a",
                          "certainty": "stated"}, sources=["t"], meta={})
    ro = FactStore(db, readonly=True)
    assert len(ro.active()) == 1
    import sqlite3

    with pytest.raises(sqlite3.OperationalError):
        ro.retract(ro.active()[0]["id"])
    assert not FactStore(tmp_path / "absent.db", readonly=True).path.exists()
