"""Mémoire visuelle : photos, GIF et vidéos qu'un utilisateur partage avec l'agent.

Hermes range chaque pièce jointe reçue dans le cache du profil (``cache/images``,
``cache/videos``, ``cache/documents``) et la supprime au bout de 24 h ; son chemin figure dans le
message transmis au plugin. Avec ``media_memory`` = ``auto``, chaque média reçu est copié dans
``whoosh-memory/media/`` (dédoublonné par empreinte), décrit par le modèle de vision des réglages
(une vidéo ou un GIF par l'outil MCP ``media_video_tool``), et indexé dans la **mémoire** comme un
souvenir de type ``media`` : il garde ainsi la visibilité de la conversation (un média reçu dans
un groupe ne ressort que dans ce groupe). Avec ``tool``, rien n'est gardé d'office : l'agent
décide avec ``whoosh_media_keep``. Oublier le souvenir supprime aussi la copie.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
from pathlib import Path
from typing import Any, Optional

IMAGE_EXTENSIONS = (".jpg", ".jpeg", ".png", ".webp", ".bmp", ".heic")
VIDEO_EXTENSIONS = (".gif", ".mp4", ".webm", ".mov", ".mkv", ".m4v")
CACHE_DIRS = ("cache/images", "cache/videos", "cache/documents", "image_cache", "video_cache",
              "document_cache")
MAX_IMAGE_MB = 20

DEFAULT_SCHEMA = {
    "description": "what the image shows, in one or two sentences",
    "personnes": "people visible (count, who if obvious), or none",
    "lieu": "setting or place",
    "texte_visible": "text readable in the image, or empty",
    "mots_cles": ["keyword"],
}

_PATH_RE = re.compile(r"(/[^\s\"'<>()\[\]]+\.(?:" + "|".join(
    e.lstrip(".") for e in (*IMAGE_EXTENSIONS, *VIDEO_EXTENSIONS)) + r"))\b", re.IGNORECASE)


def kind_of(path: str) -> Optional[str]:
    ext = Path(path).suffix.lower()
    if ext in IMAGE_EXTENSIONS:
        return "image"
    if ext in VIDEO_EXTENSIONS:
        return "video"
    return None


def received(text: str, hermes_home: Path) -> list[Path]:
    """Médias du cache de Hermes cités dans un message (fichiers existants seulement)."""
    home = Path(hermes_home).expanduser().resolve(strict=False)
    roots = [home / d for d in CACHE_DIRS]
    out: list[Path] = []
    for match in _PATH_RE.finditer(text or ""):
        path = Path(match.group(1)).expanduser()
        try:
            real = path.resolve(strict=True)
        except OSError:
            continue
        if real.is_file() and any(real.is_relative_to(r) for r in roots) and real not in out:
            out.append(real)
    return out


def digest(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()[:16]


def media_id(sha: str) -> str:
    return f"media:{sha}"


def store_copy(src: Path, data_dir: Path, *, max_video_mb: float) -> Optional[dict[str, Any]]:
    """Copie durable ``media/<empreinte><ext>`` ; ``None`` si trop gros ou pas un média."""
    kind = kind_of(str(src))
    if kind is None:
        return None
    size_mb = src.stat().st_size / (1024 * 1024)
    if size_mb > (max_video_mb if kind == "video" else MAX_IMAGE_MB):
        return None
    sha = digest(src)
    dest_dir = Path(data_dir) / "media"
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / f"{sha}{src.suffix.lower()}"
    if not dest.exists():
        shutil.copy2(src, dest)
    return {"id": media_id(sha), "sha": sha, "kind": kind, "path": dest}


def remove_copy(doc_id: str, data_dir: Path) -> int:
    """Supprime la copie d'un souvenir ``media:<empreinte>`` ; nombre de fichiers supprimés."""
    if not str(doc_id).startswith("media:"):
        return 0
    sha = str(doc_id).split(":", 1)[1]
    if not re.fullmatch(r"[0-9a-f]{16}", sha):
        return 0
    removed = 0
    for path in (Path(data_dir) / "media").glob(f"{sha}.*"):
        path.unlink(missing_ok=True)
        removed += 1
    return removed


def document(item: dict[str, Any], values: dict[str, Any], *, who: str, where: str,
             note: str = "", model: str = "") -> dict[str, Any]:
    """Souvenir ``media`` : description, mots-clés, qui l'a envoyé, où, et le chemin de la copie."""
    label = "Vidéo" if item["kind"] == "video" else "Photo"
    parts = []
    for key, value in values.items():
        if value in ("", None, [], "indéterminé"):
            continue
        text = ", ".join(map(str, value)) if isinstance(value, list) else str(value)
        parts.append(f"{key} : {text}")
    if note:
        parts.append(f"note : {note}")
    sender = f" envoyée par {who}" if who else ""
    content = f"{label}{sender}{' dans ' + where if where else ''}. " + " ; ".join(parts)
    content += f"\nFichier : {item['path']}"
    if model:
        content += f"\nDécrit par : {model}"
    return {"id": item["id"], "path": item["id"], "title": f"{label} partagée" + sender,
            "content": content, "type": "media"}


def describe(describer: Any, item: dict[str, Any], fields: list[Any]) -> tuple[dict[str, Any], str]:
    """Description par le modèle de vision → ``(valeurs, modèle)`` ; vide si indisponible."""
    if describer is None:
        return {}, ""
    from .photo_schema import validate_values

    raw, model = describer(str(item["path"]), fields)
    if isinstance(raw, (dict, list)):
        raw = json.dumps(raw, ensure_ascii=False)
    values, _errors = validate_values(raw, fields)
    return values, model


__all__ = ["DEFAULT_SCHEMA", "IMAGE_EXTENSIONS", "VIDEO_EXTENSIONS", "describe", "document",
           "kind_of", "media_id", "received", "remove_copy", "store_copy"]
