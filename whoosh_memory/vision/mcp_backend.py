"""Backend ``mcp`` : un outil d'un serveur MCP (ex. moondream), transport SSE ou
streamable HTTP, avec un mappage des arguments entièrement configurable.

Le SDK ``mcp`` est importé à la demande (Hermes l'installe avec son extra
``mcp`` ; 2.3.0 au moment de l'écriture, qui fournit encore ``mcp.client.sse``).
Compatible 1.x et 2.x : ``sse_client(url, headers=, timeout=, sse_read_timeout=)``,
``streamable_http_client(url, http_client=)`` (2.x) ou
``streamablehttp_client(url, headers=, timeout=)`` (1.x), puis
``ClientSession(read, write)`` → ``initialize()`` → ``call_tool(name, arguments)``.
"""

from __future__ import annotations

import asyncio
import base64
import concurrent.futures
import json
from typing import Any, Optional

from .base import DESCRIBE_PROMPT, VisionError, VisionResult, data_url, result_from_payload

IMAGE_MODES = ("base64", "data_url", "path", "url")
TRANSPORTS = ("sse", "streamable-http")


class MCPVisionBackend:
    name = "mcp"

    def __init__(
        self,
        *,
        url: str,
        transport: str = "sse",
        headers: dict[str, str] | None = None,
        tool: str = "caption",
        image_arg: str = "image",
        image_mode: str = "base64",
        prompt_arg: str = "",
        extra_args: Optional[dict[str, Any]] = None,
        path_map: str = "",
        url_base: str = "",
        timeout: float = 120.0,
    ) -> None:
        if not url:
            raise VisionError("backend 'mcp' : vision_mcp_url est vide")
        if transport not in TRANSPORTS:
            raise VisionError(f"backend 'mcp' : transport inconnu {transport!r} ({TRANSPORTS})")
        if image_mode not in IMAGE_MODES:
            raise VisionError(f"backend 'mcp' : mode d'image inconnu {image_mode!r}")
        if not tool or not image_arg:
            raise VisionError("backend 'mcp' : vision_mcp_tool et vision_mcp_image_arg sont requis")
        self._url = url
        self._transport = transport
        self._headers = headers or {}
        self._tool = tool
        self._image_arg = image_arg
        self._image_mode = image_mode
        self._prompt_arg = prompt_arg
        self._extra = dict(extra_args or {})
        self._path_map = _parse_path_map(path_map)
        self._url_base = url_base.rstrip("/")
        self._timeout = timeout

    # -- arguments --

    def build_arguments(self, image: bytes, mime_type: str, path: str = "") -> dict[str, Any]:
        args: dict[str, Any] = dict(self._extra)
        if self._image_mode == "base64":
            args[self._image_arg] = base64.b64encode(image).decode("ascii")
        elif self._image_mode == "data_url":
            args[self._image_arg] = data_url(image, mime_type)
        else:
            if not path:
                raise VisionError(f"mode d'image '{self._image_mode}' : chemin du fichier requis")
            remote = _map_path(path, self._path_map)
            if self._image_mode == "path":
                args[self._image_arg] = remote
            else:
                if not self._url_base:
                    raise VisionError("mode d'image 'url' : vision_mcp_url_base est vide")
                args[self._image_arg] = f"{self._url_base}/{remote.lstrip('/')}"
        if self._prompt_arg:
            args[self._prompt_arg] = DESCRIBE_PROMPT
        return args

    # -- appel --

    def describe(self, image: bytes, mime_type: str, *, path: str = "") -> VisionResult:
        arguments = self.build_arguments(image, mime_type, path)
        try:
            payload = _run_sync(self._call(arguments), timeout=self._timeout + 5)
        except VisionError:
            raise
        except concurrent.futures.TimeoutError as exc:
            raise VisionError(f"backend 'mcp' : délai dépassé ({self._timeout:.0f} s)") from exc
        except Exception as exc:
            raise VisionError(f"backend 'mcp' : {type(exc).__name__}: {exc}") from exc
        return result_from_payload(payload, backend=self.name, model=self._tool)

    async def _call(self, arguments: dict[str, Any]) -> Any:
        try:
            from mcp import ClientSession
        except ImportError as exc:
            raise VisionError("backend 'mcp' : le SDK 'mcp' n'est pas installé") from exc
        async with self._open() as streams:
            read, write = streams[0], streams[1]
            async with ClientSession(read, write) as session:
                await session.initialize()
                result = await session.call_tool(self._tool, arguments)
        return _result_payload(result)

    def _open(self):
        if self._transport == "sse":
            try:
                from mcp.client.sse import sse_client
            except ImportError as exc:
                raise VisionError("backend 'mcp' : transport SSE absent de ce SDK mcp") from exc
            return sse_client(
                self._url,
                headers=self._headers,
                timeout=min(self._timeout, 30.0),
                sse_read_timeout=self._timeout,
            )
        try:  # mcp 2.x
            import httpx2
            from mcp.client.streamable_http import streamable_http_client

            client = httpx2.AsyncClient(headers=self._headers, timeout=self._timeout)
            return _closing_after(streamable_http_client(self._url, http_client=client), client)
        except ImportError:
            pass
        try:  # mcp 1.x
            from mcp.client.streamable_http import streamablehttp_client
        except ImportError as exc:
            raise VisionError("backend 'mcp' : transport streamable HTTP indisponible") from exc
        return streamablehttp_client(self._url, headers=self._headers, timeout=self._timeout)


