"""Backends vision : parsing, authentification, et appels réels (HTTP OpenAI simulé,
vrai serveur MCP en SSE et streamable HTTP quand le SDK ``mcp`` est installé)."""

from __future__ import annotations

import base64
import json
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from whoosh_memory import vision
from whoosh_memory.vision import hermes_mcp
from whoosh_memory.vision.base import auth_headers, result_from_payload
from whoosh_memory.vision.hermes_backend import AUX_TASK_KEY, HermesVisionBackend
from whoosh_memory.vision.mcp_backend import (
    MCPVisionBackend,
    _guess_image_arg,
    _map_path,
    _parse_path_map,
)

PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)
ANSWER = {"caption": "Un chien sur une plage", "tags": ["chien", "plage"], "people_count": 0}


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


# -- parsing / auth ---------------------------------------------------------------


@pytest.mark.parametrize(
    "payload",
    [
        ANSWER,
        json.dumps(ANSWER),
        "Voici le JSON :\n```json\n" + json.dumps(ANSWER) + "\n```",
    ],
)
def test_result_from_payload_accepts_dict_json_and_fenced_json(payload):
    r = result_from_payload(payload, backend="x")
    assert r.caption == "Un chien sur une plage"
    assert r.tags == ["chien", "plage"]


def test_plain_text_becomes_caption_and_tags_are_cleaned():
    assert result_from_payload("A dog on a beach.", backend="x").caption == "A dog on a beach."
    r = result_from_payload({"description": "x", "keywords": "#chien, Chien; plage"}, backend="x")
    assert r.tags == ["chien", "plage"]


def test_empty_answer_is_an_error():
    with pytest.raises(vision.VisionError):
        result_from_payload({"tags": ["a"]}, backend="x")


def test_auth_headers():
    assert auth_headers("none") == {}
    assert auth_headers("bearer", token="t") == {"Authorization": "Bearer t"}
    assert auth_headers("header", token="t", header="X-API-Key") == {"X-API-Key": "t"}
    basic = auth_headers("basic", token="pw", username="david")["Authorization"]
    assert base64.b64decode(basic.split()[1]) == b"david:pw"
    with pytest.raises(vision.VisionError):
        auth_headers("bearer", token="")


def test_build_backend_reads_secret_from_env(monkeypatch):
    assert vision.build_backend({}) is None
    monkeypatch.setenv(vision.SECRET_ENV, "s3cret")
    backend = vision.build_backend(
        {
            "vision_backend": "openai",
            "vision_openai_base_url": "http://x/v1",
            "vision_openai_model": "m",
            "vision_auth": "bearer",
        }
    )
    assert backend._headers["Authorization"] == "Bearer s3cret"
    with pytest.raises(vision.VisionError):
        vision.build_backend({"vision_backend": "mcp", "vision_mcp_extra_args": "{pas du json"})
    with pytest.raises(vision.VisionError):
        vision.build_backend({"vision_backend": "inconnu"})


def test_config_schema_secret_and_conditions():
    fields = {f["key"]: f for f in vision.config_schema()}
    assert fields["vision_backend"]["choices"] == ["none", "hermes", "mcp", "openai"]
    assert set(fields["vision_backend"]["choice_labels"]) == set(vision.BACKENDS)
    assert fields["vision_token"]["secret"] is True
    assert fields["vision_token"]["env_var"] == vision.SECRET_ENV
    assert fields["vision_mcp_server"]["when"] == {"vision_backend": "mcp"}
    manual = {"vision_backend": "mcp", "vision_mcp_server": "manuel"}
    assert fields["vision_mcp_url"]["when"] == manual
    # Un serveur déclaré dans Hermes apporte son authentification : les champs d'authentification
    # ne s'affichent que pour un serveur manuel ou une API OpenAI.
    assert fields["vision_auth"]["show_if"] == [manual, {"vision_backend": "openai"}]
    assert {"vision_auth": ["basic"], **manual} in fields["vision_auth_username"]["show_if"]
    assert all("vision_auth" in c for c in fields["vision_token"]["show_if"])
    assert fields["vision_mcp_url_base"]["when"]["vision_mcp_image_mode"] == "url"


