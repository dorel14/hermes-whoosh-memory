"""Score de confiance des souvenirs, appris des retours de l'agent.

Inspiré de ``fact_feedback`` (Holographic) et des verdicts de Hindsight : un souvenir jugé utile
gagne un peu de poids dans le rappel, un souvenir jugé inutile ou périmé en perd davantage
(asymétrie : une erreur coûte plus qu'un succès ne rapporte). Le score multiplie le score de
recherche, borné à ``[0.3, 1.5]``. Fichier ``feedback.json`` à côté de l'index, par profil.
"""

from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path
from typing import Any

__all__ = ["DELTAS", "PIN_BOOST", "FeedbackStore"]

#: Effet de chaque verdict sur le multiplicateur.
DELTAS = {"helpful": 0.05, "used": 0.05, "unhelpful": -0.10, "outdated": -0.25}
_MIN, _MAX = 0.3, 1.5
#: Souvenir épinglé : son score est multiplié d'autant, et la durée de conservation l'épargne.
PIN_BOOST = 1.5


class FeedbackStore:
    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self._lock = threading.Lock()
        self._data: dict[str, dict[str, Any]] | None = None
        self._mtime = 0.0

    def _load(self) -> dict[str, dict[str, Any]]:
        try:
            mtime = self.path.stat().st_mtime
        except OSError:
            self._data, self._mtime = {}, 0.0
            return self._data
        if self._data is None or mtime != self._mtime:
            try:
                data = json.loads(self.path.read_text(encoding="utf-8"))
                self._data = data if isinstance(data, dict) else {}
            except (OSError, ValueError):
                self._data = {}
            self._mtime = mtime
        return self._data

    def weight(self, doc_id: str) -> float:
        with self._lock:
            entry = self._load().get(doc_id)
        return float(entry.get("weight", 1.0)) if isinstance(entry, dict) else 1.0

    def _save(self, data: dict[str, dict[str, Any]]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, self.path)
        self._data, self._mtime = data, self.path.stat().st_mtime

    def pinned(self) -> set[str]:
        with self._lock:
            return {k for k, v in self._load().items() if isinstance(v, dict) and v.get("pinned")}

    def set_pinned(self, doc_id: str, pinned: bool) -> dict[str, Any]:
        with self._lock:
            data = dict(self._load())
            entry = dict(data.get(doc_id) or {"weight": 1.0, "votes": {}})
            if pinned:
                entry["pinned"] = True
            else:
                entry.pop("pinned", None)
            entry["at"] = int(time.time())
            data[doc_id] = entry
            self._save(data)
        return {"id": doc_id, **entry}

    def forget(self, doc_id: str) -> None:
        """Souvenir oublié : son réglage de confiance part avec lui."""
        with self._lock:
            data = dict(self._load())
            if data.pop(doc_id, None) is not None:
                self._save(data)

    def record(self, doc_id: str, verdict: str, note: str = "") -> dict[str, Any]:
        """Applique un verdict (``helpful`` | ``unhelpful`` | ``used`` | ``outdated``)."""
        if verdict not in DELTAS:
            raise ValueError(f"verdict inconnu : {verdict} ({', '.join(DELTAS)})")
        with self._lock:
            data = dict(self._load())
            entry = dict(data.get(doc_id) or {"weight": 1.0, "votes": {}})
            weight = float(entry["weight"]) + DELTAS[verdict]
            entry["weight"] = round(min(_MAX, max(_MIN, weight)), 3)
            votes = dict(entry.get("votes") or {})
            votes[verdict] = int(votes.get(verdict, 0)) + 1
            entry.update(votes=votes, at=int(time.time()))
            if note:
                entry["note"] = note[:200]
            data[doc_id] = entry
            self._save(data)
        return {"id": doc_id, **entry}

    def weight_of(self, doc_id: str) -> tuple[float, bool]:
        """``(poids de confiance, épinglé)`` d'un souvenir (1.0 et False s'il n'a aucun retour)."""
        with self._lock:
            entry = self._load().get(str(doc_id))
        if not isinstance(entry, dict):
            return 1.0, False
        return float(entry.get("weight", 1.0)), bool(entry.get("pinned"))

    def apply(self, hits: list[Any]) -> list[Any]:
        """Retrie des résultats (``doc_id``, ``score``) selon leur poids de confiance."""
        with self._lock:
            data = self._load()
        if not data:
            return list(hits)

        def score(hit: Any) -> float:
            entry = data.get(str(getattr(hit, "doc_id", "")))
            w = float(entry.get("weight", 1.0)) if isinstance(entry, dict) else 1.0
            if isinstance(entry, dict) and entry.get("pinned"):
                w *= PIN_BOOST
            return float(getattr(hit, "score", 0.0) or 0.0) * w

        return sorted(hits, key=score, reverse=True)
