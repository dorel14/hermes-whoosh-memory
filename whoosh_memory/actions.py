"""Mémoire des actions de l'agent (façon Memori : ce que l'agent fait, pas seulement ce qu'il dit).

À chaque tour, ``sync_turn`` reçoit la liste des messages : les appels d'outils du tour (après le
dernier message de l'utilisateur) et leurs résultats sont résumés en un document court : nom de
l'outil, arguments principaux, réussite ou échec avec le message d'erreur. Les outils de mémoire
du plugin eux-mêmes sont ignorés. Un tour avec au moins un échec donne un document « Échec » que
le rappel automatique peut ressortir (« cette commande a déjà échoué ») ; les autres restent
cherchables à la demande.
"""

from __future__ import annotations

import json
import re
from typing import Any, Optional

MAX_ARG_CHARS = 160
MAX_ERROR_CHARS = 240
MAX_DOC_CHARS = 2000
MAX_CALLS = 12

_ERROR_RE = re.compile(
    r'(^\s*\{?\s*"?error"?\s*[:=])|(Traceback \(most recent call last\))|'
    r"(\b(?:exit code|returncode)\s*[:=]?\s*[1-9]\d*)|(^\s*(?:Error|Erreur|ERROR)\b)|"
    r"(\b(?:command not found|No such file or directory|Permission denied|timed out)\b)",
    re.IGNORECASE | re.MULTILINE,
)


def _args_text(raw: Any) -> str:
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            return " ".join(raw.split())[:MAX_ARG_CHARS]
    if isinstance(raw, dict):
        parts = []
        for key, value in raw.items():
            text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
            parts.append(f"{key}={' '.join(str(text).split())[:80]}")
        return ", ".join(parts)[:MAX_ARG_CHARS]
    return ""


def _content_text(content: Any) -> str:
    if isinstance(content, list):  # parties de contenu
        return " ".join(str(p.get("text") or "") for p in content if isinstance(p, dict))
    return str(content or "")


def error_of(content: Any) -> Optional[str]:
    """Message d'erreur d'un résultat d'outil, ou ``None`` s'il a réussi."""
    text = _content_text(content)
    try:
        data = json.loads(text)
    except ValueError:
        data = None
    if isinstance(data, dict):
        if data.get("error"):
            return " ".join(str(data["error"]).split())[:MAX_ERROR_CHARS]
        code = data.get("exit_code", data.get("returncode"))
        if isinstance(code, int) and code != 0:
            out = data.get("stderr") or data.get("output") or ""
            return f"code {code} {' '.join(str(out).split())}"[:MAX_ERROR_CHARS]
        return None
    match = _ERROR_RE.search(text)
    if not match:
        return None
    start = max(0, match.start() - 20)
    return " ".join(text[start:].split())[:MAX_ERROR_CHARS]


def turn_actions(messages: Optional[list[dict[str, Any]]], *,
                 ignore: frozenset[str] = frozenset()) -> list[dict[str, Any]]:
    """Appels d'outils du dernier tour : ``[{tool, args, error}]``."""
    if not messages:
        return []
    start = 0
    for i, msg in enumerate(messages):
        if isinstance(msg, dict) and msg.get("role") == "user":
            start = i + 1
    calls: dict[str, dict[str, Any]] = {}
    order: list[str] = []
    for msg in messages[start:]:
        if not isinstance(msg, dict):
            continue
        if msg.get("role") == "assistant":
            for call in msg.get("tool_calls") or []:
                fn = (call or {}).get("function") or {}
                name = str(fn.get("name") or "")
                if not name or name in ignore:
                    continue
                cid = str(call.get("id") or f"n{len(order)}")
                calls[cid] = {"tool": name, "args": _args_text(fn.get("arguments")),
                              "error": None, "done": False}
                order.append(cid)
        elif msg.get("role") == "tool":
            cid = str(msg.get("tool_call_id") or "")
            if cid in calls:
                calls[cid]["error"] = error_of(msg.get("content"))
                calls[cid]["done"] = True
    return [{k: calls[c][k] for k in ("tool", "args", "error")} for c in order[:MAX_CALLS]]


def summary(actions: list[dict[str, Any]], user_text: str = "") -> Optional[dict[str, str]]:
    """Document ``{title, content}`` d'un tour, ou ``None`` sans action."""
    if not actions:
        return None
    failed = [a for a in actions if a["error"]]
    lines = []
    # Les échecs d'abord : l'extrait montré au rappel est le début du document.
    for a in sorted(actions, key=lambda a: not a["error"]):
        state = f"échec : {a['error']}" if a["error"] else "ok"
        lines.append(f"- {a['tool']}({a['args']}) → {state}")
    if user_text:
        lines.append(f"Demande : {' '.join(user_text.split())[:200]}")
    tools = ", ".join(dict.fromkeys(a["tool"] for a in actions))
    title = (f"Échec d'outil — {', '.join(dict.fromkeys(a['tool'] for a in failed))}"
             if failed else f"Actions — {tools}")
    return {"title": title[:120], "content": "\n".join(lines)[:MAX_DOC_CHARS]}


__all__ = ["error_of", "summary", "turn_actions"]