def test_config_schema_lists_declared_servers_without_secrets(tmp_path):
    (tmp_path / "config.yaml").write_text(
        "mcp_servers:\n"
        "  moondream:\n"
        "    url: http://192.168.1.20:8000/sse\n"
        "    transport: sse\n"
        "    headers:\n"
        "      Authorization: Bearer secret-token\n",
        encoding="utf-8",
    )
    field = {f["key"]: f for f in vision.config_schema(tmp_path)}["vision_mcp_server"]
    assert field["choices"] == ["manuel", "moondream"]
    server = field["servers"][0]
    assert server["name"] == "moondream" and server["usable"]
    assert "headers" not in server and "url" not in server
    assert "secret-token" not in repr(field) and "192.168.1.20" not in repr(field)


def test_path_mapping():
    pairs = _parse_path_map("/opt/data=/srv; /opt/data/photos=/mnt/photos")
    assert _map_path("/opt/data/photos/a.jpg", pairs) == "/mnt/photos/a.jpg"
    assert _map_path("/opt/data/x.jpg", pairs) == "/srv/x.jpg"
    assert _map_path("/autre/x.jpg", pairs) == "/autre/x.jpg"


def test_mcp_argument_modes():
    def args(**kw):
        return MCPVisionBackend(url="http://x/sse", **kw).build_arguments(
            PNG, "image/png", "/opt/data/p/a.png"
        )

    assert base64.b64decode(args()["image"]) == PNG
    assert args(image_mode="data_url")["image"].startswith("data:image/png;base64,")
    assert args(image_mode="path", path_map="/opt/data=/srv")["image"] == "/srv/p/a.png"
    assert (
        args(image_mode="url", url_base="http://nas/photos", path_map="/opt/data/p=")["image"]
        == "http://nas/photos/a.png"
    )
    a = args(image_arg="img", prompt_arg="question", extra_args={"length": "short"})
    assert "image" in args()  # argument vide : « image » par défaut hors détection
    assert set(a) == {"img", "question", "length"}


def test_load_image(tmp_path):
    img = tmp_path / "a.png"
    img.write_bytes(PNG)
    data, mime = vision.load_image(img)
    assert mime == "image/png" and data
    with pytest.raises(vision.VisionError):
        vision.load_image(tmp_path / "a.txt")


# -- backend hermes ----------------------------------------------------------------


class FakeLlm:
    def __init__(self):
        self.calls = []

    def complete_structured(self, **kw):
        self.calls.append(kw)

        class R:
            parsed = ANSWER
            model = "vision-model"

        return R()


def test_hermes_backend_uses_registered_task():
    llm = FakeLlm()
    r = HermesVisionBackend(llm=llm, timeout=30).describe(PNG, "image/png")
    assert r.caption == ANSWER["caption"] and r.model == "vision-model"
    call = llm.calls[0]
    assert call["task"] == AUX_TASK_KEY
    assert call["json_schema"]["required"] == ["caption"]
    block = call["input"][0]
    data = block["data"] if isinstance(block, dict) else block.data
    assert data == PNG


def test_hermes_backend_wraps_errors():
    class Boom:
        def complete_structured(self, **kw):
            raise PermissionError("allow_task_override manquant")

    with pytest.raises(vision.VisionError, match="allow_task_override"):
        HermesVisionBackend(llm=Boom()).describe(PNG, "image/png")


def test_register_aux_task():
    seen = {}

    class Ctx:
        def register_auxiliary_task(self, key, **kw):
            seen[key] = kw

    assert vision.register_aux_task(Ctx()) is True
    assert seen[AUX_TASK_KEY]["inherit_from"] == "vision"
    assert vision.register_aux_task(object()) is False


# -- backend openai (serveur HTTP local) -------------------------------------------


