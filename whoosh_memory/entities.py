"""Entités et relations tirées des conversations (étape 5).

Extraites dans le même appel au modèle que les faits (réglage ``entities_extraction``) et rangées
dans ``facts.db`` : tables ``entities`` (nom, type, alias) et ``relations`` (source, relation,
cible). Chaque ligne garde ses tours sources (provenance) et la visibilité de la conversation ;
une entité appartient à un propriétaire (:func:`whoosh_memory.facts.owner_key`), jamais partagée
entre deux conversations de groupe. Oublier un tour retire les relations qui n'avaient que lui
pour source, puis les entités devenues orphelines. Chaque entité est aussi indexée comme souvenir
(``type = entity``) : la recherche ordinaire la trouve par son nom ou ses alias.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any, Iterable, Optional

from .facts import owner_key

TYPES = ("person", "project", "organization", "place", "tool", "topic", "other")
MAX_ENTITIES = 12
MAX_RELATIONS = 12
MAX_KNOWN = 60

INSTRUCTIONS = """

Also return the named things the durable facts are about, and how they relate:
- entities: {{name, type, aliases}}; name as written in the conversation (proper case), type one of
  person | project | organization | place | tool | topic | other; aliases: other names used for
  the same thing. Reuse a name from KNOWN ENTITIES for the same thing. Use "user" for the user.
- relations: {{source, relation, target}} between entity names, relation a short verb phrase in
  the conversation's language ("travaille sur", "utilise", "habite à").
At most {max_entities} entities and {max_relations} relations; none for small talk."""

SCHEMA_PROPERTIES = {
    "entities": {
        "type": "array",
        "items": {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "type": {"type": "string", "enum": list(TYPES)},
                "aliases": {"type": "array", "items": {"type": "string"}},
            },
            "required": ["name", "type"],
        },
    },
    "relations": {
        "type": "array",
        "items": {
            "type": "object",
            "properties": {
                "source": {"type": "string"},
                "relation": {"type": "string"},
                "target": {"type": "string"},
            },
            "required": ["source", "relation", "target"],
        },
    },
}

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS entities (
    id TEXT PRIMARY KEY,               -- entity:<empreinte propriétaire + nom>
    owner TEXT NOT NULL,
    name TEXT NOT NULL,
    norm TEXT NOT NULL,
    type TEXT NOT NULL,
    aliases TEXT NOT NULL,             -- JSON
    sources TEXT NOT NULL,             -- JSON : tours
    meta TEXT NOT NULL,
    recorded_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS entities_norm ON entities (owner, norm);
CREATE TABLE IF NOT EXISTS relations (
    id TEXT PRIMARY KEY,               -- rel:<empreinte source + relation + cible>
    owner TEXT NOT NULL,
    src TEXT NOT NULL,                 -- id d'entité
    relation TEXT NOT NULL,
    dst TEXT NOT NULL,
    sources TEXT NOT NULL,
    meta TEXT NOT NULL,
    recorded_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS relations_src ON relations (src);
CREATE INDEX IF NOT EXISTS relations_dst ON relations (dst);
"""


def _norm(name: Any) -> str:
    return " ".join(str(name or "").lower().split())


def _digest(*parts: str) -> str:
    return hashlib.sha1("|".join(parts).encode("utf-8")).hexdigest()[:16]


def entity_id(owner: str, name: str) -> str:
    return f"entity:{_digest(owner, _norm(name))}"


def _clean_name(value: Any) -> str:
    name = " ".join(str(value or "").split())
    return name if 1 <= len(name) <= 80 else ""


