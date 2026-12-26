"""Graphe de la mémoire, façon Obsidian : tous les souvenirs et leurs liens de provenance.

Nœuds : notes, faits, résumés, entités, médias reçus, délégations, échecs d'outils, entrées de
MEMORY.md / USER.md, et une **conversation** par session (ses tours regroupés). Liens :

- fait → conversations dont il vient (ses tours sources) ;
- résumé → faits qu'il résume ;
- entité ↔ entité (relations), entité → conversations sources, entité → faits de même sujet ;
- souvenir (note, entrée de mémoire, média, délégation, action) → conversation où il est né ;
- entité → souvenir dont le texte cite son nom (mot entier).

Calculé à la demande pour le tableau de bord (admin : tout est visible), sans modèle.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Optional

NODE_TYPES = ("session", "explicit", "fact", "summary", "entity", "media", "delegation",
              "action", "memory", "user", "memory_archive", "user_archive", "note")


def _session_of(doc_id: str, path: str = "") -> Optional[str]:
    if path.startswith("session:"):
        return path.split(":", 1)[1]
    parts = str(doc_id).split(":")
    if parts[0] in ("turn", "action", "delegation") and len(parts) >= 3:
        return ":".join(parts[1:-1])
    return None


def build(data_dir: Path, *, limit: int = 400, focus: str = "", depth: int = 1) -> dict[str, Any]:
    """``{nodes: [{id, type, label, size, created_at}], edges: [{source, target, kind}],
    total}``. ``focus`` : vue locale (un nœud et ses voisins à ``depth`` liens)."""
    from .governance import _all_docs, _index

    index = _index(data_dir)
    try:
        docs = list(_all_docs(index))
    finally:
        index.finish()
    nodes: dict[str, dict[str, Any]] = {}
    edges: dict[tuple[str, str], str] = {}
    sessions: dict[str, dict[str, Any]] = {}

    def link(a: str, b: str, kind: str) -> None:
        if a and b and a != b:
            edges.setdefault((a, b) if a < b else (b, a), kind)

    texts: dict[str, str] = {}
    for d in docs:
        doc_id, kind = str(d["doc_id"]), str(d.get("type") or "")
        meta = d.get("meta") or {}
        created = int(meta.get("created_at") or 0)
        sid = _session_of(doc_id, str(d.get("path") or ""))
        if kind == "session_turn":
            if sid:
                s = sessions.setdefault(sid, {"turns": 0, "created_at": created,
                                              "chat": meta.get("chat_name") or
                                              meta.get("platform") or ""})
                s["turns"] += 1
                s["created_at"] = max(s["created_at"], created)
            continue
        if kind == "action" and not str(d.get("title") or "").startswith("Échec"):
            continue  # actions réussies : trop nombreuses pour le graphe
        label = str(d.get("title") or doc_id)
        if kind == "fact":
            label = " ".join(str(d.get("content") or label).split())[:80]
        elif kind in ("entity", "summary") and " · " in label:
            label = label.split(" · ", 1)[1]  # « Entité · NAS » → « NAS »
        nodes[doc_id] = {"id": doc_id, "type": kind or "note", "label": label[:90],
                         "created_at": created}
        texts[doc_id] = f"{d.get('title') or ''} {d.get('content') or ''}".lower()
        if sid and kind in ("action", "delegation", "media", "explicit"):
            link(doc_id, f"session:{sid}", "née dans")
    for sid, s in sessions.items():
        nodes[f"session:{sid}"] = {"id": f"session:{sid}", "type": "session",
                                   "label": f"{s['chat'] or 'conversation'} · {s['turns']} tours",
                                   "created_at": s["created_at"]}
    _link_facts(data_dir, nodes, link)
    _link_entities(data_dir, nodes, texts, link)
    edge_list = [{"source": a, "target": b, "kind": k} for (a, b), k in edges.items()
                 if a in nodes and b in nodes]
    degree: dict[str, int] = {}
    for e in edge_list:
        degree[e["source"]] = degree.get(e["source"], 0) + 1
        degree[e["target"]] = degree.get(e["target"], 0) + 1
    keep = set(nodes)
    if focus and focus in nodes:
        keep, frontier = {focus}, {focus}
        for _ in range(max(1, min(depth, 3))):
            nxt = set()
            for e in edge_list:
                if e["source"] in frontier and e["target"] not in keep:
                    nxt.add(e["target"])
                if e["target"] in frontier and e["source"] not in keep:
                    nxt.add(e["source"])
            keep |= nxt
            frontier = nxt
    ranked = sorted(keep, key=lambda n: (-degree.get(n, 0), -nodes[n]["created_at"]))
    chosen = set(ranked[:limit])
    out_nodes = [{**nodes[n], "degree": degree.get(n, 0)} for n in ranked[:limit]]
    out_edges = [e for e in edge_list if e["source"] in chosen and e["target"] in chosen]
    types: dict[str, int] = {}
    for n in nodes.values():
        types[n["type"]] = types.get(n["type"], 0) + 1
    return {"nodes": out_nodes, "edges": out_edges, "total": len(nodes), "types": types}


def _link_facts(data_dir: Path, nodes: dict[str, Any], link: Any) -> None:
    path = Path(data_dir) / "facts.db"
    if not path.exists():
        return
    from .facts import FactStore

    store = FactStore(path)
    for fact in store.active(limit=5000):
        if fact["id"] not in nodes:
            continue
        for src in fact.get("sources") or []:
            sid = _session_of(src)
            if sid:
                link(fact["id"], f"session:{sid}", "tiré de")
    for summary in store.summaries():
        if summary["id"] not in nodes:
            continue
        for fid in summary.get("sources") or []:
            link(summary["id"], fid, "résume")


def _link_entities(data_dir: Path, nodes: dict[str, Any], texts: dict[str, str],
                   link: Any) -> None:
    path = Path(data_dir) / "facts.db"
    if not path.exists():
        return
    from .entities import EntityStore
    from .facts import FactStore

    store = EntityStore(path)
    facts = [f for f in FactStore(path).active(limit=5000) if f["id"] in nodes]
    for ent in store.all(limit=2000):
        if ent["id"] not in nodes:  # pas encore indexée : le graphe la montre quand même
            nodes[ent["id"]] = {"id": ent["id"], "type": "entity", "label": ent["name"],
                                "created_at": int(ent.get("updated_at") or 0)}
        for rel in store.relations_of(ent["id"]):
            link(rel["src"], rel["dst"], rel["relation"])
        for src in ent.get("sources") or []:
            sid = _session_of(src)
            if sid:
                link(ent["id"], f"session:{sid}", "citée dans")
        names = [n for n in {ent["norm"], *(a.lower() for a in ent["aliases"])} if len(n) >= 3]
        for fact in facts:
            if fact["subject"] in names:
                link(ent["id"], fact["id"], "sujet de")
        patterns = [re.compile(r"(?<![\w-])" + re.escape(n) + r"(?![\w-])") for n in names]
        for doc_id, text in texts.items():
            if doc_id != ent["id"] and not doc_id.startswith(("entity:", "fact:")) and \
                    any(p.search(text) for p in patterns):
                link(ent["id"], doc_id, "cité dans")


__all__ = ["NODE_TYPES", "build"]