@pytest.fixture
def openai_server():
    received = {}

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            received["path"] = self.path
            received["auth"] = self.headers.get("Authorization")
            received["body"] = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            if received["auth"] != "Bearer ok":
                self.send_response(401)
                self.end_headers()
                self.wfile.write(b'{"error":"unauthorized"}')
                return
            fmt = (received["body"].get("response_format") or {}).get("type")
            received.setdefault("formats", []).append(fmt)
            if fmt == "json_schema" and received.get("refuse_schema"):
                self.send_response(400)
                self.end_headers()
                self.wfile.write(b'{"error":"response_format json_schema unsupported"}')
                return
            out = {"model": "llava", "choices": [{"message": {"content": json.dumps(ANSWER)}}]}
            payload = json.dumps(out).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, *a):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}/v1", received
    server.shutdown()


def test_openai_backend_round_trip(openai_server, monkeypatch):
    url, received = openai_server
    monkeypatch.setenv(vision.SECRET_ENV, "ok")
    backend = vision.build_backend(
        {
            "vision_backend": "openai",
            "vision_openai_base_url": url,
            "vision_openai_model": "llava",
            "vision_auth": "bearer",
        }
    )
    r = backend.describe(PNG, "image/png")
    assert r.caption == ANSWER["caption"] and r.model == "llava"
    assert received["path"] == "/v1/chat/completions"
    content = received["body"]["messages"][0]["content"]
    assert content[1]["image_url"]["url"].startswith("data:image/png;base64,")
    assert received["body"]["response_format"] == {"type": "json_object"}


def test_openai_backend_auth_error(openai_server, monkeypatch):
    url, _ = openai_server
    monkeypatch.setenv(vision.SECRET_ENV, "mauvais")
    backend = vision.build_backend(
        {
            "vision_backend": "openai",
            "vision_openai_base_url": url,
            "vision_openai_model": "m",
            "vision_auth": "bearer",
        }
    )
    with pytest.raises(vision.VisionError, match="HTTP 401"):
        backend.describe(PNG, "image/png")


# -- backend mcp (vrai serveur MCP) -------------------------------------------------


@pytest.fixture(scope="module")
def mcp_server():
    pytest.importorskip("mcp.server.mcpserver")
    uvicorn = pytest.importorskip("uvicorn")
    from mcp.server.mcpserver import MCPServer

    seen = {}
    server = MCPServer("moondream-test")

    @server.tool()
    def caption(image: str, length: str = "normal") -> str:
        """Décrit une image encodée en base64."""
        seen["image"] = image
        seen["length"] = length
        return "A small black square on a white background."

    @server.tool()
    def describe_json(img: str, question: str) -> str:
        seen["question"] = question
        return json.dumps(ANSWER)

    @server.tool()
    def describe_schema(image: str, prompt: str, schema: dict | None = None) -> str:
        seen["schema"] = schema
        return json.dumps(ANSWER)

    @server.tool()
    def describe_schema_text(image: str, prompt: str, json_schema: str = "") -> str:
        seen["schema_text"] = json_schema
        return json.dumps(ANSWER)

    from starlette.applications import Starlette
    from starlette.routing import Mount

    servers = []
    urls = {}
    for kind, app in (
        ("sse", server.sse_app()),
        ("streamable-http", server.streamable_http_app()),
    ):
        port = _free_port()
        config = uvicorn.Config(
            app if isinstance(app, Starlette) else Starlette(routes=[Mount("/", app)]),
            host="127.0.0.1",
            port=port,
            log_level="error",
            lifespan="on",
        )
        srv = uvicorn.Server(config)
        threading.Thread(target=srv.run, daemon=True).start()
        servers.append(srv)
        path = "/sse" if kind == "sse" else "/mcp"
        urls[kind] = f"http://127.0.0.1:{port}{path}"
    deadline = time.time() + 10
    while time.time() < deadline and not all(s.started for s in servers):
        time.sleep(0.05)
    yield urls, seen
    for srv in servers:
        srv.should_exit = True


@pytest.mark.parametrize("transport", ["sse", "streamable-http"])
def test_mcp_backend_plain_text_tool(mcp_server, transport):
    urls, seen = mcp_server
    backend = MCPVisionBackend(
        url=urls[transport], transport=transport, extra_args={"length": "short"}, timeout=20
    )
    r = backend.describe(PNG, "image/png")
    assert r.caption == "A small black square on a white background."
    assert base64.b64decode(seen["image"]) == PNG
    assert seen["length"] == "short"


