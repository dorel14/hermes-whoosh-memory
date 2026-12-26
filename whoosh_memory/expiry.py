"""Date d'expiration des notes (``whoosh_add(expires=...)``), façon champs d'expiration de
Supermemory.

Un petit registre ``expiry.json`` (``{id: horodatage}``) : une note expirée n'est plus rappelée ni
trouvée, puis elle est supprimée de l'index au démarrage suivant (ou par :meth:`purge`). Le
registre est relu quand le fichier change (plusieurs processus).
"""

from __future__ import annotations

import json
import re
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional


def parse(value: Any, *, now: Optional[float] = None) -> Optional[int]:
    """``"2027-03-01"``, ``"30d"`` / ``"12h"`` / ``"2w"`` ou un nombre de jours → horodatage."""
    if value in (None, ""):
        return None
    now = time.time() if now is None else now
    text = str(value).strip().lower()
    match = re.fullmatch(r"(\d+)\s*([hdw]?)", text)
    if match:
        n, unit = int(match.group(1)), match.group(2) or "d"
        hours = {"h": 1, "d": 24, "w": 24 * 7}[unit] * n
        return int(now + hours * 3600) if n > 0 else None
    try:
        day = datetime.strptime(text[:10], "%Y-%m-%d").replace(tzinfo=timezone.utc)
    except ValueError:
        return None
    end = day + timedelta(days=1)  # valable toute la journée indiquée
    return int(end.timestamp()) if end.timestamp() > now else None


class ExpiryStore:
    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self._lock = threading.Lock()
        self._mtime = -1.0
        self._data: dict[str, int] = {}

    def _load(self) -> dict[str, int]:
        try:
            mtime = self.path.stat().st_mtime
        except OSError:
            self._data, self._mtime = {}, -1.0
            return self._data
        if mtime != self._mtime:
            try:
                raw = json.loads(self.path.read_text(encoding="utf-8"))
                self._data = {str(k): int(v) for k, v in raw.items()} \
                    if isinstance(raw, dict) else {}
            except (OSError, ValueError, TypeError):
                self._data = {}
            self._mtime = mtime
        return self._data

    def _save(self, data: dict[str, int]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
        tmp.replace(self.path)
        self._mtime = -1.0

    def set(self, doc_id: str, at: int) -> None:
        with self._lock:
            data = dict(self._load())
            data[str(doc_id)] = int(at)
            self._save(data)

    def get(self, doc_id: str) -> Optional[int]:
        with self._lock:
            return self._load().get(str(doc_id))

    def expired(self, now: Optional[float] = None) -> set[str]:
        now = time.time() if now is None else now
        with self._lock:
            return {k for k, v in self._load().items() if v <= now}

    def forget(self, ids: Any) -> None:
        with self._lock:
            data = dict(self._load())
            changed = False
            for doc_id in ids:
                changed |= data.pop(str(doc_id), None) is not None
            if changed:
                self._save(data)


__all__ = ["ExpiryStore", "parse"]
