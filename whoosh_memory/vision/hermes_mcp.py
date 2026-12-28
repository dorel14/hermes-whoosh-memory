"""Réutilise les serveurs MCP déjà déclarés dans Hermes (``mcp_servers`` de ``config.yaml``).

Contrat (hermes-agent 374a44e1) :

- Lecture de ``mcp_servers`` par ``hermes_cli.config.load_config_readonly()`` (API publique,
  configuration fusionnée avec les ``${VAR}`` résolus) ; les ``${VAR}`` restants sont résolus
  dans la portée du profil (``hermes_config.env_value``) ; une erreur de portée les laisse
  non résolus, sans repli sur l'environnement du processus. Hors de Hermes, lecture directe de
  ``config.yaml`` et de l'environnement.
- Clés d'une entrée : ``url`` (serveur HTTP ; sans ``url`` c'est un serveur stdio
  ``command``/``args``/``env``/``cwd``), ``headers`` (dict), ``transport`` (``"sse"``, sinon
  streamable HTTP avec repli SSE), ``auth`` (``"oauth"``), ``enabled`` (vrai par défaut).

Tous les serveurs activés sont utilisables, par ordre de préférence :

1. **connexion de Hermes** : si Hermes a déjà connecté le serveur dans ce processus, ses outils
   sont dans le registre (``tools.registry``, API publique) sous ``mcp__<serveur>__<outil>`` ;
   l'appel passe par ``registry.dispatch``, quel que soit le transport (stdio, OAuth compris) ;
2. **connexion directe** : HTTP (URL et en-têtes déclarés) ou stdio (le plugin lance la commande
   déclarée, avec l'environnement minimal du SDK ``mcp`` plus le ``env`` de l'entrée). OAuth n'est
   possible que par la connexion de Hermes.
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
        from ..hermes_config import env_value

        return _VAR_RE.sub(lambda m: env_value(m.group(1)) or m.group(0), value)
    if isinstance(value, dict):
        return {k: _interpolate(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_interpolate(v) for v in value]
    return value


def _hermes_home(hermes_home: Optional[Path]) -> Optional[Path]:
    """Dossier du profil : celui reçu, sinon celui de la portée de Hermes. Une erreur de portée
    donne ``None`` (indisponible) ; ``HERMES_HOME`` du processus seulement hors de Hermes."""
    if hermes_home is not None:
        return Path(hermes_home)
    try:
        from hermes_constants import get_hermes_home
    except ImportError:  # hors de Hermes
        return Path(os.environ.get("HERMES_HOME") or Path.home() / ".hermes")
    try:
        return Path(get_hermes_home())
    except Exception:
        return None


def load_servers(hermes_home: Optional[Path] = None) -> dict[str, dict[str, Any]]:
    """Tous les serveurs MCP déclarés dans Hermes, ``${VAR}`` résolus dans la portée du profil
    (une variable indisponible reste ``${VAR}`` : jamais la valeur d'un autre profil)."""
    from ..hermes_config import read_config

    servers = read_config(_hermes_home(hermes_home)).get("mcp_servers")
    if not isinstance(servers, dict):
        return {}
    return {str(k): _interpolate(dict(v)) for k, v in servers.items() if isinstance(v, dict)}


def _is_oauth(cfg: dict[str, Any]) -> bool:
    return str(cfg.get("auth") or "").strip().lower() == "oauth"


def live_tool_names(server: str) -> dict[str, str]:
    """Outils que Hermes a déjà enregistrés pour ``server`` dans ce processus :
    ``{nom de l'outil: nom dans le registre}`` (vide hors de Hermes ou si non connecté)."""
    try:
        from tools.registry import registry
    except Exception:
        return {}
    prefix = "mcp__" + re.sub(r"[^A-Za-z0-9_]", "_", server) + "__"
    try:
        names = registry.get_all_tool_names()
    except Exception:
        return {}
    return {n[len(prefix):]: n for n in names if n.startswith(prefix)}


def usable_servers(hermes_home: Optional[Path] = None) -> dict[str, dict[str, Any]]:
    """Serveurs activés : HTTP, stdio, et OAuth (par la connexion de Hermes)."""
    return {name: cfg for name, cfg in load_servers(hermes_home).items()
            if (cfg.get("url") or cfg.get("command")) and _truthy(cfg.get("enabled", True))}


def describe_servers(hermes_home: Optional[Path] = None) -> list[dict[str, Any]]:
    """Inventaire des serveurs déclarés, **sans détail de connexion** : jamais l'URL, la commande,
    les arguments ni les en-têtes (``${VAR}`` résolues, ils peuvent porter un secret). Seulement le
    nom, le transport, OAuth, la connexion de Hermes active ou non, et la raison pour laquelle un
    serveur n'est pas utilisable. Sert au modèle (outil) comme à la page de réglages."""
    items = []
    for name, cfg in sorted(load_servers(hermes_home).items()):
        stdio = not cfg.get("url")
        reason = ""
        if stdio and not cfg.get("command"):
            reason = "ni url ni command"
        elif not _truthy(cfg.get("enabled", True)):
            reason = "désactivé dans Hermes"
        live = bool(live_tool_names(name))
        items.append(
            {
                "name": name,
                "transport": "stdio" if stdio else (
                    "sse" if cfg.get("transport") == "sse" else "streamable-http"),
                "oauth": _is_oauth(cfg),
                "live": live,
                "usable": not reason,
                "reason": reason,
            }
        )
    return items


def connection(name: str, hermes_home: Optional[Path] = None) -> dict[str, Any]:
    """Paramètres de connexion d'un serveur déclaré dans Hermes : ``hermes_server`` (pour la
    connexion de Hermes), puis ``url``/``transport``/``headers``/``sse_fallback`` (HTTP) ou
    ``command``/``args``/``env``/``cwd`` (stdio), ``oauth``."""
    servers = load_servers(hermes_home)
    cfg = servers.get(name)
    if cfg is None:
        known = ", ".join(sorted(servers)) or "aucun"
        raise VisionError(f"serveur MCP '{name}' introuvable dans Hermes (déclarés : {known})")
    if not _truthy(cfg.get("enabled", True)):
        raise VisionError(f"serveur MCP '{name}' : désactivé dans Hermes")
    base = {"hermes_server": name, "oauth": _is_oauth(cfg)}
    if not cfg.get("url"):
        if not cfg.get("command"):
            raise VisionError(f"serveur MCP '{name}' : ni url ni command")
        env = {str(k): str(v) for k, v in (cfg.get("env") or {}).items()}
        unresolved = [k for k, v in env.items() if _VAR_RE.search(v)]
        if unresolved:
            raise VisionError(
                f"serveur MCP '{name}' : variable non définie dans env {', '.join(unresolved)}"
            )
        return {**base, "url": "", "transport": "stdio", "headers": {}, "sse_fallback": False,
                "command": str(cfg["command"]),
                "args": [str(a) for a in (cfg.get("args") or [])],
                "env": env, "cwd": str(cfg.get("cwd") or "") or None}
    headers = {str(k): str(v) for k, v in (cfg.get("headers") or {}).items()}
    unresolved = [k for k, v in headers.items() if _VAR_RE.search(v)]
    if unresolved:
        raise VisionError(
            f"serveur MCP '{name}' : variable non définie dans l'en-tête {', '.join(unresolved)}"
        )
    explicit_sse = cfg.get("transport") == "sse"
    return {
        **base,
        "url": str(cfg["url"]),
        "transport": "sse" if explicit_sse else "streamable-http",
        "headers": headers,
        "sse_fallback": not explicit_sse,  # même comportement que Hermes
    }