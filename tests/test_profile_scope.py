"""Secrets et variables du backend vision lus dans la portée du profil : une erreur de portée
vaut « indisponible », jamais l'environnement du processus (revue du catalogue Hermes)."""

from __future__ import annotations

import sys
import types

import pytest

from whoosh_memory import hermes_config
from whoosh_memory.vision import hermes_mcp


class UnscopedSecretError(RuntimeError):
    pass


@pytest.fixture
def scope(monkeypatch):
    """Hermes simulé : ``get_secret`` lève une erreur de portée ; l'environnement du processus
    contient la valeur d'un autre profil."""
    mod = types.ModuleType("agent.secret_scope")

    def get_secret(name, default=None):
        raise UnscopedSecretError("no profile secret scope active")

    mod.get_secret = get_secret
    agent = types.ModuleType("agent")
    agent.secret_scope = mod
    monkeypatch.setitem(sys.modules, "agent", agent)
    monkeypatch.setitem(sys.modules, "agent.secret_scope", mod)
    cfg = types.ModuleType("hermes_cli.config")
    cfg.get_env_value = lambda name: "autre-profil-dotenv"
    cfg.load_config_readonly = lambda: {"mcp_servers": {
        "vision": {"url": "http://h/mcp", "headers": {"Authorization": "Bearer ${VISION_KEY}"}}}}
    monkeypatch.setitem(sys.modules, "hermes_cli", types.ModuleType("hermes_cli"))
    monkeypatch.setitem(sys.modules, "hermes_cli.config", cfg)
    monkeypatch.setenv("WHOOSH_MEMORY_VISION_TOKEN", "autre-profil")
    monkeypatch.setenv("VISION_KEY", "autre-profil")
    return mod


def test_scope_error_means_unavailable(scope):
    assert hermes_config.secret("WHOOSH_MEMORY_VISION_TOKEN") == ""
    assert hermes_config.env_value("VISION_KEY") is None  # ni os.environ ni .env


def test_mcp_interpolation_stays_unresolved_on_scope_error(scope):
    servers = hermes_mcp.load_servers()
    assert servers["vision"]["headers"]["Authorization"] == "Bearer ${VISION_KEY}"


def test_scoped_values_are_used(scope, monkeypatch):
    scope.get_secret = lambda name, default=None: {"VISION_KEY": "cle-du-profil"}.get(name)
    assert hermes_config.env_value("VISION_KEY") == "cle-du-profil"
    assert hermes_mcp.load_servers()["vision"]["headers"]["Authorization"] == "Bearer cle-du-profil"
    # Absent de la portée : .env du profil (get_env_value, lui-même limité à la portée).
    assert hermes_config.env_value("AUTRE") == "autre-profil-dotenv"


def test_config_read_error_is_empty_not_launch_home(scope, monkeypatch, tmp_path):
    (tmp_path / "config.yaml").write_text("mcp_servers:\n  x: {url: http://launch}\n",
                                          encoding="utf-8")
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))

    def broken():
        raise RuntimeError("scope")

    sys.modules["hermes_cli.config"].load_config_readonly = broken
    assert hermes_config.read_config() == {}
    assert hermes_mcp.load_servers() == {}


def test_outside_hermes_uses_process_environment(monkeypatch):
    monkeypatch.setitem(sys.modules, "agent.secret_scope", None)  # import impossible
    monkeypatch.setitem(sys.modules, "hermes_cli.config", None)
    monkeypatch.setenv("WHOOSH_MEMORY_VISION_TOKEN", "jeton-cli")
    assert hermes_config.secret("WHOOSH_MEMORY_VISION_TOKEN") == "jeton-cli"
