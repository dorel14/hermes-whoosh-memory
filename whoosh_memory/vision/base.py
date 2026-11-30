"""Interface commune des backends vision : décrire une image en texte indexable."""

from __future__ import annotations

import base64
import json
import re
from dataclasses import asdict, dataclass, field
from typing import Any, Optional, Protocol

__all__ = [
    "VisionResult",
    "VisionError",
    "VisionToolError",
    "VisionBackend",
    "DESCRIBE_PROMPT",
    "RESULT_SCHEMA",
    "result_from_payload",
    "data_url",
    "auth_headers",
]

DESCRIBE_PROMPT = (
    "Décris cette photo pour qu'on puisse la retrouver plus tard par une recherche. "
    "Réponds UNIQUEMENT en JSON, en français, avec les clés : "
    '"caption" (1 à 3 phrases : sujet, lieu, action, ambiance), '
    '"tags" (liste de 5 à 15 mots-clés : objets, lieux, personnes, couleurs, saison), '
    '"text_in_image" (texte lisible dans l\'image, sinon chaîne vide), '
    '"people_count" (nombre de personnes visibles, entier).'
)

RESULT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "caption": {"type": "string"},
        "tags": {"type": "array", "items": {"type": "string"}},
        "text_in_image": {"type": "string"},
        "people_count": {"type": "integer"},
    },
    "required": ["caption"],
    "additionalProperties": True,
}


class VisionError(RuntimeError):
    """Échec d'un backend vision (configuration, réseau, authentification, réponse)."""


class VisionToolError(VisionError):
    """Erreur côté outil ou configuration : ne vaut pas la peine de changer de transport."""


@dataclass
class VisionResult:
    caption: str
    tags: list[str] = field(default_factory=list)
    text_in_image: str = ""
    people_count: Optional[int] = None
    backend: str = ""
    model: str = ""
    raw: Any = None

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data.pop("raw", None)
        return data


class VisionBackend(Protocol):
    name: str

    def describe(self, image: bytes, mime_type: str) -> VisionResult: ...


_JSON_BLOCK_RE = re.compile(r"\{.*\}", re.S)


def _coerce_tags(value: Any) -> list[str]:
    if isinstance(value, str):
        value = re.split(r"[,;\n]", value)
    if not isinstance(value, (list, tuple)):
        return []
    tags: list[str] = []
    for item in value:
        tag = str(item).strip().strip("#").strip()
        if tag and tag.lower() not in {t.lower() for t in tags}:
            tags.append(tag)
    return tags[:30]


def result_from_payload(payload: Any, *, backend: str, model: str = "") -> VisionResult:
    """Construit un ``VisionResult`` depuis un dict, du JSON (éventuellement entouré de
    texte ou de balises de code) ou un simple texte (pris comme légende)."""
    data: Any = payload
    if isinstance(payload, (bytes, bytearray)):
        data = payload.decode("utf-8", errors="replace")
    if isinstance(data, str):
        text = data.strip()
        match = _JSON_BLOCK_RE.search(text)
        parsed = None
        if match:
            try:
                parsed = json.loads(match.group(0))
            except ValueError:
                parsed = None
        data = parsed if isinstance(parsed, dict) else {"caption": text}
    if not isinstance(data, dict):
        raise VisionError(f"réponse vision inattendue : {type(payload).__name__}")
    caption = str(
        data.get("caption") or data.get("description") or data.get("text") or ""
    ).strip()
    if not caption:
        raise VisionError("réponse vision sans légende")
    people = data.get("people_count")
    try:
        people = int(people) if people not in (None, "") else None
    except (TypeError, ValueError):
        people = None
    return VisionResult(
        caption=caption,
        tags=_coerce_tags(data.get("tags") or data.get("keywords")),
        text_in_image=str(data.get("text_in_image") or data.get("ocr") or "").strip(),
        people_count=people,
        backend=backend,
        model=model,
        raw=payload,
    )


def data_url(image: bytes, mime_type: str) -> str:
    return f"data:{mime_type};base64,{base64.b64encode(image).decode('ascii')}"


def auth_headers(mode: str, *, token: str = "", header: str = "", username: str = "") -> dict:
    """En-têtes HTTP pour ``none`` | ``bearer`` | ``header`` | ``basic``."""
    mode = (mode or "none").strip().lower()
    if mode == "none":
        return {}
    if not token:
        raise VisionError(f"authentification '{mode}' configurée mais aucun secret n'est défini")
    if mode == "bearer":
        return {"Authorization": f"Bearer {token}"}
    if mode == "header":
        if not header:
            raise VisionError("authentification 'header' : nom d'en-tête manquant")
        return {header: token}
    if mode == "basic":
        raw = f"{username}:{token}".encode("utf-8")
        return {"Authorization": "Basic " + base64.b64encode(raw).decode("ascii")}
    raise VisionError(f"mode d'authentification inconnu : {mode}")
