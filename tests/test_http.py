"""Appels sortants : une redirection n'emporte jamais l'en-tête d'authentification ailleurs."""

from __future__ import annotations

import http.server
import json
import threading

import pytest

from whoosh_memory.vision import VisionError
from whoosh_memory.vision.openai_backend import OpenAIVisionBackend


class _Recorder(http.server.BaseHTTPRequestHandler):
    seen: list[dict] = []
    target = ""

    def log_message(self, *args):  # silence
        pass

    def _record(self):
        _Recorder.seen.append({"path": self.path, "auth": self.headers.get("Authorization"),
                               "key": self.headers.get("X-API-Key")})

    def do_POST(self):  # noqa: N802
        self._record()
        if self.path.startswith("/redirect"):
            self.send_response(307)
            self.send_header("Location", _Recorder.target + "/v1/chat/completions")
            self.end_headers()
            return
        body = json.dumps({"model": "m", "choices": [{"message": {"content": "{}"}}]})
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(body.encode())

    do_GET = do_POST  # noqa: N815


@pytest.fixture
def servers():
    started = []
    for _ in range(2):
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Recorder)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        started.append(srv)
    _Recorder.seen = []
    _Recorder.target = f"http://127.0.0.1:{started[1].server_port}"
    yield [f"http://127.0.0.1:{s.server_port}" for s in started]
    for srv in started:
        srv.shutdown()


@pytest.mark.parametrize("code_header", [("Authorization", "Bearer s3cret"),
                                         ("X-API-Key", "s3cret")])
def test_openai_backend_refuses_redirects(servers, code_header):
    name, value = code_header
    backend = OpenAIVisionBackend(base_url=servers[0] + "/redirect", model="m",
                                  headers={name: value}, timeout=5)
    with pytest.raises(VisionError) as err:
        backend.describe_raw(b"\x89PNG", "image/png", prompt="p")
    assert "redirection refusée" in str(err.value) and servers[1] in str(err.value)
    assert len(_Recorder.seen) == 1  # le second hôte n'a rien reçu


def test_openai_backend_still_works_without_redirect(servers):
    backend = OpenAIVisionBackend(base_url=servers[0] + "/v1", model="m",
                                  headers={"Authorization": "Bearer s3cret"}, timeout=5)
    content, model = backend.describe_raw(b"\x89PNG", "image/png", prompt="p")
    assert content == "{}" and model == "m"
    assert _Recorder.seen[0]["auth"] == "Bearer s3cret"
