"""Backend ``hermes`` : le modèle vision configuré dans Hermes.

Le plugin enregistre une tâche auxiliaire (``AUX_TASK_KEY``) qui hérite du
réglage ``auxiliary.vision`` ; l'utilisateur peut la rediriger vers un autre
modèle dans l'écran des modèles auxiliaires. L'appel passe par
``agent.plugin_llm.PluginLlm.complete_structured`` : fournisseur, modèle et
authentification restent gérés par Hermes.

Contrat (hermes-agent 374a44e1) :
- ``hermes_cli/plugins_context.py`` : ``register_auxiliary_task(key, *, display_name,
  description, defaults=None, inherit_from=None)`` ;
- ``agent/plugin_llm.py`` : ``PluginLlm(plugin_id=...)``,
  ``complete_structured(*, instructions, input, json_schema, task, timeout, ...)``,
  ``PluginLlmImageInput(data=bytes, mime_type=...)`` ; le résultat porte ``parsed``.
- L'héritage du *réglage* vision (et non d'une tâche du plugin) exige
  ``plugins.entries.whoosh-memory.llm.allow_task_override: true``.
"""

from __future__ import annotations

from typing import Any, Optional

from .base import DESCRIBE_PROMPT, RESULT_SCHEMA, VisionError, VisionResult, result_from_payload

AUX_TASK_KEY = "whoosh_memory_vision"
PLUGIN_ID = "whoosh-memory"


def register_aux_task(ctx: Any) -> bool:
    """Déclare la tâche auxiliaire (appelé depuis ``register(ctx)``). Sans effet si l'API manque."""
    try:
        register = ctx.register_auxiliary_task
    except AttributeError:
        return False
    register(
        AUX_TASK_KEY,
        display_name="whoosh-memory : description des photos",
        description="Modèle vision qui décrit les photos indexées par whoosh-memory.",
        inherit_from="vision",
    )
    return True


class HermesVisionBackend:
    name = "hermes"

    def __init__(self, *, timeout: float = 120.0, llm: Optional[Any] = None) -> None:
        self._timeout = timeout
        self._llm = llm

    def _client(self) -> Any:
        if self._llm is None:
            try:
                from agent.plugin_llm import PluginLlm
            except ImportError as exc:
                raise VisionError(
                    "backend 'hermes' : agent.plugin_llm introuvable (Hermes trop ancien ?)"
                ) from exc
            self._llm = PluginLlm(plugin_id=PLUGIN_ID)
        return self._llm

    def describe(self, image: bytes, mime_type: str) -> VisionResult:
        payload, model = self.describe_raw(
            image, mime_type, prompt=DESCRIBE_PROMPT, json_schema=RESULT_SCHEMA
        )
        return result_from_payload(payload, backend=self.name, model=model)

    def describe_raw(
        self, image: bytes, mime_type: str, *, prompt: str, json_schema: dict | None = None,
        path: str = "",
    ) -> tuple[Any, str]:
        """Réponse brute (dict validé ou texte, modèle) à une consigne et un schéma libres."""
        try:
            from agent.plugin_llm import PluginLlmImageInput

            image_block: Any = PluginLlmImageInput(data=image, mime_type=mime_type)
        except ImportError:
            image_block = {"type": "image", "data": image, "mime_type": mime_type}
        try:
            result = self._client().complete_structured(
                instructions=prompt,
                input=[image_block],
                json_schema=json_schema or RESULT_SCHEMA,
                schema_name="photo_description",
                task=AUX_TASK_KEY,
                timeout=self._timeout,
                purpose="whoosh-memory: description de photo",
            )
        except VisionError:
            raise
        except Exception as exc:  # erreurs de confiance, de fournisseur, de délai…
            raise VisionError(f"backend 'hermes' : {type(exc).__name__}: {exc}") from exc
        payload = getattr(result, "parsed", None)
        if payload is None:
            payload = getattr(result, "text", None) or getattr(result, "raw_text", None)
        return payload, str(getattr(result, "model", "") or "")
