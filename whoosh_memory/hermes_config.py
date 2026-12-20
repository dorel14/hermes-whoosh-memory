"""Lecture de la configuration et des secrets de Hermes par ses API publiques, **dans la portée
du profil actif**.

- Configuration : ``hermes_cli.config.load_config_readonly``. Secrets : ``agent.secret_scope``
  (``get_secret``), puis ``hermes_cli.config.get_env_value`` (``.env`` du profil). Ces API
  appliquent la portée du profil (passerelle multiplexée : un profil ne lit jamais les valeurs
  d'un autre).
- **Une erreur de portée vaut « indisponible »** : pas de repli sur ``os.environ`` ni sur le
  ``HERMES_HOME`` du lancement, qui appartiennent au processus et peuvent être ceux d'un autre
  profil (revue du catalogue Hermes).
- Le repli sur l'environnement du processus ne sert que **hors de Hermes** (tests, outil
  autonome), quand ces modules ne s'importent pas.

``hermes plugins validate`` signale tout import d'un module interne de Hermes (règle 9 du
catalogue : surfaces publiques seulement) ; ``hermes_cli.config`` en fait partie.
"""

from __future__ import annotations

import ast
import logging
import os
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger(__name__)

__all__ = ["read_config", "string_list", "env_value", "secret"]


def read_config(hermes_home: Optional[Path] = None) -> dict[str, Any]:
    """Configuration fusionnée du profil courant (ne pas la modifier : cache partagé).

    Dans Hermes, une erreur de lecture donne ``{}`` (pas de lecture du ``config.yaml`` d'un
    autre profil). Hors de Hermes : ``<hermes_home>/config.yaml``."""
    try:
        from hermes_cli.config import load_config_readonly
    except ImportError:  # hors de Hermes : lecture directe
        return _read_yaml(hermes_home)
    try:
        data = load_config_readonly()
    except Exception as exc:  # erreur de portée ou config illisible : indisponible
        logger.debug("whoosh-memory: configuration du profil indisponible: %s", exc)
        return {}
    return data if isinstance(data, dict) else {}


def _read_yaml(hermes_home: Optional[Path]) -> dict[str, Any]:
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


class _ScopeError(Exception):
    """La portée du profil n'a pas pu être lue : la valeur est indisponible."""


def _scoped_secret(name: str) -> Optional[str]:
    """``get_secret`` de Hermes ; ``_ScopeError`` si la lecture échoue (ex.
    ``UnscopedSecretError``) ; environnement du processus seulement hors de Hermes."""
    try:
        from agent.secret_scope import get_secret
    except ImportError:  # hors de Hermes (tests, outil autonome)
        return os.environ.get(name)
    try:
        value = get_secret(name)
    except Exception as exc:
        raise _ScopeError(str(exc)) from exc
    return None if value is None else str(value)


def secret(name: str) -> str:
    """Secret déclaré par le plugin, lu dans la portée du profil actif
    (``agent.secret_scope.get_secret``, règle 11 du catalogue). ``""`` s'il est absent ou si la
    portée n'a pas pu être lue (jamais de repli sur l'environnement du processus)."""
    try:
        return (_scoped_secret(name) or "").strip()
    except _ScopeError as exc:
        logger.warning("whoosh-memory: secret %s indisponible (portée du profil) : %s", name, exc)
        return ""


def env_value(name: str) -> Optional[str]:
    """Variable du profil : portée de secrets de Hermes, puis ``.env`` du profil
    (``hermes_cli.config.get_env_value``, lui aussi limité à la portée). ``None`` si elle est
    absente ou si la portée n'a pas pu être lue."""
    try:
        value = _scoped_secret(name)
    except _ScopeError as exc:
        logger.warning("whoosh-memory: variable %s indisponible (portée du profil) : %s", name, exc)
        return None
    if value:
        return value
    try:
        from hermes_cli.config import get_env_value
    except ImportError:  # hors de Hermes : déjà lu dans l'environnement
        return value
    try:
        return get_env_value(name)
    except Exception as exc:
        logger.warning("whoosh-memory: variable %s indisponible (portée du profil) : %s", name, exc)
        return None
