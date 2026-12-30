"""Usage réel des souvenirs : base de l'oubli par non-usage (option ``usage_decay``).

Le plugin note, par souvenir, quand il a été rappelé ou ouvert pour la dernière fois, et combien
de fois l'agent l'a vraiment utilisé (ouverture explicite, verdict ``used`` ou ``helpful``).
Un souvenir sans usage depuis longtemps pèse moins dans le rappel, puis devient candidat à
l'archivage. Archiver ne supprime rien : le souvenir sort de la recherche et se restaure d'un clic.

Fichier ``usage.json`` à côté de ``feedback.json``, par profil. Aucun modèle de langage.
"""

from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path
from typing import Any, Iterable, Optional

__all__ = ["ELIGIBLE_PREFIXES", "FLOOR", "UsageStore", "decay_factor", "candidates", "overview"]

#: Seuls ces souvenirs peuvent être oubliés par non-usage : les tours de conversation et les
#: actions. Faits, profil, notes explicites, résumés, entités, médias et collections restent.
ELIGIBLE_PREFIXES = frozenset({"turn", "action"})
#: Plancher du facteur : même borne basse que le poids de confiance (feedback.py).
FLOOR = 0.3
_DAY = 86400


class UsageStore:
    """``{id: {"last": ts, "recalled": n, "used": n, "archived": ts}}``, enregistré au fil de l'eau."""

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

    def _save(self, data: dict[str, dict[str, Any]]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, self.path)
        self._data, self._mtime = data, self.path.stat().st_mtime

    def _touch(self, ids: Iterable[str], field: str, now: Optional[float]) -> None:
        stamp = int(now if now is not None else time.time())
        wanted = [str(i) for i in ids if i]
        if not wanted:
            return
        with self._lock:
            data = dict(self._load())
            for doc_id in wanted:
                entry = dict(data.get(doc_id) or {})
                entry["last"] = stamp
                entry[field] = int(entry.get(field, 0)) + 1
                data[doc_id] = entry
            self._save(data)

    def note_recalled(self, ids: Iterable[str], now: Optional[float] = None) -> None:
        """Souvenirs injectés avant un tour (usage faible : injecté ne veut pas dire utile)."""
        self._touch(ids, "recalled", now)

    def note_used(self, doc_id: str, now: Optional[float] = None) -> None:
        """Ouverture explicite ou verdict ``used`` / ``helpful`` (usage fort)."""
        self._touch([doc_id], "used", now)

    def last_use(self, doc_id: str) -> Optional[int]:
        with self._lock:
            entry = self._load().get(str(doc_id))
        return int(entry["last"]) if isinstance(entry, dict) and entry.get("last") else None

    def counts(self, doc_id: str) -> tuple[int, int]:
        """``(rappels, usages)`` d'un souvenir."""
        with self._lock:
            entry = self._load().get(str(doc_id))
        if not isinstance(entry, dict):
            return 0, 0
        return int(entry.get("recalled", 0)), int(entry.get("used", 0))

    def archived(self) -> set[str]:
        with self._lock:
            return {k for k, v in self._load().items() if isinstance(v, dict) and v.get("archived")}

    def archive(self, ids: Iterable[str], now: Optional[float] = None) -> int:
        stamp = int(now if now is not None else time.time())
        wanted = [str(i) for i in ids if i]
        with self._lock:
            data = dict(self._load())
            for doc_id in wanted:
                entry = dict(data.get(doc_id) or {})
                entry["archived"] = stamp
                data[doc_id] = entry
            if wanted:
                self._save(data)
        return len(wanted)

    def restore(self, ids: Iterable[str], now: Optional[float] = None) -> int:
        """Rend le souvenir à la recherche ; son délai d'inactivité repart de zéro."""
        stamp = int(now if now is not None else time.time())
        count = 0
        with self._lock:
            data = dict(self._load())
            for doc_id in [str(i) for i in ids if i]:
                entry = data.get(doc_id)
                if isinstance(entry, dict) and entry.get("archived"):
                    entry = dict(entry)
                    entry.pop("archived", None)
                    entry["last"] = stamp
                    data[doc_id] = entry
                    count += 1
            if count:
                self._save(data)
        return count

    def forget(self, doc_id: str) -> None:
        """Souvenir supprimé : son suivi part avec lui."""
        with self._lock:
            data = dict(self._load())
            if data.pop(str(doc_id), None) is not None:
                self._save(data)


def decay_factor(idle_days: float, decay_days: float, archive_days: float) -> float:
    """1 jusqu'à ``decay_days`` d'inactivité, puis descente linéaire jusqu'à ``FLOOR`` à
    ``archive_days`` (jamais plus bas)."""
    if idle_days <= decay_days:
        return 1.0
    span = max(1.0, archive_days - decay_days)
    return max(FLOOR, 1.0 - (1.0 - FLOOR) * (idle_days - decay_days) / span)


def idle_days(doc_id: str, created_at: Any, usage: UsageStore, now: float) -> Optional[float]:
    """Jours sans usage : depuis le dernier rappel ou la création ; ``None`` si on ne sait pas."""
    last = usage.last_use(doc_id)
    if last is None:
        try:
            last = int(float(created_at))
        except (TypeError, ValueError):
            return None
    return max(0.0, (now - last) / _DAY)


def candidates(docs: Iterable[dict[str, Any]], usage: UsageStore, *, archive_days: float,
               protected: Iterable[str] = (), now: Optional[float] = None) -> list[dict[str, Any]]:
    """Souvenirs à proposer à l'archivage : éligibles, non épinglés, non déjà archivés, sans
    usage depuis ``archive_days``. Du plus inactif au moins inactif."""
    stamp = now if now is not None else time.time()
    keep = set(protected)
    gone = usage.archived()
    out = []
    for doc in docs:
        doc_id = str(doc.get("doc_id") or doc.get("id") or "")
        if not doc_id or doc_id in keep or doc_id in gone:
            continue
        if doc_id.split(":", 1)[0] not in ELIGIBLE_PREFIXES:
            continue
        idle = idle_days(doc_id, (doc.get("meta") or {}).get("created_at"), usage, stamp)
        if idle is None or idle < archive_days:
            continue
        recalled, used = usage.counts(doc_id)
        out.append({"id": doc_id, "idle_days": round(idle), "recalled": recalled, "used": used,
                    "title": doc.get("title", ""), "text": (doc.get("content") or "")[:300],
                    "type": doc.get("type", "")})
    out.sort(key=lambda d: -d["idle_days"])
    return out


def overview(data_dir: Path, usage: UsageStore, *, archive_days: float, enabled: bool,
             protected: Iterable[str] = ()) -> dict[str, Any]:
    """Souvenirs proposés à l'archivage et souvenirs déjà archivés (page Mémoire)."""
    from .governance import _all_docs, _index

    index = _index(Path(data_dir))
    try:
        docs = list(_all_docs(index))
    finally:
        index.finish()
    archived = usage.archived()
    found = candidates(docs, usage, archive_days=archive_days, protected=protected)
    kept = [{"id": d["doc_id"], "title": d.get("title", ""),
             "text": (d.get("content") or "")[:300], "type": d.get("type", "")}
            for d in docs if d.get("doc_id") in archived]
    return {"enabled": bool(enabled), "days": int(archive_days), "candidates": found[:200],
            "total_candidates": len(found), "archived": kept}
