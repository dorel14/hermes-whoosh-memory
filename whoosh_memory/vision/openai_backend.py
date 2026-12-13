"""Backend ``openai`` : toute API compatible OpenAI ``/chat/completions`` avec images
(Ollama, LM Studio, vLLM, llama.cpp server, fournisseurs cloud). Bibliothèque
standard uniquement (``urllib``), aucune dépendance.

Les redirections ne sont pas suivies (:mod:`whoosh_memory.http`) : l'en-tête d'authentification ne
peut pas partir vers un autre hôte.

Mode JSON : avec un schéma (collection de photos), ``response_format`` de type ``json_schema``
(sortie contrainte : Ollama, vLLM, LM Studio, OpenAI) ; si le serveur refuse (HTTP 400 ou 422),
repli sur ``json_object`` pour la suite."""

from __future__ import annotations

import json
import urllib.error
import urllib.request

from ..http import RedirectRefused, open_url
from .base import DESCRIBE_PROMPT, VisionError, VisionResult, data_url, result_from_payload


class OpenAIVisionBackend:
    name = "openai"

    def __init__(
        self,
        *,
        base_url: str,
        model: str,
        headers: dict[str, str] | None = None,
        timeout: float = 120.0,
        json_mode: bool = True,
    ) -> None:
        if not base_url:
            raise VisionError("backend 'openai' : vision_openai_base_url est vide")
        if not model:
            raise VisionError("backend 'openai' : vision_openai_model est vide")
        self._url = base_url.rstrip("/") + "/chat/completions"
        self._model = model
        self._headers = {"Content-Type": "application/json", **(headers or {})}
        self._timeout = timeout
        self._json_mode = json_mode
        self._schema_ok = True  # passe à False si le serveur refuse response_format json_schema

    def describe(self, image: bytes, mime_type: str) -> VisionResult:
        content, model = self._complete(image, mime_type, DESCRIBE_PROMPT)
        return result_from_payload(content, backend=self.name, model=model)

    def describe_raw(
        self, image: bytes, mime_type: str, *, prompt: str, json_schema: dict | None = None,
        path: str = "",
    ) -> tuple[str, str]:
        """Réponse brute (texte, modèle) à une consigne libre — pour les schémas de photos."""
        if self._json_mode and json_schema and self._schema_ok:
            try:
                return self._complete(image, mime_type, prompt, json_schema)
            except _FormatRefused:
                self._schema_ok = False
        return self._complete(image, mime_type, prompt)

    def _complete(self, image: bytes, mime_type: str, prompt: str,
                  json_schema: dict | None = None) -> tuple[str, str]:
        body: dict = {
            "model": self._model,
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": prompt},
                        {"type": "image_url", "image_url": {"url": data_url(image, mime_type)}},
                    ],
                }
            ],
            "temperature": 0.2,
        }
        if self._json_mode and json_schema:
            body["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": "photo_fields", "schema": json_schema, "strict": False},
            }
        elif self._json_mode:
            body["response_format"] = {"type": "json_object"}
        request = urllib.request.Request(
            self._url, data=json.dumps(body).encode("utf-8"), headers=self._headers, method="POST"
        )
        try:
            with open_url(request, timeout=self._timeout) as response:
                data = json.loads(response.read().decode("utf-8"))
        except RedirectRefused as exc:
            raise VisionError(f"backend 'openai' : HTTP {exc.code}, {exc.reason}") from exc
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:300]
            if json_schema and exc.code in (400, 422):
                raise _FormatRefused(detail) from exc
            raise VisionError(f"backend 'openai' : HTTP {exc.code} {detail}") from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise VisionError(f"backend 'openai' : {exc}") from exc
        except ValueError as exc:
            raise VisionError("backend 'openai' : réponse non JSON") from exc
        try:
            content = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise VisionError(f"backend 'openai' : réponse inattendue {str(data)[:200]}") from exc
        if isinstance(content, list):  # certains serveurs renvoient des blocs
            content = "".join(str(b.get("text", "")) for b in content if isinstance(b, dict))
        return content, str(data.get("model") or "")


class _FormatRefused(Exception):
    """Le serveur refuse ``response_format: json_schema`` : repli sur ``json_object``."""
