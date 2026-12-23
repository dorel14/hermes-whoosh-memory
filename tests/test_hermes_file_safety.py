"""Fichiers d'identifiants de Hermes jamais indexés (revue du catalogue)."""

from __future__ import annotations

import sys
import types

import pytest

from whoosh_memory.collections import CollectionError, Collections


@pytest.fixture
def file_safety(monkeypatch):
    """``agent.file_safety`` simulé comme dans Hermes : bloque ``mcp-tokens/`` et
    ``webhook_subscriptions.json`` ; peut aussi échouer."""
    state = {"fail": False}

    def get_read_block_error(path):
        if state["fail"]:
            raise RuntimeError("profil introuvable")
        if "/mcp-tokens/" in path + "/" or path.endswith("webhook_subscriptions.json"):
            return f"Access denied: {path} is a Hermes credential store."
        return None

    mod = types.ModuleType("agent.file_safety")
    mod.get_read_block_error = get_read_block_error
    agent = sys.modules.get("agent") or types.ModuleType("agent")
    monkeypatch.setitem(sys.modules, "agent", agent)
    monkeypatch.setitem(sys.modules, "agent.file_safety", mod)
    return state


def _home(tmp_path):
    home = tmp_path / "hermes"
    (home / "mcp-tokens").mkdir(parents=True)
    (home / "mcp-tokens" / "github.json").write_text('{"token": "abc"}', encoding="utf-8")
    (home / "webhook_subscriptions.json").write_text('{"secret": "hook"}', encoding="utf-8")
    (home / "notes.md").write_text("note ordinaire sur le serveur", encoding="utf-8")
    return home


def test_credential_files_are_never_indexed(tmp_path, file_safety):
    home = _home(tmp_path)
    colls = Collections(tmp_path / "store", allowed_roots=[home])
    colls.create("tout", description="Tout le home", paths=[str(home)],
                 extensions=[".md", ".json"])
    colls.scan("tout")
    indexed = {i["path"] for i in colls.preview("tout")["items"]}
    assert indexed == {str((home / "notes.md").resolve())}
    assert colls.search("token abc", names=["tout"]) == []
    with pytest.raises(CollectionError, match="protégé"):
        colls.create("jetons", description="x", paths=[str(home / "mcp-tokens")])


def test_files_blocked_later_are_removed_on_next_scan(tmp_path, file_safety, monkeypatch):
    home = _home(tmp_path)
    file_safety["fail"] = False
    mod = sys.modules["agent.file_safety"]
    real = mod.get_read_block_error
    monkeypatch.setattr(mod, "get_read_block_error", lambda p: None)  # pas encore bloqué
    colls = Collections(tmp_path / "store", allowed_roots=[home])
    colls.create("tout", description="Tout", paths=[str(home)], extensions=[".md", ".json"])
    colls.scan("tout")
    assert colls.preview("tout")["total"] == 3
    monkeypatch.setattr(mod, "get_read_block_error", real)
    stats = colls.scan("tout")
    assert colls.preview("tout")["total"] == 1 and stats.get("removed", 0) >= 2


def test_failed_check_means_blocked(tmp_path, file_safety):
    home = _home(tmp_path)
    colls = Collections(tmp_path / "store", allowed_roots=[home])
    file_safety["fail"] = True
    with pytest.raises(CollectionError, match="protégé"):
        colls.create("tout", description="Tout", paths=[str(home)])
