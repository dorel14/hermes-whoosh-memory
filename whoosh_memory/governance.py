"""Gouvernance de la mémoire (étude « vision produit », étape 3).

- **Export / import** dans un format JSONL stable et versionné (``FORMAT`` / ``VERSION``) :
  une ligne d'en-tête, puis une ligne par souvenir (``"record": "doc"``), par fait
  (``"record": "fact"``, tous les états, historique compris) et par réglage de confiance ou
  d'épinglage (``"record": "feedback"``), plus entités et relations (``"entity"``,
  ``"relation"``). Les
  vecteurs ne sont pas exportés : le modèle de la machine d'arrivée les recalcule.
- **Explorateur** : liste filtrée et paginée des souvenirs, pour le tableau de bord.
- **Oubli complet** : un souvenir oublié emporte les faits qui n'avaient que lui pour source,
  et son réglage de confiance.
- **Durée de conservation** (``memory_retention_days``) : les tours de conversation plus anciens
  sont supprimés, sauf s'ils sont épinglés. Les faits, notes et entrées de MEMORY.md restent.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any, Iterable, Iterator, Optional

from .search import META_FIELDS, _Index

FORMAT = "whoosh-memory-export"
VERSION = 1
#: Champs d'un souvenir exportés tels quels.
DOC_FIELDS = ("doc_id", "path", "title", "content", "type")


def _index(data_dir: Path) -> _Index:
    return _Index(Path(data_dir) / "index")


def _all_docs(index: _Index) -> Iterator[dict[str, Any]]:
    if index._whoosh is None:
        for doc in (index._py.docs if index._py is not None else []):
            yield {"doc_id": doc.get("id"), "path": doc.get("path"), "title": doc.get("title"),
                   "content": doc.get("text"), "type": doc.get("type", ""),
                   "meta": dict(doc.get("meta") or {})}
        return
    with index._whoosh.searcher() as searcher:
        for stored in searcher.all_stored_fields():
            if not stored.get("doc_id"):
                continue
            yield {**{k: stored.get(k, "") for k in DOC_FIELDS},
                   "meta": {k: stored[k] for k in META_FIELDS
                            if stored.get(k) not in (None, "")}}


# -- export / import ---------------------------------------------------------------


def export_lines(data_dir: Path, *, plugin_version: str = "") -> Iterator[str]:
    """Lignes JSONL de l'export (en-tête, souvenirs, faits, confiance)."""
    data_dir = Path(data_dir)
    yield json.dumps({"format": FORMAT, "version": VERSION, "exported_at": int(time.time()),
                      "plugin_version": plugin_version}, ensure_ascii=False)
    index = _index(data_dir)
    try:
        for doc in _all_docs(index):
            yield json.dumps({"record": "doc", **doc}, ensure_ascii=False)
    finally:
        index.finish()
    facts_db = data_dir / "facts.db"
    if facts_db.exists():
        from .facts import FactStore

        store = FactStore(facts_db)
        import sqlite3

        db = sqlite3.connect(str(facts_db))
        db.row_factory = sqlite3.Row
        try:
            for row in db.execute("SELECT * FROM facts ORDER BY recorded_at"):
                yield json.dumps({"record": "fact", **store._row(row)}, ensure_ascii=False)
        finally:
            db.close()
        from .entities import EntityStore

        for kind, row in EntityStore(facts_db).export_rows():
            yield json.dumps({"record": kind, **row}, ensure_ascii=False)
    feedback = data_dir / "feedback.json"
    if feedback.exists():
        try:
            data = json.loads(feedback.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
        for doc_id, entry in (data or {}).items():
            yield json.dumps({"record": "feedback", "doc_id": doc_id, **entry}, ensure_ascii=False)


def import_lines(data_dir: Path, lines: Iterable[str]) -> dict[str, int]:
    """Importe un export. Un souvenir de même identifiant est remplacé ; un fait déjà connu est
    gardé tel quel ; les réglages de confiance sont fusionnés.

    Raises:
        ValueError: en-tête absent, autre format ou version plus récente.
    """
    data_dir = Path(data_dir)
    counts = {"docs": 0, "facts": 0, "entities": 0, "feedback": 0, "skipped": 0}
    it = iter(lines)
    try:
        header = json.loads(next(it))
    except (StopIteration, ValueError) as exc:
        raise ValueError("export vide ou illisible") from exc
    if not isinstance(header, dict) or header.get("format") != FORMAT:
        raise ValueError("ce n'est pas un export whoosh-memory")
    if int(header.get("version", 0)) > VERSION:
        raise ValueError(f"export en version {header.get('version')} : mettre à jour le plugin")
    docs: list[dict[str, Any]] = []
    facts: list[dict[str, Any]] = []
    graph: dict[str, list[dict[str, Any]]] = {"entity": [], "relation": []}
    feedback: dict[str, dict[str, Any]] = {}
    for line in it:
        line = line.strip()
        if not line:
            continue
        try:
            item = json.loads(line)
        except ValueError:
            counts["skipped"] += 1
            continue
        kind = item.pop("record", "") if isinstance(item, dict) else ""
        if kind == "doc" and item.get("doc_id") and item.get("content"):
            docs.append(item)
        elif kind == "fact" and str(item.get("id", "")).startswith("fact:"):
            facts.append(item)
        elif kind in graph:
            graph[kind].append(item)
        elif kind == "feedback" and item.get("doc_id"):
            feedback[str(item.pop("doc_id"))] = item
        else:
            counts["skipped"] += 1
    index = _index(data_dir)
    try:
        for doc in docs:
            index.add(doc_id=str(doc["doc_id"]), path=str(doc.get("path") or doc["doc_id"]),
                      title=str(doc.get("title") or ""), text=str(doc["content"]),
                      doc_type=str(doc.get("type") or ""), meta=doc.get("meta") or {})
            counts["docs"] += 1
    finally:
        index.finish()
    if facts:
        from .facts import FactStore

        store = FactStore(data_dir / "facts.db")
        counts["facts"] = store.import_rows(facts)
    if graph["entity"] or graph["relation"]:
        from .entities import EntityStore

        counts["entities"] = EntityStore(data_dir / "facts.db").import_rows(
            graph["entity"], graph["relation"])
    if feedback:
        path = data_dir / "feedback.json"
        try:
            current = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        except (OSError, ValueError):
            current = {}
        for doc_id, entry in feedback.items():
            current.setdefault(doc_id, entry)
            counts["feedback"] += 1
        path.write_text(json.dumps(current, ensure_ascii=False), encoding="utf-8")
    return counts


# -- explorateur ---------------------------------------------------------------------


def list_docs(data_dir: Path, *, query: str = "", doc_type: str = "", offset: int = 0,
              limit: int = 50, pinned: Optional[set[str]] = None) -> dict[str, Any]:
    """Souvenirs, du plus récent au plus ancien, filtrés par type et par mots."""
    words = [w for w in query.lower().split() if w]
    index = _index(data_dir)
    try:
        docs = [d for d in _all_docs(index)
                if (not doc_type or d.get("type") == doc_type)
                and all(w in f"{d.get('title', '')} {d.get('content', '')}".lower()
                        for w in words)]
    finally:
        index.finish()
    docs.sort(key=lambda d: -(int(d["meta"].get("created_at") or 0)))
    types: dict[str, int] = {}
    for d in docs:
        types[d.get("type") or ""] = types.get(d.get("type") or "", 0) + 1
    page = docs[offset: offset + limit]
    pins = pinned or set()
    return {
        "total": len(docs), "offset": offset, "types": types,
        "docs": [{
            "id": d["doc_id"], "type": d.get("type", ""), "title": d.get("title", ""),
            "text": (d.get("content") or "")[:600], "length": len(d.get("content") or ""),
            "created_at": d["meta"].get("created_at"), "platform": d["meta"].get("platform", ""),
            "chat": d["meta"].get("chat_name", ""),
            "author": d["meta"].get("author_name") or d["meta"].get("author_id", ""),
            "pinned": d["doc_id"] in pins,
        } for d in page],
    }


def purge_older_turns(data_dir: Path, days: int, *, keep: Iterable[str] = ()) -> int:
    """Supprime les tours de conversation de plus de ``days`` jours, sauf ``keep``."""
    if days <= 0:
        return 0
    cutoff = int(time.time()) - int(days) * 86400
    keep = set(keep)
    index = _index(data_dir)
    try:
        old = [d["doc_id"] for d in _all_docs(index) if d.get("type") == "session_turn"
               and int(d["meta"].get("created_at") or 0) < cutoff and d["doc_id"] not in keep]
        for doc_id in old:
            index.delete(doc_id=doc_id)
    finally:
        index.finish()
    return len(old)


__all__ = ["FORMAT", "VERSION", "export_lines", "import_lines", "list_docs",
           "purge_older_turns"]