def valid_graph(payload: Any) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Entités et relations valides d'une réponse du modèle. Une relation dont une extrémité
    n'est pas listée crée l'entité (type ``other``)."""
    if not isinstance(payload, dict):
        return [], []
    entities: dict[str, dict[str, Any]] = {}
    for raw in (payload.get("entities") or [])[:MAX_ENTITIES]:
        if not isinstance(raw, dict):
            continue
        name = _clean_name(raw.get("name"))
        if not name:
            continue
        kind = str(raw.get("type") or "other")
        aliases = [a for a in (_clean_name(x) for x in (raw.get("aliases") or [])[:5])
                   if a and _norm(a) != _norm(name)]
        entities.setdefault(_norm(name), {"name": name, "type": kind if kind in TYPES
                                          else "other", "aliases": aliases})
    relations: list[dict[str, Any]] = []
    for raw in (payload.get("relations") or [])[:MAX_RELATIONS]:
        if not isinstance(raw, dict):
            continue
        src, dst = _clean_name(raw.get("source")), _clean_name(raw.get("target"))
        rel = " ".join(str(raw.get("relation") or "").split())
        if not (src and dst and rel and len(rel) <= 60 and _norm(src) != _norm(dst)):
            continue
        for name in (src, dst):
            entities.setdefault(_norm(name), {"name": name, "type": "other", "aliases": []})
        relations.append({"source": src, "relation": rel, "target": dst})
    return list(entities.values()), relations


class EntityStore:
    """Entités et relations, dans la même base SQLite que les faits."""

    def __init__(self, path: Path, *, readonly: bool = False) -> None:
        """``readonly`` : base d'un autre agent qui la partage, ouverte en lecture seule (aucune
        création de table, aucune écriture possible)."""
        self.path = Path(path)
        self.readonly = readonly
        self._lock = threading.RLock()
        if readonly:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as db:
            db.executescript(_SCHEMA_SQL)

    def _connect(self) -> sqlite3.Connection:
        if self.readonly:
            db = sqlite3.connect(f"{self.path.resolve().as_uri()}?mode=ro", uri=True, timeout=30)
        else:
            db = sqlite3.connect(str(self.path), timeout=30)
        db.row_factory = sqlite3.Row
        return db

    @staticmethod
    def _row(row: sqlite3.Row) -> dict[str, Any]:
        out = dict(row)
        for key in ("aliases", "sources", "meta"):
            if key in out:
                out[key] = json.loads(out[key] or ("{}" if key == "meta" else "[]"))
        return out

    # -- lecture -------------------------------------------------------------------

    def get(self, ent_id: str) -> Optional[dict[str, Any]]:
        with self._lock, self._connect() as db:
            row = db.execute("SELECT * FROM entities WHERE id = ?", (ent_id,)).fetchone()
        return self._row(row) if row else None

    def all(self, limit: int = 2000) -> list[dict[str, Any]]:
        with self._lock, self._connect() as db:
            rows = db.execute("SELECT * FROM entities ORDER BY updated_at DESC LIMIT ?",
                              (limit,)).fetchall()
        return [self._row(r) for r in rows]

    def find(self, name: str) -> list[dict[str, Any]]:
        """Entités (tous propriétaires) dont le nom ou un alias vaut ``name``."""
        wanted = _norm(name)
        return [e for e in self.all() if e["norm"] == wanted
                or wanted in (_norm(a) for a in e["aliases"])]

    def relations_of(self, ent_id: str) -> list[dict[str, Any]]:
        with self._lock, self._connect() as db:
            rows = db.execute("SELECT * FROM relations WHERE src = ? OR dst = ? ORDER BY "
                              "updated_at DESC", (ent_id, ent_id)).fetchall()
        return [self._row(r) for r in rows]

    def known_names(self, owner: str, limit: int = MAX_KNOWN) -> list[tuple[str, str]]:
        with self._lock, self._connect() as db:
            rows = db.execute("SELECT name, type FROM entities WHERE owner = ? ORDER BY "
                              "updated_at DESC LIMIT ?", (owner, limit)).fetchall()
        return [(r["name"], r["type"]) for r in rows]

    def stats(self) -> dict[str, int]:
        with self._lock, self._connect() as db:
            entities = db.execute("SELECT COUNT(*) FROM entities").fetchone()[0]
            relations = db.execute("SELECT COUNT(*) FROM relations").fetchone()[0]
        return {"entities": entities, "relations": relations}

    # -- écriture ------------------------------------------------------------------

    def _resolve(self, db: sqlite3.Connection, owner: str, name: str) -> Optional[str]:
        """Identifiant d'une entité existante du propriétaire, par nom ou alias."""
        wanted = _norm(name)
        row = db.execute("SELECT id FROM entities WHERE owner = ? AND norm = ?",
                         (owner, wanted)).fetchone()
        if row:
            return str(row["id"])
        for row in db.execute("SELECT id, aliases FROM entities WHERE owner = ?", (owner,)):
            if wanted in (_norm(a) for a in json.loads(row["aliases"] or "[]")):
                return str(row["id"])
        return None

    def record(self, entities: list[dict[str, Any]], relations: list[dict[str, Any]], *,
               sources: list[str], meta: dict[str, Any],
               now: Optional[int] = None) -> list[str]:
        """Range le graphe d'une conversation. Renvoie les entités créées ou modifiées."""
        now = int(now or time.time())
        owner = owner_key(meta)
        touched: list[str] = []
        ids: dict[str, str] = {}
        with self._lock, self._connect() as db:
            for ent in entities:
                ent_id = self._resolve(db, owner, ent["name"])
                for alias in ent.get("aliases", []):
                    ent_id = ent_id or self._resolve(db, owner, alias)
                if ent_id is None:
                    ent_id = entity_id(owner, ent["name"])
                    db.execute("INSERT OR IGNORE INTO entities VALUES (?,?,?,?,?,?,?,?,?,?)",
                               (ent_id, owner, ent["name"], _norm(ent["name"]), ent["type"],
                                json.dumps(ent.get("aliases", [])), json.dumps(sources),
                                json.dumps(meta), now, now))
                else:
                    row = db.execute("SELECT * FROM entities WHERE id = ?", (ent_id,)).fetchone()
                    current = self._row(row)
                    aliases = list(current["aliases"])
                    for alias in [ent["name"], *ent.get("aliases", [])]:
                        if _norm(alias) != current["norm"] and \
                                _norm(alias) not in (_norm(a) for a in aliases):
                            aliases.append(alias)
                    kind = current["type"] if ent["type"] == "other" else ent["type"]
                    merged = list(dict.fromkeys([*current["sources"], *sources]))
                    db.execute("UPDATE entities SET type = ?, aliases = ?, sources = ?, "
                               "updated_at = ? WHERE id = ?",
                               (kind, json.dumps(aliases[:10]), json.dumps(merged), now, ent_id))
                ids[_norm(ent["name"])] = ent_id
                touched.append(ent_id)
            for rel in relations:
                src = ids.get(_norm(rel["source"])) or self._resolve(db, owner, rel["source"])
                dst = ids.get(_norm(rel["target"])) or self._resolve(db, owner, rel["target"])
                if not src or not dst:
                    continue
                rel_id = f"rel:{_digest(src, _norm(rel['relation']), dst)}"
                row = db.execute("SELECT sources FROM relations WHERE id = ?",
                                 (rel_id,)).fetchone()
                if row:
                    merged = list(dict.fromkeys([*json.loads(row["sources"]), *sources]))
                    db.execute("UPDATE relations SET sources = ?, updated_at = ? WHERE id = ?",
                               (json.dumps(merged), now, rel_id))
                else:
                    db.execute("INSERT INTO relations VALUES (?,?,?,?,?,?,?,?,?)",
                               (rel_id, owner, src, rel["relation"], dst, json.dumps(sources),
                                json.dumps(meta), now, now))
                touched.extend([src, dst])
        return list(dict.fromkeys(touched))

    def drop_source(self, source_id: str) -> tuple[list[str], list[str]]:
        """Un tour oublié. Renvoie ``(entités supprimées, entités à réindexer)``."""
        touched: set[str] = set()
        with self._lock, self._connect() as db:
            pattern = f'%"{source_id}"%'
            for row in db.execute("SELECT id, src, dst, sources FROM relations WHERE sources "
                                  "LIKE ?", (pattern,)).fetchall():
                remaining = [s for s in json.loads(row["sources"]) if s != source_id]
                if remaining:
                    db.execute("UPDATE relations SET sources = ? WHERE id = ?",
                               (json.dumps(remaining), row["id"]))
                else:
                    db.execute("DELETE FROM relations WHERE id = ?", (row["id"],))
                touched.update((row["src"], row["dst"]))
            for row in db.execute("SELECT id, sources FROM entities WHERE sources LIKE ?",
                                  (pattern,)).fetchall():
                remaining = [s for s in json.loads(row["sources"]) if s != source_id]
                db.execute("UPDATE entities SET sources = ? WHERE id = ?",
                           (json.dumps(remaining), row["id"]))
                touched.add(row["id"])
            removed = []
            for ent_id in sorted(touched):
                row = db.execute("SELECT sources FROM entities WHERE id = ?",
                                 (ent_id,)).fetchone()
                linked = db.execute("SELECT 1 FROM relations WHERE src = ? OR dst = ? LIMIT 1",
                                    (ent_id, ent_id)).fetchone()
                if row and not json.loads(row["sources"]) and not linked:
                    db.execute("DELETE FROM entities WHERE id = ?", (ent_id,))
                    removed.append(ent_id)
        return removed, sorted(touched - set(removed))

    def delete(self, ent_id: str) -> bool:
        """Supprime une entité et ses relations (demande explicite)."""
        with self._lock, self._connect() as db:
            db.execute("DELETE FROM relations WHERE src = ? OR dst = ?", (ent_id, ent_id))
            return db.execute("DELETE FROM entities WHERE id = ?", (ent_id,)).rowcount > 0

    # -- export ----------------------------------------------------------------------

    def export_rows(self) -> Iterable[tuple[str, dict[str, Any]]]:
        with self._lock, self._connect() as db:
            for row in db.execute("SELECT * FROM entities ORDER BY recorded_at").fetchall():
                yield "entity", self._row(row)
            for row in db.execute("SELECT * FROM relations ORDER BY recorded_at").fetchall():
                yield "relation", self._row(row)

    def import_rows(self, entities: list[dict[str, Any]],
                    relations: list[dict[str, Any]]) -> int:
        added = 0
        with self._lock, self._connect() as db:
            for e in entities:
                if not str(e.get("id", "")).startswith("entity:") or not e.get("name"):
                    continue
                added += db.execute(
                    "INSERT OR IGNORE INTO entities VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (e["id"], e.get("owner") or "", e["name"], _norm(e["name"]),
                     e.get("type") or "other", json.dumps(e.get("aliases") or []),
                     json.dumps(e.get("sources") or []), json.dumps(e.get("meta") or {}),
                     int(e.get("recorded_at") or time.time()),
                     int(e.get("updated_at") or time.time()))).rowcount
            for r in relations:
                if not str(r.get("id", "")).startswith("rel:"):
                    continue
                added += db.execute(
                    "INSERT OR IGNORE INTO relations VALUES (?,?,?,?,?,?,?,?,?)",
                    (r["id"], r.get("owner") or "", r.get("src") or "", r.get("relation") or "",
                     r.get("dst") or "", json.dumps(r.get("sources") or []),
                     json.dumps(r.get("meta") or {}), int(r.get("recorded_at") or time.time()),
                     int(r.get("updated_at") or time.time()))).rowcount
        return added