def test_mcp_backend_json_tool_with_prompt(mcp_server):
    urls, seen = mcp_server
    backend = MCPVisionBackend(
        url=urls["sse"], tool="describe_json", image_arg="img", prompt_arg="question", timeout=20
    )
    r = backend.describe(PNG, "image/png")
    assert r.tags == ["chien", "plage"]
    assert "JSON" in seen["question"]


def test_mcp_backend_unknown_tool_is_a_clean_error(mcp_server):
    urls, _ = mcp_server
    with pytest.raises(vision.VisionError):
        MCPVisionBackend(url=urls["sse"], tool="absent", timeout=10).describe(PNG, "image/png")


def test_mcp_backend_unreachable_server():
    backend = MCPVisionBackend(url=f"http://127.0.0.1:{_free_port()}/sse", timeout=5)
    with pytest.raises(vision.VisionError):
        backend.describe(PNG, "image/png")



def test_guess_image_arg():
    def schema(props, required=()):
        return {"properties": {k: {"type": "string"} for k in props}, "required": list(required)}

    assert _guess_image_arg(schema(["image_url", "prompt"])) == "image_url"
    assert _guess_image_arg(schema(["photo_b64", "length"], ["photo_b64"])) == "photo_b64"
    assert _guess_image_arg(schema(["picture"])) == "picture"
    assert _guess_image_arg(schema(["a", "b"])) == ""


# -- serveurs MCP déclarés dans Hermes ----------------------------------------------


def _hermes_config(home, body):
    (home / "config.yaml").write_text("mcp_servers:\n" + body, encoding="utf-8")


def test_hermes_servers_inventory_and_env_interpolation(tmp_path, monkeypatch):
    monkeypatch.setenv("MOONDREAM_TOKEN", "tok")
    _hermes_config(
        tmp_path,
        "  moondream:\n"
        "    url: http://h:8000/sse\n"
        "    transport: sse\n"
        "    headers: {Authorization: 'Bearer ${MOONDREAM_TOKEN}'}\n"
        "  cloud:\n    url: https://x/mcp\n    auth: oauth\n"
        "  inactive:\n    url: http://y\n    enabled: false\n"
        "  fs:\n    command: npx\n"
        "  missing:\n    url: http://z\n    headers: {X-Key: '${NOT_SET_VAR}'}\n",
    )
    # Tous les serveurs activés sont proposés : HTTP, stdio et OAuth (par la connexion de Hermes).
    assert sorted(hermes_mcp.usable_servers(tmp_path)) == ["cloud", "fs", "missing", "moondream"]
    servers = {s["name"]: s for s in hermes_mcp.describe_servers(tmp_path)}
    assert servers["cloud"]["usable"] and servers["cloud"]["oauth"]
    assert "désactivé" in servers["inactive"]["reason"]
    assert servers["fs"]["usable"] and servers["fs"]["transport"] == "stdio"
    assert not servers["fs"]["live"]
    # aucun détail de connexion : ni URL, ni commande, ni en-tête (ni leur valeur résolue)
    dumped = json.dumps(servers)
    for secret in ("http://h:8000", "npx", "Authorization", "Bearer", "http://y", "http://z"):
        assert secret not in dumped, secret
    hidden = {"url", "command", "headers", "args", "env"}
    assert all(not (hidden & set(s)) for s in servers.values())
    conn = hermes_mcp.connection("moondream", tmp_path)
    assert conn == {
        "hermes_server": "moondream",
        "oauth": False,
        "url": "http://h:8000/sse",
        "transport": "sse",
        "headers": {"Authorization": "Bearer tok"},
        "sse_fallback": False,
    }
    stdio = hermes_mcp.connection("fs", tmp_path)
    assert stdio["transport"] == "stdio" and stdio["command"] == "npx" and stdio["args"] == []
    with pytest.raises(vision.VisionError, match="non définie"):
        hermes_mcp.connection("missing", tmp_path)
    with pytest.raises(vision.VisionError, match="introuvable"):
        hermes_mcp.connection("absent", tmp_path)


