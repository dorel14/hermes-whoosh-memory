"""Avancement des indexations, lisible par l'onglet du dashboard.

Chaque tâche longue (index des skills, scan d'une collection, description de photos) écrit
``<données>/progress/<tâche>.json`` : état, ``done`` / ``total``, élément en cours, début,
dernière mise à jour, résultat. Les écritures sont limitées (au plus deux par seconde) et
atomiques ; le dashboard, qui peut tourner dans un autre processus, relit simplement ces fichiers.

Chaque écriture émet aussi l'évènement ``plugin.whoosh-memory.progress`` (API publique
``hermes_cli.plugin_events``) : la page du Webapp et de Hermes Desktop se met à jour tout de suite
au lieu d'attendre son prochain relevé. Hors du gateway (cron, CLI, tests), l'appel ne fait rien.
"""

from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Any, Optional

__all__ = ["Progress", "read_all", "STALE_AFTER"]

STALE_AFTER = 900.0  # s sans nouvelle d'une tâche « running » : affichée comme interrompue
_MIN_INTERVAL = 0.5
_SAFE = re.compile(r"[^a-z0-9_.-]+")


class Progress:
    """Rapport d'avancement ; ``Progress(None, ...)`` n'écrit rien (tests, pas de dossier)."""

    def __init__(self, base: Optional[Path], job: str, label: str) -> None:
        self.job = _SAFE.sub("-", job.lower()).strip("-") or "job"
        self.path = (Path(base) / "progress" / f"{self.job}.json") if base else None
        self.state: dict[str, Any] = {
            "job": self.job, "label": label, "state": "idle", "done": 0, "total": 0,
            "current": "", "started_at": None, "updated_at": None, "result": None,
        }
        self._last_write = 0.0

    def start(self, total: int, *, unit: str = "éléments") -> "Progress":
        now = time.time()
        self.state.update(state="running", done=0, total=int(total), unit=unit, current="",
                          started_at=now, updated_at=now, result=None, error=None)
        self._write(force=True)
        return self

    def step(self, n: int = 1, *, current: str = "") -> None:
        self.state["done"] = int(self.state["done"]) + n
        if current:
            self.state["current"] = current
        self._write()

    def finish(self, result: Optional[dict[str, Any]] = None) -> None:
        self.state.update(state="done", current="", result=result)
        self._write(force=True)

    def fail(self, error: str) -> None:
        self.state.update(state="error", current="", error=str(error)[:300])
        self._write(force=True)

    def _write(self, *, force: bool = False) -> None:
        if self.path is None:
            return
        now = time.time()
        if not force and now - self._last_write < _MIN_INTERVAL:
            return
        self.state["updated_at"] = now
        self._last_write = now
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.state, ensure_ascii=False), encoding="utf-8")
            tmp.replace(self.path)
        except OSError:
            pass  # l'avancement est un confort : jamais une cause d'échec
        _broadcast(self.state)


PLUGIN_ID = "whoosh-memory"


def _broadcast(state: dict[str, Any]) -> None:
    """Signale l'avancement aux clients connectés ; le détail se relit par ``GET /status``."""
    try:
        from hermes_cli.plugin_events import broadcast_plugin_event
    except Exception:
        return  # Hermes absent (tests) ou trop ancien : la page relit /status à intervalle
    try:
        broadcast_plugin_event(PLUGIN_ID, "progress", {
            "job": state.get("job"), "state": state.get("state"),
            "done": state.get("done"), "total": state.get("total"),
        })
    except Exception:
        pass


def read_all(base: Path, *, now: Optional[float] = None) -> list[dict[str, Any]]:
    """Toutes les tâches connues, les actives d'abord ; ``running`` sans nouvelle → ``stale``."""
    now = time.time() if now is None else now
    out: list[dict[str, Any]] = []
    folder = Path(base) / "progress"
    if not folder.is_dir():
        return out
    for file in folder.glob("*.json"):
        try:
            item = json.loads(file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(item, dict):
            continue
        silent = now - float(item.get("updated_at") or 0)
        if item.get("state") == "running" and silent > STALE_AFTER:
            item["state"] = "stale"
        out.append(item)
    order = {"running": 0, "error": 1, "stale": 1, "done": 2}
    out.sort(key=lambda i: (order.get(i.get("state"), 3), -float(i.get("updated_at") or 0)))
    return out
