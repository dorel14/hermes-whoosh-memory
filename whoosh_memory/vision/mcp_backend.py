"""Backend ``mcp`` : un outil d'un serveur MCP (ex. moondream), avec un mappage des arguments
entièrement configurable.

Connexion, par ordre de préférence : celle que Hermes a déjà ouverte pour un serveur déclaré
(``hermes_server`` : appel par ``tools.registry``, tout transport, OAuth compris), sinon une
connexion directe SSE, streamable HTTP ou stdio (commande déclarée lancée par le plugin).

Schéma de réponse : quand une collection de photos attend des champs, leur JSON Schema est passé
à l'outil dans l'argument ``schema_arg`` (détecté parmi :data:`SCHEMA_ARG_CANDIDATES` si vide ;
``none`` : jamais), en objet ou en texte JSON selon le type déclaré par l'outil. La consigne
décrit toujours les champs, pour les outils qui n'ont pas cet argument.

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
import re
from typing import Any, Optional

from .base import (
    DESCRIBE_PROMPT,
    VisionError,
    VisionResult,
    VisionToolError,
    data_url,
    result_from_payload,
)

IMAGE_MODES = ("base64", "data_url", "path", "url")
TRANSPORTS = ("sse", "streamable-http", "stdio")

#: Noms d'arguments essayés, dans l'ordre, quand ``image_arg`` est vide (détection automatique).
IMAGE_ARG_CANDIDATES = (
    "image", "image_base64", "image_b64", "image_data", "img", "image_url", "url",
    "image_path", "path", "file", "file_path", "data",
)

#: Noms d'arguments essayés pour le JSON Schema de la réponse quand ``schema_arg`` est vide.
SCHEMA_ARG_CANDIDATES = (
    "schema", "json_schema", "response_schema", "output_schema", "format_schema",
)


class MCPVisionBackend:
    name = "mcp"

    def __init__(
        self,
        *,
        url: str,
        transport: str = "sse",
        headers: dict[str, str] | None = None,
        tool: str = "caption",
        image_arg: str = "",
        image_mode: str = "base64",
        prompt_arg: str = "",
        schema_arg: str = "",
        extra_args: Optional[dict[str, Any]] = None,
        path_map: str = "",
        url_base: str = "",
        timeout: float = 120.0,
        sse_fallback: bool = False,
        default_prompt: str = "",
        hermes_server: str = "",
        oauth: bool = False,
        command: str = "",
        args: Optional[list[str]] = None,
        env: Optional[dict[str, str]] = None,
        cwd: Optional[str] = None,
    ) -> None:
        if transport == "stdio":
            if not command:
                raise VisionError("backend 'mcp' : serveur stdio sans command")
        elif not url:
            raise VisionError("backend 'mcp' : vision_mcp_url est vide")
        if transport not in TRANSPORTS:
            raise VisionError(f"backend 'mcp' : transport inconnu {transport!r} ({TRANSPORTS})")
        if image_mode not in IMAGE_MODES:
            raise VisionError(f"backend 'mcp' : mode d'image inconnu {image_mode!r}")
        if not tool:
            raise VisionError("backend 'mcp' : vision_mcp_tool est requis")
        self._url = url
        self._transport = transport
        self._headers = headers or {}
        self._tool = tool
        self._image_arg = image_arg
        self._image_mode = image_mode
        self._prompt_arg = prompt_arg
        self._schema_arg = schema_arg.strip()
        self._extra = dict(extra_args or {})
        self._path_map = _parse_path_map(path_map)
        self._url_base = url_base.rstrip("/")
        self._timeout = timeout
        self._default_prompt = default_prompt.strip() or DESCRIBE_PROMPT
        self._sse_fallback = sse_fallback and transport not in ("sse", "stdio")
        self._hermes_server = hermes_server
        self._oauth = oauth
        self._command = command
        self._args = list(args or [])
        self._env = dict(env or {})
        self._cwd = cwd

    # -- arguments --

    def build_arguments(
        self, image: bytes, mime_type: str, path: str = "", *, image_arg: str = "",
        prompt: str = DESCRIBE_PROMPT, json_schema: dict | None = None,
        schema_arg: str = "", schema_as_text: bool = False,
    ) -> dict[str, Any]:
        image_arg = image_arg or self._image_arg or "image"
        args: dict[str, Any] = dict(self._extra)
        if self._image_mode == "base64":
            args[image_arg] = base64.b64encode(image).decode("ascii")
        elif self._image_mode == "data_url":
            args[image_arg] = data_url(image, mime_type)
        else:
            if not path:
                raise VisionError(f"mode d'image '{self._image_mode}' : chemin du fichier requis")
            remote = _map_path(path, self._path_map)
            if self._image_mode == "path":
                args[image_arg] = remote
            else:
                if not self._url_base:
                    raise VisionError("mode d'image 'url' : vision_mcp_url_base est vide")
                args[image_arg] = f"{self._url_base}/{remote.lstrip('/')}"
        if self._prompt_arg:
            args[self._prompt_arg] = prompt
        if json_schema and schema_arg:
            args[schema_arg] = (json.dumps(json_schema, ensure_ascii=False) if schema_as_text
                                else json_schema)
        return args

    def _schema_target(self, schema: Optional[dict[str, Any]]) -> tuple[str, bool]:
        """Argument qui reçoit le JSON Schema, et s'il attend du texte ; ``("", False)`` si
        l'outil n'en a pas ou si le réglage vaut ``none``."""
        if self._schema_arg.lower() in ("none", "-", "aucun"):
            return "", False
        props = (schema or {}).get("properties") or {}
        name = self._schema_arg
        if not name:
            name = next((c for c in SCHEMA_ARG_CANDIDATES if c in props), "")
            if not name:
                return "", False
        return name, (props.get(name) or {}).get("type") == "string"

    # -- appel --

    def describe(self, image: bytes, mime_type: str, *, path: str = "") -> VisionResult:
        payload, model = self.describe_raw(
            image, mime_type, prompt=self._default_prompt, path=path
        )
        return result_from_payload(payload, backend=self.name, model=model)

    @property
    def accepts_prompt(self) -> bool:
        """Faux si l'outil ne prend pas de consigne : seule une légende libre est possible."""
        return bool(self._prompt_arg)

    def describe_raw(
        self, image: bytes, mime_type: str, *, prompt: str, json_schema: dict | None = None,
        path: str = "",
    ) -> tuple[Any, str]:
        """Réponse brute (dict, texte) de l'outil MCP à une consigne libre ; ``json_schema`` est
        passé à l'outil s'il a un argument pour cela (voir :meth:`_schema_target`)."""
        if not self._image_arg:
            self.build_arguments(image, mime_type, path)  # valide le mode avant tout appel réseau

        async def work(session):
            need_schema = bool(json_schema) and (
                not self._schema_arg or self._schema_arg.lower() not in ("none", "-", "aucun")
            )
            tool_schema = (await _tool_schema(session, self._tool)
                           if not self._image_arg or need_schema else {})
            image_arg = self._image_arg or _detect_image_arg(tool_schema, self._tool)
            schema_arg, as_text = self._schema_target(tool_schema) if need_schema else ("", False)
            arguments = self.build_arguments(
                image, mime_type, path, image_arg=image_arg, prompt=prompt,
                json_schema=json_schema, schema_arg=schema_arg, schema_as_text=as_text,
            )
            return _result_payload(await session.call_tool(self._tool, arguments))

        return self._run(work), self._tool

    def list_tools(self) -> list[dict[str, Any]]:
        """Outils du serveur : nom, description, paramètres (nom, type, requis)."""

        async def work(session):
            tools = []
            for tool in await _all_tools(session):
                schema = _input_schema(tool)
                required = set(schema.get("required") or [])
                params = [
                    {
                        "name": name,
                        "type": (spec or {}).get("type", ""),
                        "required": name in required,
                    }
                    for name, spec in (schema.get("properties") or {}).items()
                ]
                tools.append(
                    {
                        "name": getattr(tool, "name", ""),
                        "description": (getattr(tool, "description", "") or "")[:200],
                        "params": params,
                        "image_arg_guess": _guess_image_arg(schema),
                    }
                )
            return tools

        return self._run(work)

    # -- session --

    def _run(self, work):
        if self._hermes_server:
            live = _hermes_live_tools(self._hermes_server)
            if live:
                return _run_sync(work(_HermesSession(live, self._timeout)),
                                 timeout=self._timeout + 5)
            if self._oauth:
                raise VisionError(
                    f"backend 'mcp' : '{self._hermes_server}' utilise OAuth et Hermes ne l'a pas "
                    "connecté dans ce processus ; ouvrir une conversation (Hermes connecte alors "
                    "ses serveurs MCP) puis réessayer"
                )
        transports = [self._transport] + (["sse"] if self._sse_fallback else [])
        last: Optional[Exception] = None
        for transport in transports:
            try:
                return _run_sync(self._session(work, transport), timeout=self._timeout + 5)
            except VisionToolError:
                raise
            except VisionError as exc:
                last = exc
            except concurrent.futures.TimeoutError as exc:
                raise VisionError(f"backend 'mcp' : délai dépassé ({self._timeout:.0f} s)") from exc
            except Exception as exc:
                last = VisionError(f"backend 'mcp' : {type(exc).__name__}: {exc}")
                last.__cause__ = exc
        assert last is not None
        raise last

    async def _session(self, work, transport: str):
        try:
            from mcp import ClientSession
        except ImportError as exc:
            raise VisionToolError("backend 'mcp' : le SDK 'mcp' n'est pas installé") from exc
        async with self._open(transport) as streams:
            read, write = streams[0], streams[1]
            async with ClientSession(read, write) as session:
                await session.initialize()
                return await work(session)

    def _open(self, transport: str):
        if transport == "stdio":
            try:
                from mcp import StdioServerParameters
                from mcp.client.stdio import stdio_client
            except ImportError as exc:
                raise VisionError("backend 'mcp' : transport stdio absent de ce SDK mcp") from exc
            # Environnement : celui, minimal, du SDK (PATH, HOME…) plus le env déclaré ;
            # pas tout l'environnement de la passerelle.
            return stdio_client(StdioServerParameters(
                command=self._command, args=self._args, env=self._env or None, cwd=self._cwd))
        if transport == "sse":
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
        raise VisionToolError(f"l'outil MCP a renvoyé une erreur : {_texts(result)[:300]}")
    structured = getattr(result, "structuredContent", None) or getattr(
        result, "structured_content", None
    )
    if isinstance(structured, dict) and structured:
        if set(structured) == {"result"}:
            return structured["result"]
        return structured
    text = _texts(result)
    if not text:
        raise VisionToolError("l'outil MCP n'a renvoyé aucun texte")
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