def test_build_backend_from_hermes_server_ignores_manual_fields(tmp_path, monkeypatch):
    monkeypatch.setenv(vision.SECRET_ENV, "")
    _hermes_config(tmp_path, "  md:\n    url: http://h/mcp\n    headers: {X-Key: k}\n")
    backend = vision.build_backend(
        {"vision_backend": "mcp", "vision_mcp_server": "md", "vision_auth": "bearer"},
        tmp_path,
    )
    assert backend._url == "http://h/mcp" and backend._headers == {"X-Key": "k"}
    assert backend._transport == "streamable-http" and backend._sse_fallback


def test_mcp_list_tools_and_auto_image_arg(mcp_server):
    urls, seen = mcp_server
    backend = MCPVisionBackend(url=urls["sse"], tool="describe_json", prompt_arg="question")
    tools = {t["name"]: t for t in backend.list_tools()}
    assert tools["describe_json"]["image_arg_guess"] == "img"
    assert {p["name"] for p in tools["caption"]["params"]} == {"image", "length"}
    r = backend.describe(PNG, "image/png")  # image_arg vide : « img » détecté
    assert r.tags == ["chien", "plage"]


def test_hermes_server_without_transport_falls_back_to_sse(mcp_server, tmp_path):
    urls, _ = mcp_server
    _hermes_config(tmp_path, f"  md:\n    url: {urls['sse']}\n")  # pas de transport
    backend = vision.build_backend(
        {"vision_backend": "mcp", "vision_mcp_server": "md", "vision_timeout": 15}, tmp_path
    )
    assert backend.describe(PNG, "image/png").caption.startswith("A small black square")


SCHEMA = {"type": "object", "properties": {"lieu": {"type": "string"}}, "required": ["lieu"]}


def test_mcp_schema_argument(mcp_server):
    urls, seen = mcp_server
    auto = MCPVisionBackend(url=urls["sse"], tool="describe_schema", prompt_arg="prompt")
    auto.describe_raw(PNG, "image/png", prompt="p", json_schema=SCHEMA)
    assert seen["schema"] == SCHEMA  # « schema » détecté, passé en objet
    text = MCPVisionBackend(url=urls["sse"], tool="describe_schema_text", prompt_arg="prompt")
    text.describe_raw(PNG, "image/png", prompt="p", json_schema=SCHEMA)
    assert json.loads(seen["schema_text"]) == SCHEMA  # paramètre de type texte : JSON en texte
    seen.pop("schema")
    off = MCPVisionBackend(url=urls["sse"], tool="describe_schema", prompt_arg="prompt",
                           schema_arg="none")
    off.describe_raw(PNG, "image/png", prompt="p", json_schema=SCHEMA)
    assert seen["schema"] is None
    caption = MCPVisionBackend(url=urls["sse"], tool="caption", image_arg="image")
    caption.describe_raw(PNG, "image/png", prompt="p", json_schema=SCHEMA)  # pas d'argument


def test_openai_sends_json_schema_then_falls_back(openai_server, monkeypatch):
    url, received = openai_server
    monkeypatch.setenv(vision.SECRET_ENV, "ok")
    config = {"vision_backend": "openai", "vision_openai_base_url": url,
              "vision_openai_model": "llava", "vision_auth": "bearer"}
    backend = vision.build_backend(config)
    backend.describe_raw(PNG, "image/png", prompt="p", json_schema=SCHEMA)
    sent = received["body"]["response_format"]
    assert sent["type"] == "json_schema" and sent["json_schema"]["schema"] == SCHEMA
    received["refuse_schema"] = True
    received["formats"] = []
    refused = vision.build_backend(config)
    refused.describe_raw(PNG, "image/png", prompt="p", json_schema=SCHEMA)
    refused.describe_raw(PNG, "image/png", prompt="p", json_schema=SCHEMA)
    assert received["formats"] == ["json_schema", "json_object", "json_object"]