def graph(store: EntityStore, visible: Any = None, *, limit: int = 200) -> dict[str, Any]:
    """Nœuds et arêtes visibles (``visible(meta)``), pour une vue du graphe."""
    nodes = [e for e in store.all(limit=limit) if visible is None or visible(e["meta"])]
    ids = {e["id"] for e in nodes}
    edges, seen = [], set()
    for ent in nodes:
        for rel in store.relations_of(ent["id"]):
            if rel["id"] in seen or rel["src"] not in ids or rel["dst"] not in ids:
                continue
            seen.add(rel["id"])
            edges.append({"id": rel["id"], "src": rel["src"], "dst": rel["dst"],
                          "relation": rel["relation"], "sources": len(rel["sources"])})
    return {"nodes": [{"id": e["id"], "name": e["name"], "type": e["type"],
                       "aliases": e["aliases"]} for e in nodes], "edges": edges}


def path_between(store: EntityStore, start: str, goal: str, visible: Any = None, *,
                 max_depth: int = 3) -> Optional[list[str]]:
    """Plus court chemin de relations entre deux entités (ids), en phrases « A relation B » ;
    ``None`` s'il n'y en a pas en ``max_depth`` relations au plus."""
    if start == goal:
        return []
    names: dict[str, str] = {}

    def name(ent_id: str) -> str:
        if ent_id not in names:
            ent = store.get(ent_id)
            names[ent_id] = ent["name"] if ent else ent_id
        return names[ent_id]

    frontier = [start]
    came: dict[str, tuple[str, dict[str, Any]]] = {start: ("", {})}
    for _depth in range(max_depth):
        nxt = []
        for node in frontier:
            for rel in store.relations_of(node):
                if visible is not None and not visible(rel["meta"]):
                    continue
                other = rel["dst"] if rel["src"] == node else rel["src"]
                if other in came:
                    continue
                came[other] = (node, rel)
                if other == goal:
                    steps, cur = [], goal
                    while cur != start:
                        prev, link = came[cur]
                        src, dst = name(link["src"]), name(link["dst"])
                        steps.append(f"{src} {link['relation']} {dst}")
                        cur = prev
                    return list(reversed(steps))
                nxt.append(other)
        frontier = nxt
    return None


