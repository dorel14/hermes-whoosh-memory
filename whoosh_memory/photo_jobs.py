"""Description des photos : fonction ``describe(path, fields)`` construite à partir du backend
vision configuré et de la consigne de la collection.

Partagé par le fournisseur (outils de l'agent) et l'onglet du dashboard.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Optional

from . import vision
from .photo_schema import build_json_schema, build_prompt

__all__ = ["make_describer"]

Describe = Callable[[str, list[Any]], tuple[Any, str]]


#: Langue des descriptions de photos selon la langue de Hermes (réglage ``photos_language=auto``).
_LANGUAGE_NAMES = {"fr": "French", "en": "English"}


def description_language(config: dict[str, Any], hermes_home: Optional[Path]) -> str:
    """Langue dans laquelle le modèle de vision écrit les valeurs : ``photos_language`` (ex.
    « French », « German »), ou ``auto`` : celle de Hermes (français ou anglais)."""
    chosen = str(config.get("photos_language") or "auto").strip()
    if chosen.lower() != "auto":
        return chosen
    from . import i18n

    return _LANGUAGE_NAMES[i18n.hermes_language(hermes_home)]


def make_describer(
    config: dict[str, Any], hermes_home: Optional[Path], entry: dict[str, Any]
) -> tuple[Optional[Describe], list[str]]:
    """``(describe, remarques)`` ; ``describe`` vaut ``None`` sans backend utilisable."""
    notes: list[str] = []
    try:
        backend = vision.build_backend(config, hermes_home)
    except vision.VisionError as exc:
        return None, [f"backend vision inutilisable : {exc}"]
    if backend is None:
        return None, ["aucun backend vision configuré (vision_backend = none) : seules les "
                      "descriptions déjà en cache sont indexées"]
    instructions = str(entry.get("prompt") or "")
    language = description_language(config, hermes_home)
    mode = str(entry.get("prompt_mode") or "complete")
    if getattr(backend, "accepts_prompt", True) is False:
        notes.append("l'outil MCP ne reçoit pas de consigne (vision_mcp_prompt_arg vide) : "
                     "seul le champ « description… » sera rempli")

    def describe(path: str, fields: list[Any]) -> tuple[Any, str]:
        image, mime = vision.load_image(path)
        schema = None if mode == "replace" and instructions else build_json_schema(fields)
        return backend.describe_raw(
            image, mime, prompt=build_prompt(fields, instructions, mode, language),
            json_schema=schema, path=path,
        )

    return describe, notes
