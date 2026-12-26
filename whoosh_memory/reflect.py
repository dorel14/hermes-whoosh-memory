"""Synthèse sur plusieurs souvenirs (``whoosh_reflect``), façon « reflect » de Hindsight.

L'agent pose une question ; le plugin fait le rappel unifié habituel (visibilité, collections
privées, synonymes, sens) avec un budget plus large, puis demande au **modèle auxiliaire** de
Hermes (tâche ``whoosh_memory_reflect``) une réponse fondée uniquement sur ces souvenirs, avec
les identifiants utilisés, un niveau de confiance et ce qui manque. Un seul appel au modèle par
question ; rien n'est écrit en mémoire.
"""

from __future__ import annotations

import json
import re
from typing import Any, Callable, Optional

AUX_TASK_KEY = "whoosh_memory_reflect"
MAX_SOURCES = 12
MAX_LINE = 600

INSTRUCTIONS = """You answer a question using ONLY the memory excerpts given below. Each excerpt
starts with its id in brackets. Rules:
- Combine excerpts when needed (dates, people, decisions, how things changed over time). When two
  excerpts disagree, prefer the most recent one and say that it changed.
- Never invent anything that is not in the excerpts. If they do not answer the question, say so
  and set confidence to "none".
- Answer in the language of the question, in a few sentences.
- used: the ids of the excerpts the answer relies on.
- gaps: what is missing to answer fully (empty if nothing)."""

SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "answer": {"type": "string"},
        "used": {"type": "array", "items": {"type": "string"}},
        "confidence": {"type": "string", "enum": ["high", "medium", "low", "none"]},
        "gaps": {"type": "string"},
    },
    "required": ["answer", "used", "confidence"],
}

_TAG_RE = re.compile(r"<[^>]+>")


def register_aux_task(ctx: Any) -> bool:
    """Déclare la tâche auxiliaire (``auxiliary.whoosh_memory_reflect`` dans config.yaml)."""
    try:
        register = ctx.register_auxiliary_task
    except AttributeError:
        return False
    register(
        AUX_TASK_KEY,
        display_name="whoosh-memory : synthèse des souvenirs",
        description="Répond à une question de l'agent à partir de plusieurs souvenirs (outil "
        "whoosh_reflect).",
    )
    return True


def _default_llm(instructions: str, text: str) -> tuple[Any, str]:
    from agent.plugin_llm import PluginLlm, PluginLlmTextInput

    result = PluginLlm(plugin_id="whoosh-memory").complete_structured(
        instructions=instructions, input=[PluginLlmTextInput(text=text)], json_schema=SCHEMA,
        schema_name="memory_reflect", task=AUX_TASK_KEY, timeout=90,
        purpose="whoosh-memory: synthèse de souvenirs",
    )
    payload = getattr(result, "parsed", None)
    if payload is None:
        raw = getattr(result, "text", None) or ""
        try:
            payload = json.loads(raw)
        except (TypeError, ValueError):
            payload = {}
    return payload, str(getattr(result, "model", "") or "")


def excerpts(lines: list[dict[str, Any]]) -> list[dict[str, str]]:
    """Lignes du rappel unifié → extraits ``{id, text}`` (sans balises, tronqués)."""
    out = []
    for line in lines[:MAX_SOURCES]:
        text = " ".join(_TAG_RE.sub("", str(line.get("text") or "")).split())
        text = re.sub(r"^- (\[[^\]]+\]\s*)+", "", text)
        if text:
            out.append({"id": str(line.get("id") or ""), "text": text[:MAX_LINE]})
    return out


def reflect(question: str, lines: list[dict[str, Any]], *,
            llm: Optional[Callable[[str, str], tuple[Any, str]]] = None) -> dict[str, Any]:
    """Réponse fondée sur ``lines`` (rappel unifié). Renvoie ``{answer, confidence, sources:
    [{id, text}], gaps, model}`` ou ``{error}``."""
    found = excerpts(lines)
    if not found:
        return {"answer": "", "confidence": "none", "sources": [],
                "gaps": "aucun souvenir trouvé pour cette question"}
    text = f"QUESTION: {question}\n\nMEMORY EXCERPTS:\n" + "\n".join(
        f"[{e['id']}] {e['text']}" for e in found)
    try:
        payload, model = (llm or _default_llm)(INSTRUCTIONS, text)
    except Exception as exc:  # modèle auxiliaire absent, délai…
        return {"error": f"modèle auxiliaire indisponible : {type(exc).__name__}: {exc}",
                "sources": found}
    if not isinstance(payload, dict):
        payload = {}
    by_id = {e["id"]: e for e in found}
    used = [by_id[i] for i in payload.get("used") or [] if isinstance(i, str) and i in by_id]
    confidence = str(payload.get("confidence") or "low")
    if confidence not in ("high", "medium", "low", "none"):
        confidence = "low"
    return {"answer": str(payload.get("answer") or "").strip(), "confidence": confidence,
            "sources": used, "gaps": str(payload.get("gaps") or "").strip(), "model": model}


__all__ = ["AUX_TASK_KEY", "INSTRUCTIONS", "SCHEMA", "excerpts", "reflect", "register_aux_task"]
