"""Détection des ordres donnés à l'agent, qui n'ont pas leur place dans une note ou un fait.

Une règle valable à chaque tour (« réponds toujours en russe ») se perd dans un rappel par
pertinence : elle n'arrive que si le message en partage les mots. Sa place est la mémoire
intégrée de Hermes (``MEMORY.md`` / ``USER.md``), dans le prompt à chaque tour. Le plugin refuse
donc d'enregistrer une note ou d'extraire un fait qui est un ordre, en le disant à l'agent.

Détection par motifs, au début de la phrase seulement, pour ne pas toucher un fait qui contient
« toujours » ou « jamais » (« L'utilisateur utilise toujours PostgreSQL »). Au mieux : un ordre
reformulé en fait passe, et c'est voulu.
"""

from __future__ import annotations

import re

__all__ = ["looks_like_order", "REFUSAL"]

#: Message renvoyé à l'agent quand une note est refusée.
REFUSAL = (
    "Cette note est un ordre ou une règle pour l'agent, pas un fait à retrouver. Une règle "
    "valable à chaque tour va dans la mémoire intégrée de Hermes (outil memory, MEMORY.md ou "
    "USER.md), qui est dans le prompt à chaque tour. Pour garder l'information, formule-la "
    "comme un fait (« L'utilisateur veut des réponses en russe »)."
)

_START = r"^\W*(?:(?:r[èe]gle|rule|consigne|instruction)\s*:\s*|(?:note|important)\s*:\s*)?"
_LABEL = re.compile(r"^\W*(?:r[èe]gle|rule|consigne|instruction)s?\s*:", re.IGNORECASE)
_ORDERS = (
    # Anglais
    r"(?:always|never|from now on|going forward|do not|don't|you (?:must|should|"
    r"will|need to|have to)|make sure|remember to|ensure|call me|address me|"
    r"(?:answer|reply|respond|write|speak)\s+(?:in|with|using|only|always|briefly|concisely))\b",
    # Français
    r"(?:toujours|jamais|ne (?:jamais|pas|plus)|[àa] partir de (?:maintenant|ce moment)|"
    r"dor[ée]navant|d[ée]sormais|tu (?:dois|devras|ne dois)|il faut que tu|assure-toi|"
    r"pense [àa]|n'oublie|r[ée]ponds?|[ée]cris|utilise|parle|appelle-moi|évite|[ée]vite)\b",
)
_ORDER_RE = re.compile(_START + "(?:" + "|".join(_ORDERS) + ")", re.IGNORECASE)
#: « Toujours » ou « always » en tête, mais sujet explicite juste après : c'est un fait.
_FACT_RE = re.compile(
    r"^\W*(?:always|toujours)\s+(?:the user|l'utilisateur|he|she|il|elle|we|nous|i|je|j')\b",
    re.IGNORECASE)


def looks_like_order(text: str) -> bool:
    """Vrai si ``text`` commence comme un ordre ou une règle adressée à l'agent."""
    head = " ".join(str(text or "").split())[:200]
    if not head or _FACT_RE.match(head):
        return False
    return bool(_LABEL.match(head) or _ORDER_RE.match(head))