def _hermes_live_tools(server: str) -> dict[str, str]:
    from .hermes_mcp import live_tool_names

    return live_tool_names(server)


class _Tool:
    def __init__(self, name: str, description: str, schema: dict[str, Any]) -> None:
        self.name, self.description, self.inputSchema = name, description, schema


class _Listed:
    def __init__(self, tools: list[_Tool]) -> None:
        self.tools = tools


class _Content:
    def __init__(self, text: str) -> None:
        self.type, self.text = "text", text


class _Result:
    def __init__(self, text: str = "", structured: Any = None, error: bool = False) -> None:
        self.content = [_Content(text)] if text else []
        self.structuredContent = structured
        self.isError = error


class _HermesSession:
    """Interface de ``ClientSession`` (list_tools, call_tool) sur la connexion MCP de Hermes."""

    def __init__(self, live: dict[str, str], timeout: float) -> None:
        self._live = live  # {outil: nom dans le registre}
        self._timeout = timeout

    async def initialize(self) -> None:
        return None

    async def list_tools(self) -> _Listed:
        from tools.registry import registry

        tools = []
        for tool, full in sorted(self._live.items()):
            schema = registry.get_schema(full) or {}
            tools.append(_Tool(tool, str(schema.get("description") or ""),
                               schema.get("parameters") or {}))
        return _Listed(tools)

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> _Result:
        from tools.registry import registry

        full = self._live.get(name) or self._live.get(re.sub(r"[^A-Za-z0-9_]", "_", name))
        if full is None:
            known = ", ".join(sorted(self._live)) or "aucun"
            raise VisionToolError(f"l'outil MCP '{name}' n'existe pas sur ce serveur ({known})")
        raw = await asyncio.wait_for(asyncio.to_thread(registry.dispatch, full, arguments),
                                     timeout=self._timeout)
        try:
            data = json.loads(raw) if isinstance(raw, str) else raw
        except ValueError:
            return _Result(text=str(raw))
        if isinstance(data, dict) and data.get("error") and "result" not in data:
            return _Result(text=str(data["error"]), error=True)
        if isinstance(data, dict):
            result = data.get("result")
            structured = data.get("structuredContent")
            if isinstance(result, dict):
                return _Result(structured=result)
            if isinstance(result, list):
                return _Result(structured={"result": result})
            return _Result(text=str(result or ""), structured=structured)
        return _Result(text=str(data))


