"""Vue par conversation pour le tableau de bord (façon « Sessions » de Hindsight).

Pour chaque session : ses échanges, ce que la mémoire a fait pendant ce temps (rappels et
outils du journal des accès), les notes envoyées en cours de travail avec leur verdict, les
actions de l'agent et ses échecs, les faits tirés de la conversation et les médias reçus.
Calculé à la demande, sans modèle ; le tableau de bord est réservé à l'admin.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def _docs(data_dir: Path) -> list[dict[str, Any]]:
    from .governance import _all_docs, _index

    index = _index(data_dir)
    try:
        return list(_all_docs(index))
    finally:
        index.finish()


def _sid(doc: dict[str, Any]) -> str:
    path = str(doc.get("path") or "")
    return path.split(":", 1)[1] if path.startswith("session:") else ""


def list_sessions(data_dir: Path, *, limit: int = 50, query: str = "") -> list[dict[str, Any]]:
    """Conversations, de la plus récente à la plus ancienne."""
    words = [w for w in query.lower().split() if w]
    out: dict[str, dict[str, Any]] = {}
    for doc in _docs(data_dir):
        sid = _sid(doc)
        if not sid:
            continue
        meta = doc.get("meta") or {}
        s = out.setdefault(sid, {"session_id": sid, "turns": 0, "actions": 0, "failures": 0,
                                 "media": 0, "first": 0, "last": 0, "chat": "", "platform": "",
                                 "authors": set(), "text": ""})
        kind = doc.get("type") or ""
        created = int(meta.get("created_at") or 0)
        if kind == "session_turn":
            s["turns"] += 1
            s["text"] += " " + str(doc.get("content") or "")[:400].lower()
        elif kind == "action":
            s["actions"] += 1
            s["failures"] += str(doc.get("title") or "").startswith("Échec")
        elif kind == "media":
            s["media"] += 1
        s["first"] = min(s["first"] or created, created) if created else s["first"]
        s["last"] = max(s["last"], created)
        s["chat"] = s["chat"] or meta.get("chat_name") or ""
        s["platform"] = s["platform"] or meta.get("platform") or ""
        if meta.get("author_name"):
            s["authors"].add(meta["author_name"])
    rows = [s for s in out.values() if all(w in s["text"] or w in s["session_id"].lower()
                                           for w in words)]
    rows.sort(key=lambda s: -s["last"])
    for s in rows:
        s["authors"] = sorted(s["authors"])
        s.pop("text")
    return rows[:limit]


def _jsonl(path: Path, session_id: str, key: str = "session") -> list[dict[str, Any]]:
    out = []
    for name in (path.with_name(path.stem + ".1" + path.suffix), path):
        try:
            lines = name.read_text(encoding="utf-8").splitlines()
        except OSError:
            continue
        for line in lines:
            try:
                item = json.loads(line)
            except ValueError:
                continue
            if isinstance(item, dict) and str(item.get(key) or "") == session_id:
                out.append(item)
    return out


def session_detail(data_dir: Path, session_id: str) -> dict[str, Any]:
    """Tout ce que la mémoire sait et a fait pour une conversation."""
    data_dir = Path(data_dir)
    turns, actions, media, others = [], [], [], []
    for doc in _docs(data_dir):
        if _sid(doc) != session_id:
            continue
        item = {"id": doc["doc_id"], "type": doc.get("type") or "", "title": doc.get("title"),
                "text": str(doc.get("content") or "")[:1500],
                "created_at": (doc.get("meta") or {}).get("created_at"),
                "author": (doc.get("meta") or {}).get("author_name") or ""}
        {"session_turn": turns, "action": actions, "media": media}.get(item["type"],
                                                                         others).append(item)
    for group in (turns, actions, media, others):
        group.sort(key=lambda d: int(d.get("created_at") or 0))
    facts: list[dict[str, Any]] = []
    db = data_dir / "facts.db"
    if db.exists():
        from .facts import FactStore

        store = FactStore(db)
        turn_ids = {t["id"] for t in turns} | {a["id"] for a in actions}
        facts = [{"id": f["id"], "text": f["text"], "status": f["status"], "kind": f["kind"]}
                 for f in store.active(limit=5000)
                 if turn_ids & set(f.get("sources") or [])]
        done = store.processed(session_id)
        extraction = dict(done) if done else None
    else:
        extraction = None
    accesses = _jsonl(data_dir / "access.jsonl", session_id)
    notes = _jsonl(data_dir / "notes.jsonl", session_id)
    return {"session_id": session_id, "turns": turns, "actions": actions, "media": media,
            "others": others, "facts": facts, "extraction": extraction,
            "accesses": accesses[-200:], "notes": notes[-100:]}


__all__ = ["list_sessions", "session_detail"]