class _closing_after:
    """Gestionnaire async qui ferme le client HTTP après le transport."""

    def __init__(self, inner, client) -> None:
        self._inner, self._client = inner, client

    async def __aenter__(self):
        return await self._inner.__aenter__()

    async def __aexit__(self, *exc):
        try:
            return await self._inner.__aexit__(*exc)
        finally:
            await self._client.aclose()


def _result_payload(result: Any) -> Any:
    """Contenu exploitable d'un ``CallToolResult`` : JSON structuré, sinon texte concaténé."""
    if getattr(result, "isError", False) or getattr(result, "is_error", False):
        raise VisionError(f"l'outil MCP a renvoyé une erreur : {_texts(result)[:300]}")
    structured = getattr(result, "structuredContent", None) or getattr(
        result, "structured_content", None
    )
    if isinstance(structured, dict) and structured:
        if set(structured) == {"result"}:
            return structured["result"]
        return structured
    text = _texts(result)
    if not text:
        raise VisionError("l'outil MCP n'a renvoyé aucun texte")
    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict):
            return parsed
    except ValueError:
        pass
    return text


def _texts(result: Any) -> str:
    parts = []
    for block in getattr(result, "content", None) or []:
        text = getattr(block, "text", None)
        if text is None and isinstance(block, dict):
            text = block.get("text")
        if text:
            parts.append(str(text))
    return "\n".join(parts).strip()


def _parse_path_map(spec: str) -> list[tuple[str, str]]:
    """``/opt/data/photos=/srv/photos; /mnt/a=/b`` → [(local, distant), ...]."""
    pairs = []
    for item in (spec or "").replace("\n", ";").split(";"):
        if "=" in item:
            local, remote = item.split("=", 1)
            if local.strip():
                pairs.append((local.strip().rstrip("/"), remote.strip().rstrip("/")))
    return sorted(pairs, key=lambda p: len(p[0]), reverse=True)


def _map_path(path: str, pairs: list[tuple[str, str]]) -> str:
    for local, remote in pairs:
        if path == local or path.startswith(local + "/"):
            return remote + path[len(local) :]
    return path


def _run_sync(coro, *, timeout: float):
    """Exécute une coroutine dans un thread dédié (évite toute boucle asyncio déjà active)."""
    pool = concurrent.futures.ThreadPoolExecutor(max_workers=1, thread_name_prefix="whoosh-mcp")
    try:
        return pool.submit(asyncio.run, coro).result(timeout=timeout)
    finally:
        pool.shutdown(wait=False)  # en cas de délai dépassé, ne pas bloquer l'appelant
