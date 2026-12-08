"""Backends vision configurables : ``none`` | ``hermes`` | ``mcp`` | ``openai``.

``build_backend(config)`` construit le backend à partir de la configuration du
plugin (``config.json``) ; les secrets sont lus dans l'environnement du profil
(Hermes les range dans ``.env`` via les champs ``secret`` du schéma).
"""

from __future__ import annotations

import io
import json
import mimetypes
import os
from pathlib import Path
from typing import Any, Optional

from . import hermes_mcp
from .base import VisionError, VisionResult, VisionToolError, auth_headers, result_from_payload
from .hermes_backend import AUX_TASK_KEY, HermesVisionBackend, register_aux_task
from .mcp_backend import IMAGE_MODES, TRANSPORTS, MCPVisionBackend
from .openai_backend import OpenAIVisionBackend

__all__ = [
    "BACKENDS",
    "AUX_TASK_KEY",
    "VisionError",
    "VisionResult",
    "VisionToolError",
    "hermes_mcp",
    "build_backend",
    "config_schema",
    "load_image",
    "register_aux_task",
    "result_from_payload",
    "SECRET_ENV",
]

BACKENDS = ("none", "hermes", "mcp", "openai")
AUTH_MODES = ("none", "bearer", "header", "basic")
IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp", ".tif", ".tiff", ".heic"}

#: Variable d'environnement du secret (jeton, clé ou mot de passe) du backend vision.
SECRET_ENV = "WHOOSH_MEMORY_VISION_TOKEN"


def _secret() -> str:
    from ..hermes_config import secret

    return secret(SECRET_ENV)


def build_backend(config: dict[str, Any], hermes_home: Optional[Path] = None) -> Optional[Any]:
    """Backend vision configuré, ou ``None`` si ``vision_backend`` vaut ``none``.

    En mode ``mcp`` avec ``vision_mcp_server`` renseigné, l'URL, le transport et les en-têtes
    (jeton compris) viennent du serveur déclaré dans Hermes ; les champs manuels sont ignorés."""
    kind = str(config.get("vision_backend") or "none").strip().lower()
    timeout = float(config.get("vision_timeout", 120) or 120)
    if kind == "none":
        return None
    if kind == "hermes":
        return HermesVisionBackend(timeout=timeout)
    server = str(config.get("vision_mcp_server") or hermes_mcp.MANUAL).strip()
    from_hermes = kind == "mcp" and server not in ("", hermes_mcp.MANUAL)

    def manual_headers() -> dict[str, str]:
        return auth_headers(
            str(config.get("vision_auth") or "none"),
            token=_secret(),
            header=str(config.get("vision_auth_header") or ""),
            username=str(config.get("vision_auth_username") or ""),
        )

    if kind == "mcp":
        extra = config.get("vision_mcp_extra_args") or {}
        if isinstance(extra, str):
            try:
                extra = json.loads(extra) if extra.strip() else {}
            except ValueError as exc:
                raise VisionError("vision_mcp_extra_args n'est pas du JSON valide") from exc
        if not isinstance(extra, dict):
            raise VisionError("vision_mcp_extra_args doit être un objet JSON")
        if from_hermes:
            conn = hermes_mcp.connection(server, hermes_home)
        else:
            conn = {
                "url": str(config.get("vision_mcp_url") or ""),
                "transport": str(config.get("vision_mcp_transport") or "sse"),
                "headers": manual_headers(),
                "sse_fallback": False,
            }
        return MCPVisionBackend(
            url=conn["url"],
            transport=conn["transport"],
            headers=conn["headers"],
            sse_fallback=conn["sse_fallback"],
            tool=str(config.get("vision_mcp_tool") or "caption"),
            image_arg=str(config.get("vision_mcp_image_arg") or ""),
            image_mode=str(config.get("vision_mcp_image_mode") or "base64"),
            prompt_arg=str(config.get("vision_mcp_prompt_arg") or ""),
            default_prompt=str(config.get("vision_mcp_prompt") or ""),
            extra_args=extra,
            path_map=str(config.get("vision_mcp_path_map") or ""),
            url_base=str(config.get("vision_mcp_url_base") or ""),
            timeout=timeout,
        )
    if kind == "openai":
        return OpenAIVisionBackend(
            base_url=str(config.get("vision_openai_base_url") or ""),
            model=str(config.get("vision_openai_model") or ""),
            headers=manual_headers(),
            timeout=timeout,
            json_mode=bool(config.get("vision_openai_json_mode", True)),
        )
    raise VisionError(f"vision_backend inconnu : {kind!r} ({', '.join(BACKENDS)})")


def load_image(path: str | os.PathLike[str], *, max_side: int = 1280) -> tuple[bytes, str]:
    """Lit une image ; la réduit (JPEG) si Pillow est disponible et qu'elle dépasse ``max_side``."""
    p = Path(path)
    if p.suffix.lower() not in IMAGE_SUFFIXES:
        raise VisionError(f"extension non prise en charge : {p.suffix or '(aucune)'}")
    if not p.is_file():
        raise VisionError(f"fichier introuvable : {p}")
    raw = p.read_bytes()
    mime = mimetypes.guess_type(p.name)[0] or "image/jpeg"
    try:
        from PIL import Image, ImageOps
    except ImportError:
        return raw, mime
    try:
        with Image.open(io.BytesIO(raw)) as im:
            im = ImageOps.exif_transpose(im)
            if max(im.size) <= max_side and mime in {"image/jpeg", "image/png", "image/webp"}:
                return raw, mime
            im.thumbnail((max_side, max_side))
            if im.mode not in ("RGB", "L"):
                im = im.convert("RGB")
            out = io.BytesIO()
            im.save(out, format="JPEG", quality=85)
            return out.getvalue(), "image/jpeg"
    except Exception:
        return raw, mime


