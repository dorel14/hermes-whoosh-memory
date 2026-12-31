"""Listes fermées des réglages : modèles disponibles, outils MCP, dossiers parcourus."""

from __future__ import annotations

import json

import pytest

from whoosh_memory import setting_options as so


def test_list_dirs_hides_hidden_and_credential_folders(tmp_path):
    for name in ("Documents", "photos", ".ssh", ".cache", "zeta"):
        (tmp_path / name).mkdir()
    (tmp_path / "notes.txt").write_text("x")
    got = so.list_dirs(str(tmp_path))
    assert [d["name"] for d in got["dirs"]] == ["Documents", "photos", "zeta"]
    assert got["path"] == str(tmp_path.resolve())
    assert got["crumbs"][-1]["path"] == str(tmp_path.resolve())
    assert got["parent"] == str(tmp_path.resolve().parent)
    with pytest.raises(FileNotFoundError):
        so.list_dirs(str(tmp_path / "absent"))


def test_libembedding_lists_hide_restricted_licences(tmp_path, monkeypatch):
    pytest.importorskip("libembedding")
    monkeypatch.delenv("LIBEMBEDDING_ALLOW_RESTRICTED_LICENSES", raising=False)
    cache = tmp_path / "cache"
    (cache / "models" / "models--intfloat-multilingual-e5-small").mkdir(parents=True)
    text = so.embedding_models("libembedding", cache_dir=cache)
    values = [o["value"] for o in text["options"]]
    assert "intfloat/multilingual-e5-small" in values
    assert not any("embeddinggemma" in v for v in values)
    assert len(values) == len(set(values))  # variantes regroupées
    e5 = next(o for o in text["options"] if o["value"] == "intfloat/multilingual-e5-small")
    assert e5["installed"] and text["options"][0]["installed"]  # téléchargés en tête
    rerank = so.rerank_models(cache_dir=cache)
    assert rerank["options"][0]["value"] == ""
    assert not any("reranker-v2-base-multilingual" in o["value"] for o in rerank["options"])
    monkeypatch.setenv("LIBEMBEDDING_ALLOW_RESTRICTED_LICENSES", "1")
    assert any("reranker-v2-base-multilingual" in o["value"]
               for o in so.rerank_models(cache_dir=cache)["options"])


def test_other_providers(tmp_path, monkeypatch):
    hub = tmp_path / "hub"
    snap = hub / "models--BAAI--bge-small-en-v1.5" / "snapshots" / "abc"
    snap.mkdir(parents=True)
    (snap / "modules.json").write_text("[]")
    (hub / "models--gpt2" / "snapshots" / "x").mkdir(parents=True)  # pas sentence-transformers
    monkeypatch.setenv("HF_HUB_CACHE", str(hub))
    st = so.embedding_models("sentence-transformers")
    assert [o["value"] for o in st["options"]] == ["BAAI/bge-small-en-v1.5"]
    monkeypatch.setattr(so, "_get_json", lambda url, headers=None, timeout=5.0: {
        "models": [{"name": "nomic-embed-text:latest"}, {"name": "bge-m3"}]})
    assert [o["value"] for o in so.embedding_models("ollama")["options"]] == [
        "bge-m3", "nomic-embed-text:latest"]
    assert so.embedding_models("none")["error"]

    def fail(url, headers=None, timeout=5.0):
        raise OSError("refusé")

    monkeypatch.setattr(so, "_get_json", fail)
    assert so.embedding_models("ollama")["error"].startswith("Ollama injoignable")


def test_openai_models(monkeypatch):
    seen = {}

    def fake(url, headers=None, timeout=5.0):
        seen.update(url=url, headers=headers)
        return {"data": [{"id": "qwen2.5-vl"}, {"id": "moondream2"}]}

    monkeypatch.setattr(so, "_get_json", fake)
    got = so.openai_models("http://vlm:8000/v1/", {"Authorization": "Bearer x"})
    assert [o["value"] for o in got["options"]] == ["moondream2", "qwen2.5-vl"]
    assert seen["url"] == "http://vlm:8000/v1/models" and seen["headers"]["Authorization"]
    assert so.openai_models("")["error"]


def test_schema_declares_closed_lists(plugin):
    p = plugin.WhooshMemoryProvider()
    fields = {f["key"]: f for f in p._all_settings()}
    assert fields["embedding_model"]["options"] == "embedding_model"
    assert fields["rerank_model"]["options"] == "rerank_model"
    assert fields["sparse_model"]["options"] == "sparse_model"
    assert fields["vision_openai_model"]["options"] == "vision_openai_model"
    assert fields["media_video_tool"]["mcp_tool"]
    assert all(fields[k]["tool_param"] for k in (
        "vision_mcp_image_arg", "vision_mcp_prompt_arg", "vision_mcp_schema_arg"))
    assert {"cli", "telegram"} <= set(fields["admin_platforms"]["multi_choices"])
    assert fields["collections_manager_contexts"]["multi_choices"] == [
        "primary", "subagent", "cron", "flush"]
    assert fields["collections_allowed_roots"]["folders"]
    assert "auto" in fields["photos_language"]["choices"]


def test_dashboard_routes(tmp_path, monkeypatch):
    pytest.importorskip("fastapi")
    pytest.importorskip("httpx")
    import importlib.util
    from pathlib import Path

    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    home = tmp_path / "home"
    (home / "whoosh-memory").mkdir(parents=True)
    (home / "whoosh-memory" / "config.json").write_text(json.dumps(
        {"embedding_provider": "ollama"}))
    (tmp_path / "docs" / "maison").mkdir(parents=True)
    monkeypatch.setenv("WHOOSH_MEMORY_DASHBOARD_HOME", str(home))
    spec = importlib.util.spec_from_file_location(
        "whoosh_dash_options", Path(__file__).resolve().parents[1] / "dashboard" / "plugin_api.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    app = FastAPI()
    app.include_router(module.router, prefix="/api")
    c = TestClient(app)
    module._engine()
    loaded = importlib.import_module(f"{module._PKG}.setting_options")
    monkeypatch.setattr(loaded, "_get_json", lambda url, headers=None, timeout=5.0: (
        {"models": [{"name": "bge-m3"}]} if "/api/tags" in url
        else {"data": [{"id": "llava"}]}))
    got = c.post("/api/settings/options", json={"key": "embedding_model"}).json()
    assert [o["value"] for o in got["options"]] == ["bge-m3"]
    got = c.post("/api/settings/options", json={
        "key": "vision_openai_model", "values": {"vision_openai_base_url": "http://v/v1"}}).json()
    assert [o["value"] for o in got["options"]] == ["llava"]
    assert c.post("/api/settings/options", json={"key": "top_k"}).status_code == 400
    dirs = c.get("/api/dirs", params={"path": str(tmp_path / "docs")}).json()
    assert [d["name"] for d in dirs["dirs"]] == ["maison"]
    assert c.get("/api/dirs", params={"path": str(tmp_path / "absent")}).status_code == 404