def describe(store: EntityStore, ent: dict[str, Any], *, limit: int = 20) -> list[str]:
    """Phrases « A relation B » d'une entité, les plus récentes d'abord."""
    lines = []
    for rel in store.relations_of(ent["id"])[:limit]:
        src = ent if rel["src"] == ent["id"] else store.get(rel["src"])
        dst = ent if rel["dst"] == ent["id"] else store.get(rel["dst"])
        if src and dst:
            lines.append(f"{src['name']} {rel['relation']} {dst['name']}")
    return lines


def entity_document(store: EntityStore, ent: dict[str, Any]) -> dict[str, Any]:
    """Document de l'index mémoire pour une entité : nom, type, alias et relations."""
    aliases = f" — aussi : {', '.join(ent['aliases'])}" if ent["aliases"] else ""
    relations = describe(store, ent)
    body = f"{ent['name']} ({ent['type']}){aliases}."
    if relations:
        body += " " + " ; ".join(relations) + "."
    return {"id": ent["id"], "path": ent["id"], "title": f"Entité · {ent['name']}",
            "content": body, "type": "entity",
            "meta": {**ent.get("meta", {}), "created_at": ent.get("updated_at")}}


__all__ = ["EntityStore", "INSTRUCTIONS", "SCHEMA_PROPERTIES", "TYPES", "describe",
           "entity_document", "entity_id", "graph", "path_between", "valid_graph"]
