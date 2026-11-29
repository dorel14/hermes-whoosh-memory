"""Réutilise les serveurs MCP déjà déclarés dans Hermes (``mcp_servers`` de ``config.yaml``).

Contrat (hermes-agent 374a44e1) :

- ``tools/mcp_tool_config.py:_load_mcp_config()`` : ``{nom: config}`` avec les ``${VAR}``
  résolus depuis le ``.env`` du profil et les serveurs suspects écartés ; utilisé en priorité
  (fonction privée : en cas d'absence, repli sur une lecture directe de ``config.yaml``).
- Clés d'une entrée : ``url`` (serveur HTTP ; sans ``url`` c'est un serveur stdio
  ``command``/``args``), ``headers`` (dict), ``transport`` (``"sse"``, sinon streamable
  HTTP avec repli SSE), ``auth`` (``"oauth"``), ``enabled`` (vrai par défaut).
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any, Optional

from .base import VisionError

MANUAL = "manuel"

_VAR_RE = re.compile(r"\$\{(?:env:)?([A-Za-z_][A-Za-z0-9_]*)\}")


def _truthy(value: Any) -> bool:
    if isinstance(value, str):
        return value.strip().lower() not in {"0", "false", "no", "off", ""}
    return bool(value)


def _interpolate(value: Any) -> Any:
    if isinstance(value, str):
        return _VAR_RE.sub(lambda m: os.environ.get(m.group(1), m.group(0)), value)
    if isinstance(value, dict):
        return {k: _interpolate(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_interpolate(v) for v in value]
    return value


def _hermes_home(hermes_home: Optional[Path]) -> Path:
    if hermes_home is not None:
        return Path(hermes_home)
    try:
        from hermes_constants import get_hermes_home

        return Path(get_hermes_home())
    except Exception:
        return Path(os.environ.get("HERMES_HOME") or Path.home() / ".hermes")


def load_servers(hermes_home: Optional[Path] = None) -> dict[str, dict[str, Any]]:
    """Tous les serveurs MCP déclarés dans Hermes, ``${VAR}`` résolus."""
    try:
        from tools.mcp_tool_config import _load_mcp_config

        servers = _load_mcp_config()
        if isinstance(servers, dict):
            return {str(k): dict(v) for k, v in servers.items() if isinstance(v, dict)}
    except Exception:
        pass
    path = _hermes_home(hermes_home) / "config.yaml"
    try:
        import yaml

        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except Exception:
        return {}
    servers = data.get("mcp_servers") if isinstance(data, dict) else None
    if not isinstance(servers, dict):
        return {}
    return {str(k): _interpolate(dict(v)) for k, v in servers.items() if isinstance(v, dict)}


def usable_servers(hermes_home: Optional[Path] = None) -> dict[str, dict[str, Any]]:
    """Serveurs HTTP/SSE activés et sans OAuth : ceux qu'un plugin peut joindre lui-même."""
    out = {}
    for name, cfg in load_servers(hermes_home).items():
        if not cfg.get("url") or not _truthy(cfg.get("enabled", True)):
            continue
        if str(cfg.get("auth") or "").strip().lower() == "oauth":
            continue
        out[name] = cfg
    return out


def describe_servers(hermes_home: Optional[Path] = None) -> list[dict[str, Any]]:
    """Inventaire lisible (sans secrets) de tous les serveurs déclarés, avec la raison
    pour laquelle un serveur n'est pas utilisable par le backend vision."""
    items = []
    for name, cfg in sorted(load_servers(hermes_home).items()):
        reason = ""
        if not cfg.get("url"):
            reason = "serveur stdio (command) : non pris en charge"
        elif not _truthy(cfg.get("enabled", True)):
            reason = "désactivé dans Hermes"
        elif str(cfg.get("auth") or "").strip().lower() == "oauth":
            reason = "authentification OAuth : non prise en charge, utiliser un jeton"
        items.append(
            {
                "name": name,
                "url": str(cfg.get("url") or ""),
                "transport": "sse" if cfg.get("transport") == "sse" else "streamable-http",
                "headers": sorted((cfg.get("headers") or {}).keys()),
                "usable": not reason,
                "reason": reason,
            }
        )
    return items


def connection(name: str, hermes_home: Optional[Path] = None) -> dict[str, Any]:
    """``{url, transport, headers, sse_fallback}`` d'un serveur déclaré dans Hermes."""
    servers = load_servers(hermes_home)
    cfg = servers.get(name)
    if cfg is None:
        known = ", ".join(sorted(servers)) or "aucun"
        raise VisionError(f"serveur MCP '{name}' introuvable dans Hermes (déclarés : {known})")
    if not cfg.get("url"):
        raise VisionError(f"serveur MCP '{name}' : serveur stdio, non pris en charge")
    if not _truthy(cfg.get("enabled", True)):
        raise VisionError(f"serveur MCP '{name}' : désactivé dans Hermes")
    if str(cfg.get("auth") or "").strip().lower() == "oauth":
        raise VisionError(f"serveur MCP '{name}' : OAuth non pris en charge, utiliser un jeton")
    headers = {str(k): str(v) for k, v in (cfg.get("headers") or {}).items()}
    unresolved = [k for k, v in headers.items() if _VAR_RE.search(v)]
    if unresolved:
        raise VisionError(
            f"serveur MCP '{name}' : variable non définie dans l'en-tête {', '.join(unresolved)}"
        )
    explicit_sse = cfg.get("transport") == "sse"
    return {
        "url": str(cfg["url"]),
        "transport": "sse" if explicit_sse else "streamable-http",
        "headers": headers,
        "sse_fallback": not explicit_sse,  # même comportement que Hermes
    }
