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
from .mcp_backend import IMAGE_MODES, MCPVisionBackend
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
    "load_video",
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

    En mode ``mcp`` avec ``vision_mcp_server`` renseigné, la connexion vient du serveur déclaré
    dans Hermes (connexion de Hermes si elle est ouverte, sinon HTTP avec ses en-têtes ou stdio
    avec sa commande) ; les champs manuels sont ignorés."""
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
            hermes_server=str(conn.get("hermes_server") or ""),
            oauth=bool(conn.get("oauth")),
            command=str(conn.get("command") or ""),
            args=conn.get("args"),
            env=conn.get("env"),
            cwd=conn.get("cwd"),
            tool=str(config.get("vision_mcp_tool") or "caption"),
            image_arg=str(config.get("vision_mcp_image_arg") or ""),
            image_mode=str(config.get("vision_mcp_image_mode") or "base64"),
            prompt_arg=str(config.get("vision_mcp_prompt_arg") or ""),
            schema_arg=str(config.get("vision_mcp_schema_arg") or ""),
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


VIDEO_SUFFIXES = {".gif", ".mp4", ".webm", ".mov", ".mkv", ".m4v"}
_VIDEO_MIME = {".gif": "image/gif", ".mp4": "video/mp4", ".webm": "video/webm",
               ".mov": "video/quicktime", ".mkv": "video/x-matroska", ".m4v": "video/mp4"}


def load_video(path: str | os.PathLike[str], *, max_mb: float = 9) -> tuple[bytes, str]:
    """Lit un GIF animé ou une courte vidéo tel quel (pas de réduction : le serveur MCP en
    extrait les images). Au-delà de ``max_mb`` Mo : :class:`VisionError`."""
    p = Path(path)
    suffix = p.suffix.lower()
    if suffix not in VIDEO_SUFFIXES:
        raise VisionError(f"extension vidéo non prise en charge : {p.suffix or '(aucune)'}")
    if not p.is_file():
        raise VisionError(f"fichier introuvable : {p}")
    size = p.stat().st_size
    if size > max_mb * 1024 * 1024:
        raise VisionError(f"vidéo trop lourde ({size / 1048576:.1f} Mo > {max_mb:g} Mo)")
    return p.read_bytes(), _VIDEO_MIME[suffix]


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
    """Champs du formulaire de réglage du modèle de vision (page Whoosh Memory).

    Ces champs ne sont affichés que par l'interface du plugin (onglet, page Webapp / Desktop),
    qui comprend deux conditions d'affichage :

    - ``when`` : toutes les clés doivent valoir la valeur indiquée (une liste = une des valeurs) ;
    - ``show_if`` : liste de conditions ``when`` ; le champ est affiché si l'une est vraie.

    ``choice_labels`` donne un libellé lisible à chaque valeur de ``choices``. Le champ
    ``vision_mcp_server`` porte ``servers`` : les serveurs MCP déclarés dans Hermes (sans secret),
    pour afficher d'où viennent l'URL et l'authentification quand on en choisit un.
    """
    usable = hermes_mcp.usable_servers(hermes_home)
    servers = [hermes_mcp.MANUAL, *sorted(usable)]
    mcp = {"vision_backend": "mcp"}
    mcp_manual = {"vision_backend": "mcp", "vision_mcp_server": hermes_mcp.MANUAL}
    openai = {"vision_backend": "openai"}
    # L'authentification ne se saisit ici que pour un serveur MCP manuel ou une API OpenAI :
    # un serveur déclaré dans Hermes apporte ses propres en-têtes (jeton compris).
    own_auth = [mcp_manual, openai]

    def with_auth(modes: list[str]) -> list[dict[str, Any]]:
        return [dict(cond, vision_auth=modes) for cond in own_auth]

    return [
        {
            "key": "vision_backend",
            "label": "Modèle de vision",
            "description": (
                "Modèle qui décrit les photos des collections. Hermes : le modèle vision configuré "
                "dans Hermes ; serveur MCP : un outil de description d'image (ex. moondream) ; "
                "API compatible OpenAI : Ollama, LM Studio, vLLM…"
            ),
            "choices": list(BACKENDS),
            "choice_labels": {
                "none": "Aucun (photos non décrites)",
                "hermes": "Modèle vision de Hermes",
                "mcp": "Serveur MCP",
                "openai": "API compatible OpenAI",
            },
            "default": "none",
        },
        {
            "key": "vision_mcp_server",
            "label": "Serveur MCP",
            "description": (
                "Un serveur déjà déclaré dans Hermes (mcp_servers), HTTP ou stdio : sa connexion "
                "et son authentification sont reprises, rien à ressaisir. « Saisie manuelle » "
                "pour un serveur HTTP que Hermes ne connaît pas."
            ),
            "choices": servers,
            "choice_labels": {hermes_mcp.MANUAL: "Saisie manuelle"},
            "servers": describe_servers_safe(hermes_home),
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
            "choices": ["sse", "streamable-http"],
            "choice_labels": {"sse": "SSE", "streamable-http": "Streamable HTTP"},
            "default": "sse",
            "when": mcp_manual,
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
            "description": "Modèles listés par le serveur (GET /models).",
            "options": "vision_openai_model",
            "default": "",
            "when": openai,
        },
        {
            "key": "vision_auth",
            "label": "Authentification",
            "choices": list(AUTH_MODES),
            "choice_labels": {
                "none": "Aucune",
                "bearer": "Jeton (Authorization: Bearer)",
                "header": "Clé dans un en-tête",
                "basic": "Utilisateur et mot de passe",
            },
            "default": "none",
            "show_if": own_auth,
        },
        {
            "key": "vision_auth_header",
            "label": "Nom de l'en-tête",
            "placeholder": "X-API-Key",
            "default": "",
            "show_if": with_auth(["header"]),
        },
        {
            "key": "vision_auth_username",
            "label": "Utilisateur",
            "default": "",
            "show_if": with_auth(["basic"]),
        },
        {
            "key": "vision_token",
            "label": "Jeton, clé ou mot de passe",
            "description": f"Rangé dans le .env du profil ({SECRET_ENV}), jamais affiché.",
            "secret": True,
            "env_var": SECRET_ENV,
            "show_if": with_auth(["bearer", "header", "basic"]),
        },
        {
            "key": "vision_mcp_tool",
            "label": "Outil MCP",
            "description": "Nom de l'outil du serveur qui décrit une image.",
            "default": "caption",
            "when": mcp,
        },
        {
            "key": "vision_mcp_image_arg",
            "label": "Argument image de l'outil",
            "description": "Vide : détection automatique (image, image_url, image_base64, path…).",
            "default": "",
            "tool_param": True,
            "when": mcp,
        },
        {
            "key": "vision_mcp_image_mode",
            "label": "Format de l'image",
            "description": "Ce que l'outil attend dans l'argument image.",
            "choices": list(IMAGE_MODES),
            "choice_labels": {
                "base64": "Base64",
                "data_url": "Data URL (data:image/…;base64,…)",
                "path": "Chemin du fichier vu par le serveur",
                "url": "URL de l'image",
            },
            "default": "base64",
            "when": mcp,
        },
        {
            "key": "vision_mcp_path_map",
            "label": "Correspondance de chemins",
            "description": "Chemin local=chemin vu par le serveur, si les photos y sont montées "
            "ailleurs.",
            "placeholder": "/opt/data/photos=/srv/photos",
            "default": "",
            "when": {"vision_backend": "mcp", "vision_mcp_image_mode": ["path", "url"]},
        },
        {
            "key": "vision_mcp_url_base",
            "label": "URL de base des images",
            "placeholder": "http://192.168.1.20:8080/photos",
            "default": "",
            "when": {"vision_backend": "mcp", "vision_mcp_image_mode": "url"},
        },
        {
            "key": "vision_mcp_prompt_arg",
            "label": "Argument consigne de l'outil",
            "description": "Nom du paramètre qui reçoit la consigne (ex. question, prompt). Vide "
            "si l'outil n'en prend pas : aucune consigne n'est alors envoyée.",
            "default": "",
            "tool_param": True,
            "when": mcp,
        },
        {
            "key": "vision_mcp_schema_arg",
            "label": "Argument schéma de l'outil",
            "description": "Paramètre qui reçoit le schéma JSON des champs attendus quand une "
            "collection de photos est décrite (ex. schema, json_schema). Vide : détecté parmi les "
            "paramètres de l'outil ; none : jamais envoyé. Si l'outil demande aussi un mode JSON, "
            "ajoute-le dans les arguments fixes (ex. {\"format\": \"json\"}).",
            "default": "",
            "tool_param": True,
            "when": mcp,
        },
        {
            "key": "vision_mcp_prompt",
            "label": "Consigne par défaut",
            "description": "Texte envoyé pour décrire une image (vide : consigne intégrée). Une "
            "collection de photos peut avoir sa propre consigne.",
            "placeholder": "Describe this photo in detail: setting, outfit, pose.",
            "default": "",
            "multiline": True,
            "when": mcp,
        },
        {
            "key": "vision_mcp_extra_args",
            "label": "Arguments fixes (JSON)",
            "description": "Options passées telles quelles à l'outil MCP à chaque appel (ex. "
            "longueur de la réponse). Ce n'est pas le format de la description : les champs "
            "attendus se "
            "définissent dans chaque collection de photos (« Champs à remplir pour chaque "
            "photo »).",
            "placeholder": '{"length": "normal"}',
            "default": "",
            "when": mcp,
        },
        {
            "key": "vision_openai_json_mode",
            "label": "Demander une réponse JSON (response_format)",
            "description": "Pour une collection de photos, le schéma des champs est envoyé "
            "(json_schema) ; si le serveur le refuse, simple réponse JSON (json_object).",
            "type": "boolean",
            "default": True,
            "when": openai,
        },
        {
            "key": "vision_timeout",
            "label": "Délai max par image (s)",
            "type": "integer",
            "default": 120,
            "minimum": 5,
            "maximum": 900,
            "when": {"vision_backend": ["hermes", "mcp", "openai"]},
        },
    ]


def describe_servers_safe(hermes_home: Optional[Path] = None) -> list[dict[str, Any]]:
    """Serveurs MCP déclarés dans Hermes, sans détail de connexion (voir ``describe_servers``)."""
    try:
        return hermes_mcp.describe_servers(hermes_home)
    except Exception:  # configuration illisible : le formulaire reste utilisable
        return []
