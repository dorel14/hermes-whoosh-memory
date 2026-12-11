"""Serveurs MCP déclarés dans Hermes : stdio et connexion déjà ouverte par Hermes."""

from __future__ import annotations

import json
import sys
import types
from pathlib import Path

import pytest

from whoosh_memory import vision

SERVER = Path(__file__).parent / "fixtures" / "mcp_caption_server.py"


def _config(home: Path, body: str) -> None:
    (home / "config.yaml").write_text("mcp_servers:\n" + body, encoding="utf-8")


def _backend(home: Path, server: str):
    return vision.build_backend({"vision_backend": "mcp", "vision_mcp_server": server,
                                 "vision_mcp_prompt_arg": "question", "vision_timeout": 30}, home)


def test_stdio_server_declared_in_hermes(tmp_path):
    pytest.importorskip("mcp")
    _config(tmp_path, f"  local-caption:\n    command: {sys.executable}\n"
                      f"    args: ['{SERVER}']\n")
    backend = _backend(tmp_path, "local-caption")
    tools = backend.list_tools()
    assert tools[0]["name"] == "caption" and tools[0]["image_arg_guess"] == "image"
    payload, _model = backend.describe_raw(b"abcd", "image/png", prompt="who?")
    assert "test 8 who?" in json.dumps(payload)  # image base64 de 4 octets = 8 caractères


@pytest.fixture
def hermes_registry(monkeypatch):
    """Registre d'outils de Hermes où le serveur 'cloud' (OAuth) est déjà connecté."""
    calls = []

    class Registry:
        def get_all_tool_names(self):
            return ["mcp__cloud__caption", "mcp__other__x", "terminal"]

        def get_schema(self, name):
            return {"name": name, "description": "Describe an image.",
                    "parameters": {"type": "object", "required": ["image"],
                                   "properties": {"image": {"type": "string"},
                                                  "question": {"type": "string"}}}}

        def dispatch(self, name, args):
            calls.append((name, args))
            return json.dumps({"result": '{"caption": "via hermes"}'})

    tools_pkg = types.ModuleType("tools")
    registry_mod = types.ModuleType("tools.registry")
    registry_mod.registry = Registry()
    monkeypatch.setitem(sys.modules, "tools", tools_pkg)
    monkeypatch.setitem(sys.modules, "tools.registry", registry_mod)
    return calls


def test_hermes_connection_is_reused_oauth_included(tmp_path, hermes_registry):
    _config(tmp_path, "  cloud:\n    url: https://x.example/mcp\n    auth: oauth\n")
    servers = {s["name"]: s for s in vision.hermes_mcp.describe_servers(tmp_path)}
    assert servers["cloud"]["live"] and servers["cloud"]["usable"]
    backend = _backend(tmp_path, "cloud")
    assert [t["name"] for t in backend.list_tools()] == ["caption"]
    payload, _model = backend.describe_raw(b"abcd", "image/png", prompt="who?")
    assert "via hermes" in json.dumps(payload)
    name, args = hermes_registry[-1]
    assert name == "mcp__cloud__caption" and args["question"] == "who?" and args["image"]


def test_oauth_server_without_hermes_connection_says_why(tmp_path):
    _config(tmp_path, "  cloud:\n    url: https://x.example/mcp\n    auth: oauth\n")
    with pytest.raises(vision.VisionError, match="OAuth"):
        _backend(tmp_path, "cloud").describe_raw(b"abcd", "image/png", prompt="p")
