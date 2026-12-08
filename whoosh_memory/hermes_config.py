"""Lecture de la configuration de Hermes par l'API publique (``hermes_cli.config``).

``hermes plugins validate`` signale tout import d'un module interne de Hermes (règle 9 du
catalogue : surfaces publiques seulement) ; ``hermes_cli.config`` en fait partie. Hors de Hermes
(tests, outil autonome), repli sur une lecture directe de ``<home>/config.yaml``.
"""

from __future__ import annotations

import ast
import os
from pathlib import Path
from typing import Any, Optional

__all__ = ["read_config", "string_list", "env_value", "secret"]


def read_config(hermes_home: Optional[Path] = None) -> dict[str, Any]:
    """Configuration fusionnée du profil courant (ne pas la modifier : cache partagé)."""
    try:
        from hermes_cli.config import load_config_readonly

        data = load_config_readonly()
        if isinstance(data, dict):
            return data
    except Exception:
        pass
    home = Path(hermes_home) if hermes_home else Path(
        os.environ.get("HERMES_HOME") or Path.home() / ".hermes")
    try:
        import yaml

        data = yaml.safe_load((home / "config.yaml").read_text(encoding="utf-8")) or {}
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def string_list(value: Any) -> list[str]:
    """Liste de chaînes ; accepte la forme ``"[...]"`` que laisse ``hermes config set``."""
    if isinstance(value, str):
        text = value.strip()
        if text.startswith("["):
            try:
                value = ast.literal_eval(text)
            except (ValueError, SyntaxError):
                return [text]
        else:
            return [text] if text else []
    if isinstance(value, (list, tuple, set)):
        return [str(v).strip() for v in value if str(v).strip()]
    return []


def secret(name: str) -> str:
    """Secret déclaré par le plugin, lu par la portée de secrets de Hermes
    (``agent.secret_scope.get_secret`` : respecte le profil actif, règle 11 du catalogue)."""
    try:
        from agent.secret_scope import get_secret

        return str(get_secret(name) or "").strip()
    except Exception:  # hors de Hermes (tests, outil autonome)
        return os.environ.get(name, "").strip()


def env_value(name: str) -> Optional[str]:
    """Variable du profil : portée de secrets de Hermes, puis ``.env`` (API publique)."""
    value = secret(name)
    if value:
        return value
    try:
        from hermes_cli.config import get_env_value

        return get_env_value(name)
    except Exception:
        return os.environ.get(name)
