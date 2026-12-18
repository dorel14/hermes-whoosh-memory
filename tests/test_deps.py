"""whoosh-ng absent de l'environnement de Hermes : détecté, avec la marche à suivre."""

from __future__ import annotations

import sys

from whoosh_memory import deps


def test_present():
    status = deps.dependency_status()
    assert status["ok"] is True and status["whoosh_ng"] and "message" not in status


def test_missing_whoosh(monkeypatch, tmp_path):
    monkeypatch.setitem(sys.modules, "whoosh", None)  # import whoosh → ImportError
    monkeypatch.setattr(deps, "_plugin_enabled", lambda: False)
    status = deps.dependency_status("fr")
    assert status["ok"] is False and status["whoosh_ng"] is None
    assert "hermes plugins enable whoosh-memory" in status["message"]
    assert "plugins.enabled" in status["message"] and sys.executable in status["message"]
    monkeypatch.setattr(deps, "_plugin_enabled", lambda: True)
    english = deps.dependency_status("en")["message"]
    assert english.startswith("whoosh-ng is not installed") and "disable" in english


def test_is_missing_whoosh():
    assert deps.is_missing_whoosh(ModuleNotFoundError("No module named 'whoosh'", name="whoosh"))
    assert deps.is_missing_whoosh(ModuleNotFoundError("x", name="whoosh_modern.fields"))
    assert not deps.is_missing_whoosh(ModuleNotFoundError("x", name="fastembed"))
    assert not deps.is_missing_whoosh(RuntimeError("whoosh"))