def _run_sync(coro, *, timeout: float):
    """Exécute une coroutine dans un thread dédié (évite toute boucle asyncio déjà active)."""
    pool = concurrent.futures.ThreadPoolExecutor(max_workers=1, thread_name_prefix="whoosh-mcp")
    try:
        return pool.submit(asyncio.run, coro).result(timeout=timeout)
    finally:
        pool.shutdown(wait=False)  # en cas de délai dépassé, ne pas bloquer l'appelant


async def _all_tools(session) -> list[Any]:
    result = await session.list_tools()
    return list(getattr(result, "tools", None) or [])


def _input_schema(tool: Any) -> dict[str, Any]:
    schema = getattr(tool, "inputSchema", None) or getattr(tool, "input_schema", None) or {}
    return schema if isinstance(schema, dict) else {}


async def _tool_schema(session, name: str) -> Optional[dict[str, Any]]:
    for tool in await _all_tools(session):
        if getattr(tool, "name", None) == name:
            return _input_schema(tool)
    return None


def _guess_image_arg(schema: dict[str, Any]) -> str:
    props = schema.get("properties") or {}
    for candidate in IMAGE_ARG_CANDIDATES:
        if candidate in props:
            return candidate
    for name, spec in props.items():
        if "image" in name.lower() or "img" in name.lower():
            return name
    strings = [n for n, spec in props.items() if (spec or {}).get("type") == "string"]
    required = [n for n in strings if n in set(schema.get("required") or [])]
    if len(required) == 1:
        return required[0]
    return strings[0] if len(strings) == 1 else ""


def _detect_image_arg(schema: Optional[dict[str, Any]], tool: str) -> str:
    if schema is None:
        raise VisionToolError(f"l'outil MCP '{tool}' n'existe pas sur ce serveur")
    guess = _guess_image_arg(schema)
    if not guess:
        params = ", ".join((schema.get("properties") or {}).keys()) or "aucun"
        raise VisionToolError(
            f"outil '{tool}' : argument image introuvable (paramètres : {params}) ; "
            "renseigne vision_mcp_image_arg"
        )
    return guess
