"""Vérification des dépendances du plugin dans l'environnement Python de Hermes.

Hermes (PM) installe les dépendances déclarées dans ``pyproject.toml`` (whoosh-ng, numpy,
Pillow, libembedding-ng là où il a une roue) dans son environnement partagé quand le plugin est
**activé** (``plugins.enabled``) et que l'utilisateur accepte les dépendances, puis les garde à
chaque ``hermes update``. Rien ne doit être installé à la main avec pip : une mise à jour de
Hermes reconstruit l'environnement sans ce qui n'est pas déclaré.

Si le plugin n'y figure pas, ou si l'installation a été refusée ou a échoué, le
module ``whoosh`` manque : la mémoire passe en BM25 simple (repli intégré) et l'index des skills,
les collections et la veille ne fonctionnent pas. Ce module le détecte et dit quoi faire.
"""

from __future__ import annotations

import sys
from typing import Any, Optional

__all__ = ["dependency_status", "missing_message", "is_missing_whoosh"]

PLUGIN_ID = "whoosh-memory"
REQUIREMENT = "whoosh-ng[vector]>=8.0.0,<9"


def _version(dist: str) -> Optional[str]:
    try:
        from importlib.metadata import version

        return version(dist)
    except Exception:
        return None


def _plugin_enabled() -> Optional[bool]:
    """``True`` / ``False`` selon ``plugins.enabled`` ; ``None`` si la config est illisible."""
    try:
        from .hermes_config import read_config, string_list

        cfg = read_config(None) or {}
        plugins = cfg.get("plugins") or {}
        enabled = plugins.get("enabled") if isinstance(plugins, dict) else None
        if enabled is None:
            return None
        return PLUGIN_ID in string_list(enabled)
    except Exception:
        return None


def dependency_status(lang: str = "en") -> dict[str, Any]:
    """``{ok, whoosh_ng, vectors, python, plugin_enabled, message}`` ; ``message`` (si whoosh-ng
    manque) en français pour ``lang`` « fr… », sinon en anglais."""
    try:
        import whoosh  # noqa: F401

        whoosh_ok = True
    except Exception:
        whoosh_ok = False
    try:
        import numpy  # noqa: F401
        import whoosh_modern  # noqa: F401

        vectors = True
    except Exception:
        vectors = False
    enabled = _plugin_enabled()
    status: dict[str, Any] = {
        "ok": whoosh_ok,
        "whoosh_ng": _version("whoosh-ng") if whoosh_ok else None,
        "vectors": vectors,
        "python": sys.executable,
        "plugin_enabled": enabled,
    }
    if not whoosh_ok:
        status["message"] = missing_message(enabled, lang)
    return status


def missing_message(enabled: Optional[bool] = None, lang: str = "en") -> str:
    """Explication et marche à suivre quand ``whoosh-ng`` manque."""
    if enabled is None:
        enabled = _plugin_enabled()
    py = sys.executable
    if str(lang or "").lower().startswith("fr"):
        text = (
            f"whoosh-ng n'est pas installé dans l'environnement Python de Hermes ({py}). La "
            "mémoire fonctionne en BM25 simple, mais l'index des skills, les collections et la "
            "veille sont indisponibles. "
        )
        if enabled is False:
            return text + (
                f"Le plugin n'est pas dans plugins.enabled : Hermes n'installe ses dépendances "
                f"qu'à l'activation. Lancez « hermes plugins enable {PLUGIN_ID} », acceptez "
                "l'installation des dépendances, puis redémarrez Hermes."
            )
        return text + (
            f"Les dépendances du plugin ({REQUIREMENT}) n'ont pas été installées : « hermes pm "
            "status » dit pourquoi (conflit avec une version figée de Hermes, refus). Lancez « "
            f"hermes plugins disable {PLUGIN_ID} » puis « hermes plugins enable {PLUGIN_ID} » en "
            "acceptant les dépendances, ou « hermes pm repair » si l'environnement est abîmé, "
            "puis redémarrez Hermes. N'installez rien avec pip : une mise à jour de Hermes "
            "l'effacerait."
        )
    text = (
        f"whoosh-ng is not installed in Hermes' Python environment ({py}). Memory runs as plain "
        "BM25, but the skills index, collections and research (veille) are unavailable. "
    )
    if enabled is False:
        return text + (
            f"The plugin is not in plugins.enabled, and Hermes only installs a plugin's "
            f"dependencies when it is enabled: run \"hermes plugins enable {PLUGIN_ID}\", accept "
            "the dependencies, then restart Hermes."
        )
    return text + (
        f"The plugin's dependencies ({REQUIREMENT}) were not installed: \"hermes pm status\" "
        "says why (a conflict with a version Hermes pins, a refusal). Run \"hermes plugins "
        f"disable {PLUGIN_ID}\" then \"hermes plugins enable {PLUGIN_ID}\", accepting the "
        "dependencies, or \"hermes pm repair\" if the environment is damaged, then restart "
        "Hermes. Do not install anything with pip: a Hermes update would remove it."
    )


def is_missing_whoosh(exc: BaseException) -> bool:
    """Erreur due à l'absence de whoosh-ng (``No module named 'whoosh'``)."""
    return isinstance(exc, ModuleNotFoundError) and str(getattr(exc, "name", "") or "").split(
        ".")[0] in ("whoosh", "whoosh_modern")
