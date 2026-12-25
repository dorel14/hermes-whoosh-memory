"""Profil de l'utilisateur injecté en tête du rappel (façon « peer card » de Honcho).

Construit sans appel au modèle à partir des faits actifs dont le sujet est l'utilisateur
(``user``), pour la personne qui écrit, dans une conversation privée seulement : un profil n'est
jamais montré dans un groupe. Si la consolidation par le modèle a écrit un résumé du sujet
``user`` pour cette personne, c'est lui qui sert de profil. Budget en caractères
(``user_profile_max_chars``).
"""

from __future__ import annotations

from typing import Any, Optional

from .facts import FactStore, owner_key

USER_SUBJECTS = ("user", "utilisateur", "l'utilisateur", "the user")
KIND_ORDER = {"constraint": 0, "preference": 1, "goal": 2, "commitment": 3, "decision": 4,
              "fact": 5}
HEADER = "User profile (from earlier conversations; background, may be outdated):"


def build(store: FactStore, meta: dict[str, Any], *, max_chars: int = 500,
          summaries: Optional[list[dict[str, Any]]] = None) -> dict[str, Any]:
    """``{"text": bloc ou "", "ids": [faits utilisés]}`` pour la personne de ``meta``."""
    owner = owner_key(meta)
    if not owner.startswith("who:") or owner == "who:":
        return {"text": "", "ids": []}
    from .consolidation import summary_id

    for sid in (summary_id(owner, s) for s in USER_SUBJECTS):
        found = next((s for s in (summaries if summaries is not None else store.summaries())
                      if s["id"] == sid), None)
        if found and found.get("text"):
            text = " ".join(str(found["text"]).split())
            limit = max(80, max_chars - len(HEADER) - 3)
            return {"text": f"{HEADER}\n- {text[:limit]}", "ids": [found["id"]]}
    mine = [f for f in store.active(limit=2000)
            if f["subject"] in USER_SUBJECTS and owner_key(f.get("meta") or {}) == owner]
    mine.sort(key=lambda f: (f.get("certainty") != "stated", KIND_ORDER.get(f["kind"], 9),
                             -len(f.get("sources") or []), -int(f.get("confirmed_at") or 0)))
    lines, ids, used = [], [], len(HEADER)
    for fact in mine:
        line = "- " + " ".join(str(fact["text"]).split())
        if used + len(line) + 1 > max_chars:
            continue
        lines.append(line)
        ids.append(fact["id"])
        used += len(line) + 1
    return {"text": "\n".join([HEADER, *lines]) if lines else "", "ids": ids}


__all__ = ["HEADER", "USER_SUBJECTS", "build"]
