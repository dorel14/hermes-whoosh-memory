"""Routes de l'onglet dashboard : parcours des dossiers, collections, indexation."""

from __future__ import annotations

import importlib.util
import json
import time
from pathlib import Path

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def client(tmp_path, monkeypatch):
    home = tmp_path / "home"
    photos = home / "photos" / "lina"
    photos.mkdir(parents=True)
    (photos / "plage.jpg").write_bytes(b"\xff\xd8plage")
    (photos / "neige.jpg").write_bytes(b"\xff\xd8neige")
    (home / "photos" / ".cache").mkdir()
    (tmp_path / "outside").mkdir()
    monkeypatch.setenv("WHOOSH_MEMORY_DASHBOARD_HOME", str(home))
    (home / "config.yaml").write_text("display:\n  language: fr\n", encoding="utf-8")
    spec = importlib.util.spec_from_file_location(
        "whoosh_dash_api", ROOT / "dashboard" / "plugin_api.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    app = FastAPI()
    app.include_router(module.router, prefix="/api/plugins/whoosh-memory")
    c = TestClient(app)
    c.module = module
    c.home = home
    c.outside = tmp_path / "outside"
    return c


def _wait(client, name):
    for _ in range(100):
        listing = client.get("/api/plugins/whoosh-memory/collections").json()["collections"]
        entry = next(c for c in listing if c["name"] == name)
        if not entry["running"] and entry.get("last_scan"):
            return entry
        time.sleep(0.05)
    raise AssertionError("scan non terminé")


def test_manifest_points_to_existing_files():
    manifest = json.loads((ROOT / "dashboard" / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["name"] == "whoosh-memory"
    assert (ROOT / "dashboard" / manifest["entry"]).is_file()
    assert (ROOT / "dashboard" / manifest["api"]).is_file()


def test_browse_lists_roots_dirs_and_images(client):
    base = "/api/plugins/whoosh-memory/browse"
    roots = client.get(base).json()
    assert roots["dirs"][0]["path"] == str(client.home.resolve())
    top = client.get(base, params={"path": str(client.home / "photos")}).json()
    assert [d["name"] for d in top["dirs"]] == ["lina"]  # dossiers cachés ignorés
    lina = client.get(base, params={"path": str(client.home / "photos" / "lina")}).json()
    assert lina["images"] == 2 and lina["sample"] == ["neige.jpg", "plage.jpg"]
    assert lina["parent"] == str((client.home / "photos").resolve())
    assert client.get(base, params={"path": str(client.outside)}).status_code == 403
    thumb = client.get("/api/plugins/whoosh-memory/thumb",
                       params={"path": str(client.home / "photos" / "lina" / "plage.jpg")})
    assert thumb.status_code == 200 and thumb.content.startswith(b"\xff\xd8")
    secret = client.home / "secret.txt"
    secret.write_text("x")
    assert client.get("/api/plugins/whoosh-memory/thumb",
                      params={"path": str(secret)}).status_code == 404


def test_create_index_update_drop_photo_collection(client, monkeypatch):
    calls = []

    def fake_describer(config, home, entry):
        def describe(path, fields):
            calls.append((path, entry.get("prompt")))
            return {"niveau": "soft", "description_courte": Path(path).stem}, "fake"
        return describe, []

    _collections, _config, photo_jobs, _index = client.module._engine()
    monkeypatch.setattr(photo_jobs, "make_describer", fake_describer)
    api = "/api/plugins/whoosh-memory/collections"
    res = client.post(api, json={
        "name": "lina", "description": "Photos de Lina", "kind": "photos",
        "paths": [str(client.home / "photos" / "lina")],
        "photo_schema": {"niveau": "soft / nsfw", "description_courte": "phrase"},
        "prompt": "Lina est un agent IA.", "prompt_mode": "complete",
    })
    assert res.status_code == 200, res.text
    assert res.json()["prompt"] == "Lina est un agent IA."
    assert client.post(f"{api}/lina/index", json={"limit": 1}).json()["queued"]
    entry = _wait(client, "lina")
    assert entry["last_scan"]["described"] == 1 and entry["last_scan"]["pending"] == 1
    client.post(f"{api}/lina/index", json={})
    entry = _wait(client, "lina")
    assert entry["documents"] == 2 and len(calls) == 2
    # changer la consigne relance les descriptions
    upd = client.patch(f"{api}/lina", json={"prompt": "Autre consigne"})
    assert upd.status_code == 200 and upd.json()["prompt"] == "Autre consigne"
    client.post(f"{api}/lina/index", json={})
    entry = _wait(client, "lina")
    assert len(calls) == 4 and calls[-1][1] == "Autre consigne"
    bad = client.patch(f"{api}/lina", json={"photo_schema": {"niveau": "texte libre"}})
    assert bad.status_code == 400 and "changement de type" in bad.json()["detail"]
    assert client.delete(f"{api}/lina").status_code == 400  # confirmation manquante
    assert client.delete(f"{api}/lina", params={"confirm": "lina"}).json() == {"dropped": "lina"}


def test_create_errors_are_400(client):
    api = "/api/plugins/whoosh-memory/collections"
    res = client.post(api, json={"name": "x y", "description": "d"})
    assert res.status_code == 400 and "nom invalide" in res.json()["detail"]
    res = client.post(api, json={"name": "lina", "description": "d", "kind": "photos"})
    assert res.status_code == 400
    res = client.post(
        api, json={"name": "docs", "description": "d", "paths": [str(client.outside)]}
    )
    assert res.status_code == 400 and "hors des racines" in res.json()["detail"]


def test_status_reports_indexes_and_jobs(client):
    progress = client.module._progress_mod()
    progress.Progress(client.home / "whoosh-memory", "skills", "Index des skills").start(5)
    data = client.get("/api/plugins/whoosh-memory/status").json()
    assert set(data["indexes"]) == {"memory", "skills", "veille"}
    assert data["jobs"][0]["job"] == "skills" and data["jobs"][0]["state"] == "running"


def test_status_details_hermes_memory_and_sync(client):
    folder = client.home / "memories"
    folder.mkdir()
    (folder / "MEMORY.md").write_text("Le NAS est un Synology\n§\nLina tourne sur la VM Oracle",
                                      encoding="utf-8")
    (client.home / "config.yaml").write_text(
        "display:\n  language: fr\nmemory:\n  memory_char_limit: 3000\n", encoding="utf-8")
    detail = client.get("/api/plugins/whoosh-memory/status").json()["memory"]
    assert detail["files"]["memory"] == {"file": "MEMORY.md", "exists": True, "entries": 2,
                                         "chars": 53, "limit": 3000}
    assert detail["files"]["user"]["exists"] is False and detail["files"]["user"]["limit"] == 1375
    res = client.post("/api/plugins/whoosh-memory/memory/sync").json()
    assert res["added"] == 2 and res["archived"] == 0
    (folder / "MEMORY.md").write_text("Lina tourne sur la VM Oracle", encoding="utf-8")
    res = client.post("/api/plugins/whoosh-memory/memory/sync").json()
    assert res["archived"] == 1 and res["unchanged"] == 1
    index = client.get("/api/plugins/whoosh-memory/status").json()["memory"]["index"]
    assert index["memory"] == {"memory": 1, "user": 0}
    assert index["archives"] == {"memory": 1, "user": 0}
    assert index["documents"] == 2 and index["disk_bytes"] > 0


def test_status_reports_codemode(client, monkeypatch):
    code_tools = client.module._code_tools()
    monkeypatch.setattr(code_tools, "_raw_config", lambda: {"plugins": {"enabled": []}})
    data = client.get("/api/plugins/whoosh-memory/status").json()
    assert data["codemode"]["enabled"] is False and "codemode" in data["codemode"]["hint"]
    res = client.post("/api/plugins/whoosh-memory/codemode/connect")
    assert res.status_code == 400


def test_codemode_restart_required_in_dashboard(client, monkeypatch):
    code_tools = client.module._code_tools()
    monkeypatch.setattr(code_tools, "_raw_config", lambda: {"plugins": {"enabled": ["codemode"]}})
    runtime = client.home / "whoosh-memory" / "runtime.json"
    runtime.parent.mkdir(parents=True, exist_ok=True)
    runtime.write_text('{"codemode_tools": []}', encoding="utf-8")
    status = client.get("/api/plugins/whoosh-memory/status").json()["codemode"]
    assert status["restart_required"] is True
    assert client.post("/api/plugins/whoosh-memory/codemode/connect").status_code == 409


def test_settings_tab(client, monkeypatch):
    import sys
    import types

    api = "/api/plugins/whoosh-memory/settings"
    data = client.get(api).json()
    ids = [s["id"] for s in data["sections"]]
    assert ids == ["vision", "collections", "chat"]
    assert data["values"]["recall_indicator"] is False
    assert data["values"]["vision_backend"] == "none" and data["secrets"] == {"vision_token": False}
    assert "vision_token" not in data["values"]
    ok = client.put(api, json={"values": {"vision_backend": "openai", "photos_batch_size": "50",
                                          "vision_openai_json_mode": "false"}})
    assert ok.status_code == 200, ok.text
    stored = json.loads((client.home / "whoosh-memory" / "config.json").read_text())
    assert stored["vision_backend"] == "openai" and stored["photos_batch_size"] == 50
    assert stored["vision_openai_json_mode"] is False
    assert client.put(api, json={"values": {"index_sessions": False}}).status_code == 200
    stored = json.loads((client.home / "whoosh-memory" / "config.json").read_text())
    assert stored["index_sessions"] is False  # tous les réglages s'enregistrent depuis la page
    assert client.put(api, json={"values": {"inconnu": 1}}).status_code == 400
    grouped = client.get(api, params={"view": "all"}).json()
    areas = {s["id"]: s["area"] for s in grouped["sections"]}
    assert areas["recall"] == "settings" and areas["vision-mcp"] == "vision"
    recall = next(s for s in grouped["sections"] if s["id"] == "recall")
    assert "recall_indicator" in [f["key"] for f in recall["fields"]]
    assert grouped["values"]["index_sessions"] is False
    assert client.put(api, json={"values": {"vision_backend": "autre"}}).status_code == 400
    assert client.put(api, json={"values": {"photos_batch_size": 0}}).status_code == 400
    assert client.put(api, json={"values": {"vision_token": "x"}}).status_code == 400

    saved = {}
    fake = types.ModuleType("hermes_cli.config")
    fake.save_env_value = lambda key, value: saved.__setitem__(key, value)
    fake.remove_env_value = lambda key: saved.pop(key, None) is not None
    monkeypatch.setitem(sys.modules, "hermes_cli", types.ModuleType("hermes_cli"))
    monkeypatch.setitem(sys.modules, "hermes_cli.config", fake)
    res = client.put(api, json={"secrets": {"vision_token": "s3cret"}}).json()
    assert res["secrets"] == ["vision_token"] and saved == {"WHOOSH_MEMORY_VISION_TOKEN": "s3cret"}
    assert "s3cret" not in (client.home / "whoosh-memory" / "config.json").read_text()
    client.put(api, json={"clear_secrets": ["vision_token"]})
    assert saved == {}


def test_create_veille_collection_from_dashboard(client):
    api = "/api/plugins/whoosh-memory/collections"
    res = client.post(api, json={"name": "tendances", "description": "Tendances IA",
                                 "kind": "veille", "settings": {"prefetch": True}})
    assert res.status_code == 200, res.text
    listing = client.get(api).json()
    entry = next(c for c in listing["collections"] if c["name"] == "tendances")
    assert entry["kind"] == "veille" and entry["settings"]["prefetch"] is True
    assert entry["documents"] == 0 and listing["veille_defaults"]["max_age_days"] == 180.0
    upd = client.patch(f"{api}/tendances", json={"settings": {"max_age_days": 30}})
    assert upd.json()["settings"]["max_age_days"] == 30.0


def test_background_scan_keeps_the_request_profile(client, tmp_path, monkeypatch):
    """La requête est rattachée au profil par une variable de contexte : le thread la garde."""
    import contextvars

    other = tmp_path / "profil-lina"
    (other / "docs").mkdir(parents=True)
    (other / "docs" / "note.md").write_text("Note du profil lina.", encoding="utf-8")
    scope: contextvars.ContextVar = contextvars.ContextVar("home", default=client.home)
    monkeypatch.setattr(client.module, "_home", lambda: scope.get())
    token = scope.set(other)
    try:
        colls, _cfg = client.module._collections()
        colls.create("notes", description="Notes", paths=[str(other / "docs")], kind="files")
        assert client.module.index_collection("notes", {})["queued"]
    finally:
        scope.reset(token)
    job = client.module._jobs[f"{other}:notes"]
    job.join(10)
    data = json.loads((other / "whoosh-memory" / "collections" / "registry.json").read_text())
    assert data["notes"]["last_scan"]["indexed"] == 1
    assert not (client.home / "whoosh-memory" / "collections" / "notes").exists()


def test_thumb_json_for_desktop(client):
    res = client.get("/api/plugins/whoosh-memory/thumb.json",
                     params={"path": str(client.home / "photos" / "lina" / "plage.jpg")})
    assert res.status_code == 200
    assert res.json()["data_url"].startswith("data:image/")
    out = client.get("/api/plugins/whoosh-memory/thumb.json",
                     params={"path": str(client.outside / "x.jpg")})
    assert out.status_code == 403


def test_language_follows_the_page_then_hermes(client):
    """lang= de la page, sinon display.language de Hermes ; anglais pour toute autre langue."""
    api = "/api/plugins/whoosh-memory"
    bad = {"name": "x y", "description": "d"}
    assert "nom invalide" in client.post(api + "/collections", json=bad).json()["detail"]
    en = client.post(api + "/collections?lang=en", json=bad).json()["detail"]
    assert en.startswith("invalid name")
    de = client.post(api + "/collections?lang=de-DE", json=bad).json()["detail"]
    assert de == en
    sections = client.get(api + "/settings?lang=en").json()["sections"]
    assert sections[0]["title"] == "Vision model (photos)"
    assert client.get(api + "/settings").json()["profile"]
    backend = sections[0]["fields"][0]
    assert backend["label"] == "Vision model" and backend["choice_labels"]["mcp"] == "MCP server"
    fields = client.get(api + "/collections?lang=en").json()["veille_fields"]
    url = next(f for f in fields if f["name"] == "url")
    assert url["filled_by"] == "agent" and url["description"].startswith("Source address")
    missing = client.get(api + "/thumb.json",
                         params={"path": str(client.home / "x.jpg"), "lang": "en"})
    assert missing.json()["detail"] == "image not found"


def test_skills_are_indexed_from_the_page(client, monkeypatch):
    """Sans conversation, l'ouverture de la page construit l'index des skills ; le bouton le met
    à jour et affiche toujours l'avancement, même quand rien n'a changé."""
    skill = client.home / "skills" / "outils" / "rapport"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text(
        "---\nname: rapport\ndescription: Écrire un rapport.\n---\n# Rapport\nÉtapes.\n",
        encoding="utf-8")
    api = "/api/plugins/whoosh-memory"
    client.get(api + "/status")
    job = client.module._jobs[f"{client.home}:skills"]
    job.join(20)
    status = client.get(api + "/status").json()
    assert status["indexes"]["skills"] >= 1
    assert next(j for j in status["jobs"] if j["job"] == "skills")["state"] == "done"
    # rien de nouveau : le bouton l'indique quand même
    (client.home / "whoosh-memory" / "progress" / "skills.json").unlink()
    res = client.post(api + "/skills/index", json={}).json()
    assert res["queued"] or res["running"]
    client.module._jobs[f"{client.home}:skills"].join(20)
    job = next(j for j in client.get(api + "/status").json()["jobs"] if j["job"] == "skills")
    assert job["state"] == "done" and job["result"]["indexed"] == 0


def test_skills_index_can_be_disabled(client):
    cfg = client.home / "whoosh-memory" / "config.json"
    cfg.parent.mkdir(parents=True, exist_ok=True)
    cfg.write_text(json.dumps({"skills_index": False}), encoding="utf-8")
    res = client.post("/api/plugins/whoosh-memory/skills/index", json={})
    assert res.status_code == 400 and "désactivé" in res.json()["detail"]


def test_schema_templates(client):
    base = "/api/plugins/whoosh-memory"
    data = client.get(base + "/collections").json()
    assert any(t["id"] == "builtin:contacts" for t in data["templates"])
    saved = client.post(base + "/templates", json={
        "title": "Tenues", "kind": "photos", "prompt": "Décris la tenue.",
        "schema": {"fields": [{"name": "tenue", "type": "text"}]}}).json()
    assert saved["id"] == "tenues"
    listed = client.get(base + "/collections").json()["templates"]
    mine = [t for t in listed if t["source"] == "user"]
    assert mine[0]["prompt"] == "Décris la tenue."
    bad = client.post(base + "/templates", json={"title": "x", "kind": "photos", "schema": {}})
    assert bad.status_code == 400
    assert client.delete(base + "/templates/builtin:contacts").status_code == 400
    assert client.delete(base + "/templates/tenues").json() == {"deleted": "tenues"}
    shared = client.post(base + "/templates", json={  # partage désactivé par défaut
        "title": "Commun", "kind": "records", "scope": "shared", "schema": {"a": "x"}})
    assert shared.status_code == 400 and "templates_shared" in shared.json()["detail"]
    assert client.get(base + "/collections").json()["templates_shared"] is False


def test_status_reports_dependencies(client):
    deps = client.get("/api/plugins/whoosh-memory/status").json()["dependencies"]
    assert deps["ok"] is True and deps["whoosh_ng"]


def test_collection_preview_test_and_redescribe(client, monkeypatch):
    calls = []

    def fake_describer(config, home, entry):
        def describe(path, fields):
            calls.append(path)
            lieu = "extérieur" if "plage" in path else "indéterminé"
            return {"lieu": lieu, "description": Path(path).stem}, "fake"
        return describe, []

    _collections, _config, photo_jobs, _index = client.module._engine()
    monkeypatch.setattr(photo_jobs, "make_describer", fake_describer)
    api = "/api/plugins/whoosh-memory/collections"
    folder = client.home / "photos" / "lina"
    res = client.post(api, json={
        "name": "vacances", "description": "Photos", "kind": "photos", "paths": [str(folder)],
        "schema": {"fields": [
            {"name": "lieu", "type": "choice", "values": ["intérieur", "extérieur", "indéterminé"]},
            {"name": "description", "type": "text"}]},
    })
    assert res.status_code == 200, res.text
    client.post(f"{api}/vacances/index", json={})
    _wait(client, "vacances")

    preview = client.get(f"{api}/vacances/preview").json()
    assert preview["total"] == 2 and preview["with_problems"] == 1
    assert preview["distribution"]["lieu"] == {"extérieur": 1, "indéterminé": 1}
    flagged = client.get(f"{api}/vacances/preview", params={"problems": True}).json()
    neige = flagged["items"][0]
    assert neige["title"] == "neige.jpg" and neige["problems"][0]["issue"] == "undetermined"
    detail = client.get(f"{api}/vacances/item", params={"path": neige["path"]}).json()
    assert detail["model"] == "fake" and "indéterminé" in detail["raw"]
    assert client.get(f"{api}/vacances/preview", params={"field": "nope"}).status_code == 400

    tested = client.post(f"{api}/vacances/test", json={"path": str(folder / "plage.jpg")}).json()
    assert tested["values"]["lieu"] == "extérieur" and tested["problems"] == []
    assert client.post(f"{api}/vacances/test",
                       json={"path": str(client.outside)}).status_code in (403, 404)

    before = len(calls)
    out = client.post(f"{api}/vacances/redescribe", json={"path": neige["path"]}).json()
    assert out["forgotten"] is True
    for _ in range(100):
        if len(calls) > before:
            break
        time.sleep(0.05)
    _wait(client, "vacances")
    assert calls[-1] == neige["path"] and len(calls) == before + 1


def test_recall_test_endpoint(client):
    api = "/api/plugins/whoosh-memory/recall/test"
    assert client.post(api, json={"query": ""}).status_code == 400
    out = client.post(api, json={"query": "rendez-vous chez le médecin"}).json()
    assert out["mode"] == "blocks" and "memory" in out["weights"]
    assert isinstance(out["unified"]["lines"], list) and "block" in out
    assert any(t["term"] for t in out["expanded_terms"])  # médecin → docteur, toubib


def test_work_notes_endpoint(client):
    log = client.home / "whoosh-memory" / "notes.jsonl"
    log.parent.mkdir(parents=True, exist_ok=True)
    log.write_text(
        '{"type": "note", "session": "s", "n": 1, "id": "explicit:a", "source": "memory", '
        '"quote": "q", "at": 1}\n{"type": "verdict", "session": "s", "n": 1, "verdict": "used"}\n',
        encoding="utf-8")
    out = client.get("/api/plugins/whoosh-memory/notes").json()
    assert out["notes"][0]["verdict"] == "used" and out["verdicts"] == {"used": 1}


def test_preview_marks_sensitive_photos(client, monkeypatch):
    def fake_describer(config, home, entry):
        def describe(path, fields):
            return {"niveau": "nsfw" if "neige" in path else "commun"}, "fake"
        return describe, []

    _c, _cfg, photo_jobs, _i = client.module._engine()
    monkeypatch.setattr(photo_jobs, "make_describer", fake_describer)
    api = "/api/plugins/whoosh-memory/collections"
    folder = client.home / "photos" / "lina"
    client.post(api, json={"name": "perso", "description": "Photos", "kind": "photos",
                           "paths": [str(folder)], "schema": {"fields": [
                               {"name": "niveau", "type": "choice",
                                "values": ["commun", "nsfw", "indéterminé"]}]}})
    client.post(f"{api}/perso/index", json={})
    _wait(client, "perso")
    out = client.get(f"{api}/perso/preview").json()
    assert out["sensitive_display"] == "blur"
    assert {i["title"]: i["sensitive"] for i in out["items"]} == {"neige.jpg": True,
                                                                 "plage.jpg": False}
    tested = client.post(f"{api}/perso/test", json={"path": str(folder / "neige.jpg")}).json()
    assert tested["sensitive"] is True


def test_vision_mcp_tools_lists_server_tools(client, monkeypatch):
    import importlib

    vision = importlib.import_module(f"{client.module._PKG}.vision")
    seen = {}

    class Fake:
        def list_tools(self):
            return [{"name": "caption_image", "description": "Légende", "params": [
                {"name": "image", "type": "string", "required": True}],
                "image_arg_guess": "image"}]

    def build(config, home):
        seen.update(config)
        if config.get("vision_mcp_server") == "down":
            raise vision.VisionError("connexion refusée")
        return Fake()

    monkeypatch.setattr(vision, "build_backend", build)
    api = "/api/plugins/whoosh-memory/vision/mcp/tools"
    out = client.post(api, json={"values": {"vision_mcp_server": "vision",
                                            "vision_backend": "openai"}}).json()
    assert [t["name"] for t in out["tools"]] == ["caption_image"]
    assert seen["vision_backend"] == "mcp" and seen["vision_mcp_server"] == "vision"
    assert out["backend"] == "none"  # réglage enregistré, pas la valeur forcée
    down = client.post(api, json={"values": {"vision_mcp_server": "down"}}).json()
    assert down["tools"] == [] and "connexion refusée" in down["error"]


def test_status_shows_versions(client):
    versions = client.get("/api/plugins/whoosh-memory/status").json()["versions"]
    assert versions["plugin"] and versions["installed"] == versions["plugin"]
    assert versions["restart_needed"] is False and versions["whoosh_ng"]


def test_memory_explorer_export_import_forget(client):
    api = "/api/plugins/whoosh-memory"
    client.module._engine()
    tools = __import__("importlib").import_module(client.module._PKG + ".tools")
    index = str(client.home / "whoosh-memory" / "index")
    tools.whoosh_add(index, id="explicit:a", path="explicit:a", title="Note", type="explicit",
                     content="Le NAS est un Synology.", meta={"created_at": 1700000000})
    tools.whoosh_add(index, id="turn:s:1", path="session:s", title="cli", type="session_turn",
                     content="On parle du NAS.", meta={"session_id": "s", "created_at": 1700000100})
    page = client.get(f"{api}/memory/docs?q=nas").json()
    assert page["total"] == 2 and page["docs"][0]["id"] == "turn:s:1"
    assert client.post(f"{api}/memory/pin", json={"id": "explicit:a"}).json()["pinned"]
    pinned = client.get(f"{api}/memory/docs?type=explicit").json()["docs"][0]
    assert pinned["pinned"]
    exported = client.get(f"{api}/memory/export").json()
    assert exported["filename"].endswith(".jsonl") and exported["lines"] == 4
    out = client.post(f"{api}/memory/forget", json={"id": "turn:s:1"}).json()
    assert out["removed"] == 1
    assert client.get(f"{api}/memory/docs").json()["total"] == 1
    counts = client.post(f"{api}/memory/import", json={"content": exported["content"]}).json()
    assert counts["docs"] == 2 and counts["feedback"] == 1
    assert client.get(f"{api}/memory/docs").json()["total"] == 2
    bad = client.post(f"{api}/memory/import", json={"content": '{"format": "x"}'})
    assert bad.status_code == 400


def test_entity_graph_route(client):
    import importlib

    api = "/api/plugins/whoosh-memory"
    assert client.get(f"{api}/memory/graph").json()["enabled"] is False
    data = client.home / "whoosh-memory"
    data.mkdir(exist_ok=True)
    (data / "config.json").write_text(json.dumps({"entities_extraction": True}))
    ents = importlib.import_module(client.module._PKG + ".entities")
    store = ents.EntityStore(data / "facts.db")
    store.record([{"name": "Lina", "type": "person", "aliases": []},
                  {"name": "whoosh-ng", "type": "project", "aliases": []}],
                 [{"source": "Lina", "relation": "travaille sur", "target": "whoosh-ng"}],
                 sources=["t1"], meta={"author_id": "1"})
    got = client.get(f"{api}/memory/graph").json()
    assert got["enabled"] and len(got["nodes"]) == 2 and got["edges"][0]["relation"] == \
        "travaille sur"


def test_consolidation_plan_apply_and_undo_from_the_page(client):
    from whoosh_memory.facts import FactStore

    data = client.home / "whoosh-memory"
    data.mkdir(exist_ok=True)
    store = FactStore(data / "facts.db")
    me = {"scope": "cli:s", "author_id": "1"}
    ids = [store.upsert({"text": t, "kind": "fact", "subject": "projet", "attribute": a,
                         "certainty": "stated"}, sources=[s], meta=dict(me))["fact"]["id"]
           for t, a, s in (("Le serveur tourne sous Debian stable avec Docker.", "os", "t1"),
                           ("Le serveur tourne sous Debian stable avec Docker aussi.", "o2", "t2"))]
    base = "/api/plugins/whoosh-memory/memory/consolidation"
    assert client.get(base).json()["plan"] == []
    from whoosh_memory import consolidation

    consolidation.consolidate(store, use_llm=False, mode="plan")
    view = client.get(base).json()
    assert len(view["plan"]) == 1 and view["plan"][0]["op"] == "supersede"
    done = client.post(base + "/apply").json()
    assert done["applied"] == 1
    batches = client.get(base).json()["batches"]
    assert batches and batches[0]["ops"] == 1
    undone = client.post(base + "/undo", json={"batch": batches[0]["batch"]}).json()
    assert undone["undone"] == 1
    assert all(store.get(i)["status"] == "active" for i in ids)
    assert client.post(base + "/undo", json={}).status_code == 400
