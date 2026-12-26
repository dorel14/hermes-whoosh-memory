"""Journal des accès à la mémoire (étape 6).

Une ligne JSON par accès dans ``<données>/access.jsonl`` : date, agent, action (outil ou rappel
automatique), cible (mémoire, collection), requête tronquée, nombre de résultats, plateforme,
utilisateur et conversation. Les accès d'un autre agent à une collection partagée sont écrits
dans le journal du propriétaire (``direction: in``). Le fichier tourne à 2 Mo (un ancien gardé,
``access.1.jsonl``). Réglage ``access_log`` (actif par défaut).
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger(__name__)

FILENAME = "access.jsonl"
MAX_BYTES = 2 * 1024 * 1024
MAX_QUERY = 200
_lock = threading.Lock()


def write(data_dir: Path, entry: dict[str, Any], *, redact: Any = None) -> None:
    """Ajoute une ligne ; une erreur d'écriture n'interrompt jamais l'agent."""
    path = Path(data_dir) / FILENAME
    item = {"at": int(time.time()), **{k: v for k, v in entry.items()
                                       if v not in (None, "", [], {})}}
    if isinstance(item.get("query"), str):
        query = item["query"][:MAX_QUERY]
        item["query"] = redact(query) if redact else query
    line = json.dumps(item, ensure_ascii=False) + "\n"
    try:
        with _lock:
            path.parent.mkdir(parents=True, exist_ok=True)
            if path.exists() and path.stat().st_size > MAX_BYTES:
                os.replace(path, path.with_name("access.1.jsonl"))
            with path.open("a", encoding="utf-8") as fh:
                fh.write(line)
    except OSError as exc:
        logger.debug("whoosh-memory: journal des accès non écrit : %s", exc)


def read(data_dir: Path, *, limit: int = 100, offset: int = 0, agent: str = "",
         action: str = "", direction: str = "", query: str = "") -> dict[str, Any]:
    """Lignes du journal, les plus récentes d'abord, filtrées ; avec les valeurs présentes
    (agents, actions) pour les filtres du tableau de bord."""
    rows: list[dict[str, Any]] = []
    for name in ("access.1.jsonl", FILENAME):
        path = Path(data_dir) / name
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            continue
        for line in text.splitlines():
            try:
                item = json.loads(line)
            except ValueError:
                continue
            if isinstance(item, dict):
                rows.append(item)
    rows.reverse()
    agents = sorted({str(r.get("agent") or "") for r in rows} - {""})
    actions = sorted({str(r.get("action") or "") for r in rows} - {""})
    words = query.lower().split()

    def keep(r: dict[str, Any]) -> bool:
        if agent and r.get("agent") != agent:
            return False
        if action and r.get("action") != action:
            return False
        if direction and (r.get("direction") or "local") != direction:
            return False
        blob = json.dumps(r, ensure_ascii=False).lower()
        return all(w in blob for w in words)

    matched = [r for r in rows if keep(r)]
    return {"total": len(matched), "entries": matched[offset:offset + limit],
            "agents": agents, "actions": actions}


def summary_of(result: Any) -> Optional[int]:
    """Nombre de résultats d'une réponse d'outil, quand il se lit."""
    if isinstance(result, dict):
        for key in ("results", "facts", "entities", "collections", "lines"):
            if isinstance(result.get(key), list):
                return len(result[key])
        if "error" in result:
            return None
    return None


__all__ = ["FILENAME", "read", "summary_of", "write"]