def config_schema(hermes_home: Optional[Path] = None) -> list[dict[str, Any]]:
    """Champs du formulaire (dashboard / ``hermes memory setup``) ; ``when`` masque les
    champs qui ne concernent pas le backend choisi. La liste des serveurs MCP proposés est
    lue dans la configuration Hermes à chaque appel."""
    servers = [hermes_mcp.MANUAL, *sorted(hermes_mcp.usable_servers(hermes_home))]
    # ``when`` n'accepte qu'une valeur (comparaison de chaînes côté Hermes) : les champs
    # d'authentification, communs à mcp et openai, restent donc toujours visibles.
    mcp = {"vision_backend": "mcp"}
    mcp_manual = {"vision_backend": "mcp", "vision_mcp_server": hermes_mcp.MANUAL}
    openai = {"vision_backend": "openai"}
    return [
        {
            "key": "vision_backend",
            "label": "Backend vision",
            "description": (
                "Modèle qui décrit les photos. none : désactivé ; hermes : modèle vision de "
                "Hermes (tâche auxiliaire whoosh_memory_vision) ; mcp : serveur MCP ; "
                "openai : API compatible OpenAI (Ollama, LM Studio, vLLM…)."
            ),
            "choices": list(BACKENDS),
            "default": "none",
        },
        {
            "key": "vision_timeout",
            "label": "Délai max par image (s)",
            "type": "integer",
            "default": 120,
            "minimum": 5,
            "maximum": 900,
        },
        {
            "key": "vision_auth",
            "label": "Authentification (mcp manuel / openai)",
            "choices": list(AUTH_MODES),
            "default": "none",
        },
        {
            "key": "vision_token",
            "label": "Jeton / clé / mot de passe",
            "description": f"Rangé dans le .env du profil ({SECRET_ENV}).",
            "secret": True,
            "env_var": SECRET_ENV,
        },
        {
            "key": "vision_auth_header",
            "label": "Nom de l'en-tête (mode header)",
            "placeholder": "X-API-Key",
            "default": "",
        },
        {
            "key": "vision_auth_username",
            "label": "Utilisateur (mode basic)",
            "default": "",
        },
        {
            "key": "vision_mcp_server",
            "label": "Serveur MCP",
            "description": (
                "Un serveur déjà déclaré dans Hermes (mcp_servers) : son URL, son transport et "
                "ses en-têtes (jeton compris) sont repris. « manuel » pour tout saisir ici."
            ),
            "choices": servers,
            "default": hermes_mcp.MANUAL,
            "when": mcp,
        },
        {
            "key": "vision_mcp_url",
            "label": "URL du serveur MCP",
            "placeholder": "http://192.168.1.20:8000/sse",
            "default": "",
            "when": mcp_manual,
        },
        {
            "key": "vision_mcp_transport",
            "label": "Transport MCP",
            "choices": list(TRANSPORTS),
            "default": "sse",
            "when": mcp_manual,
        },
        {"key": "vision_mcp_tool", "label": "Outil MCP", "default": "caption", "when": mcp},
        {
            "key": "vision_mcp_image_arg",
            "label": "Argument image de l'outil (vide : détection automatique)",
            "default": "",
            "when": mcp,
        },
        {
            "key": "vision_mcp_image_mode",
            "label": "Format de l'image",
            "description": "base64, data_url (data:image/...;base64,...), path (chemin vu par le "
            "serveur) ou url (vision_mcp_url_base + chemin).",
            "choices": list(IMAGE_MODES),
            "default": "base64",
            "when": mcp,
        },
        {
            "key": "vision_mcp_prompt_arg",
            "label": "Argument consigne (vide si l'outil n'en prend pas)",
            "description": "Nom du paramètre de l'outil qui reçoit la consigne (ex. question, "
            "prompt). Sans lui, aucune consigne n'est envoyée.",
            "default": "",
            "when": mcp,
        },
        {
            "key": "vision_mcp_prompt",
            "label": "Consigne envoyée à l'outil (vide : consigne par défaut)",
            "description": "Texte passé dans l'argument consigne pour décrire une image "
            "(whoosh_vision_test, index d'images). Une collection de photos peut avoir sa "
            "propre consigne.",
            "placeholder": "Describe this photo in detail: setting, outfit, pose.",
            "default": "",
            "when": mcp,
        },
        {
            "key": "vision_mcp_extra_args",
            "label": "Arguments fixes (JSON)",
            "placeholder": '{"length": "normal"}',
            "default": "",
            "when": mcp,
        },
        {
            "key": "vision_mcp_path_map",
            "label": "Correspondance de chemins (mode path/url)",
            "placeholder": "/opt/data/photos=/srv/photos",
            "default": "",
            "when": mcp,
        },
        {
            "key": "vision_mcp_url_base",
            "label": "URL de base des images (mode url)",
            "default": "",
            "when": mcp,
        },
        {
            "key": "vision_openai_base_url",
            "label": "URL de l'API",
            "placeholder": "http://192.168.1.20:11434/v1",
            "default": "",
            "when": openai,
        },
        {
            "key": "vision_openai_model",
            "label": "Modèle",
            "placeholder": "moondream / llava / qwen2.5vl",
            "default": "",
            "when": openai,
        },
        {
            "key": "vision_openai_json_mode",
            "label": "Demander une réponse JSON (response_format)",
            "type": "boolean",
            "default": True,
            "when": openai,
        },
    ]
