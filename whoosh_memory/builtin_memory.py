"""Mémoire intégrée de Hermes (MEMORY.md / USER.md) dans l'index ``memory`` de whoosh-memory.

Hermes reste maître de ces deux fichiers : son outil ``memory`` les écrit, et leur contenu entre
dans le prompt système (copie figée au début de la session). Le plugin en garde une copie
cherchable :

- ``on_memory_write`` (provider) reflète chaque ajout, remplacement ou suppression ;
- :func:`sync` relit les fichiers au démarrage (ou à la demande depuis la page du plugin) pour
  rattraper les entrées antérieures au plugin et les modifications faites à la main ;
- une entrée retirée de MEMORY.md / USER.md (condensation, remplacement, suppression) n'est pas
  effacée de l'index : elle y reste **archivée** (``memory_archive``), cherchable avec un poids
  plus faible au rappel. Seul un oubli explicite (``whoosh_forget``) l'efface.

Format des fichiers (Hermes, ``tools/memory_tool_store.py``) : entrées séparées par
``"\\n§\\n"``, lues en ``utf-8-sig``, entrées vides ignorées, doublons retirés (la première
occurrence gagne). Emplacement : ``<HERMES_HOME>/memories/`` (``tools.memory_tool.get_memory_dir``).
"""

from __future__ import annotations

import hashlib
import os
import time
from pathlib import Path
from typing import Any, Optional

from .search import _Index

__all__ = [
    "ENTRY_DELIMITER", "TARGETS", "ACTIVE_TYPE", "ARCHIVE_TYPE", "DEFAULT_LIMITS",
    "entry_id", "active_path", "archive_path", "memory_dir", "read_entries",
    "archive_entry", "sync", "file_usage", "index_breakdown",
]

#: Séparateur d'entrées de Hermes (``tools/memory_tool_store.py:ENTRY_DELIMITER``).
ENTRY_DELIMITER = "\n§\n"
#: Cible Hermes (``target`` de l'outil memory) -> nom du fichier.
TARGETS = {"memory": "MEMORY.md", "user": "USER.md"}
ACTIVE_TYPE = "memory"
ARCHIVE_TYPE = "memory_archive"
#: Plafonds par défaut de Hermes (``memory.memory_char_limit`` / ``memory.user_char_limit``).
DEFAULT_LIMITS = {"memory": 2200, "user": 1375}

_TITLES = {
    ("memory", ACTIVE_TYPE): "Mémoire",
    ("user", ACTIVE_TYPE): "Profil utilisateur",
    ("memory", ARCHIVE_TYPE): "Mémoire (archivée)",
    ("user", ARCHIVE_TYPE): "Profil utilisateur (archivé)",
}


def entry_id(target: str, content: str) -> str:
    """Identifiant stable d'une entrée, dérivé de son contenu (même formule qu'avant la v0.17,
    pour retrouver les entrées déjà indexées)."""
    digest = hashlib.sha256(content.strip().encode("utf-8")).hexdigest()[:20]
    return f"memory:{target}:{digest}"


def active_path(target: str) -> str:
    return f"memory:{target}"


def archive_path(target: str) -> str:
    return f"memory-archive:{target}"


def memory_dir(hermes_home: str | os.PathLike[str]) -> Path:
    return Path(hermes_home) / "memories"


def read_entries(path: Path) -> tuple[list[str], bool]:
    """Entrées d'un fichier mémoire et ``ok`` (False : fichier absent ou illisible)."""
    try:
        raw = path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError):
        return [], False
    entries = [e for e in (x.strip() for x in raw.split(ENTRY_DELIMITER)) if e]
    return list(dict.fromkeys(entries)), True


def _title(target: str, doc_type: str) -> str:
    return _TITLES.get((target, doc_type), "Mémoire")


def add_entry(
    index_dir: str | os.PathLike[str], target: str, content: str, meta: dict
) -> None:
    """Indexe (ou réactive) une entrée présente dans MEMORY.md / USER.md."""
    _Index(Path(index_dir)).add(
        doc_id=entry_id(target, content), path=active_path(target),
        title=_title(target, ACTIVE_TYPE), text=content, doc_type=ACTIVE_TYPE, meta=meta,
    )


def archive_entry(
    index_dir: str | os.PathLike[str], target: str, content: str, meta: Optional[dict] = None
) -> bool:
    """Passe une entrée en archive (même identifiant), en gardant ses métadonnées d'origine.

    Renvoie False si le contenu est vide. Une entrée jamais indexée est créée directement
    en archive.
    """
    if not content:
        return False
    index = _Index(Path(index_dir))
    doc_id = entry_id(target, content)
    existing = index.get(doc_id=doc_id)
    if existing and existing.get("type") == ARCHIVE_TYPE:
        return True
    kept = dict((existing or {}).get("meta") or meta or {})
    kept.setdefault("scope", "global")
    kept.setdefault("created_at", int(time.time()))
    index.add(
        doc_id=doc_id, path=archive_path(target), title=_title(target, ARCHIVE_TYPE),
        text=content, doc_type=ARCHIVE_TYPE, meta=kept,
    )
    index.finish()
    return True


def sync(
    hermes_home: str | os.PathLike[str],
    index_dir: str | os.PathLike[str],
    meta: dict,
    *,
    archive: bool = True,
) -> dict[str, Any]:
    """Aligne l'index sur MEMORY.md / USER.md.

    - entrée du fichier absente de l'index (ou archivée) : indexée comme active ;
    - entrée active de l'index absente du fichier : archivée (``archive=True``) ou effacée.

    Un fichier absent ou illisible est ignoré : rien n'est archivé sur la foi d'une lecture ratée.
    """
    result: dict[str, Any] = {"added": 0, "archived": 0, "removed": 0, "unchanged": 0, "files": {}}
    index = _Index(Path(index_dir))
    for target, filename in TARGETS.items():
        entries, ok = read_entries(memory_dir(hermes_home) / filename)
        result["files"][target] = {"ok": ok, "entries": len(entries)}
        if not ok:
            continue
        wanted = {entry_id(target, e): e for e in entries}
        indexed = index.list_docs([active_path(target), archive_path(target)])
        active = {d["id"]: d for d in indexed if d.get("type") == ACTIVE_TYPE}
        for doc_id, content in wanted.items():
            if doc_id in active:
                result["unchanged"] += 1
                continue
            add_entry(index_dir, target, content, meta)
            result["added"] += 1
        for doc_id, doc in active.items():
            if doc_id in wanted:
                continue
            if archive:
                archive_entry(index_dir, target, doc.get("text", ""), doc.get("meta"))
                result["archived"] += 1
            else:
                index.delete(doc_id=doc_id)
                result["removed"] += 1
    index.finish()
    return result


def _hermes_limits(hermes_home: Path) -> dict[str, int]:
    """Plafonds de ``memory`` dans le config.yaml du profil (défauts de Hermes sinon)."""
    limits = dict(DEFAULT_LIMITS)
    try:
        import yaml

        cfg = yaml.safe_load((hermes_home / "config.yaml").read_text(encoding="utf-8")) or {}
        section = cfg.get("memory") or {}
        limits["memory"] = int(section.get("memory_char_limit", limits["memory"]))
        limits["user"] = int(section.get("user_char_limit", limits["user"]))
    except Exception:
        pass
    return limits


def file_usage(hermes_home: str | os.PathLike[str]) -> dict[str, dict[str, Any]]:
    """Par fichier : présent, nombre d'entrées, caractères utilisés et plafond de Hermes."""
    home = Path(hermes_home)
    limits = _hermes_limits(home)
    usage: dict[str, dict[str, Any]] = {}
    for target, filename in TARGETS.items():
        entries, ok = read_entries(memory_dir(home) / filename)
        usage[target] = {
            "file": filename,
            "exists": ok,
            "entries": len(entries),
            "chars": len(ENTRY_DELIMITER.join(entries)),
            "limit": limits[target],
        }
    return usage


def _disk_bytes(index_dir: Path) -> int:
    total = 0
    try:
        for entry in os.scandir(index_dir):
            if entry.is_file(follow_symlinks=False):
                total += entry.stat(follow_symlinks=False).st_size
    except OSError:
        pass
    return total


_BREAKDOWN_CACHE: dict[str, tuple[tuple[int, int], dict[str, Any]]] = {}


def _signature(index_dir: Path) -> tuple[int, int]:
    """Change dès qu'un segment est écrit ou supprimé (mtime le plus récent, nombre de fichiers)."""
    latest, count = 0, 0
    try:
        for entry in os.scandir(index_dir):
            count += 1
            latest = max(latest, entry.stat(follow_symlinks=False).st_mtime_ns)
    except OSError:
        pass
    return latest, count


def index_breakdown(index_dir: str | os.PathLike[str]) -> dict[str, Any]:
    """Taille de l'index ``memory`` : documents par catégorie et place sur le disque.

    Mis en cache tant que les fichiers de l'index ne changent pas.
    """
    path = Path(index_dir)
    key, sig = str(path), _signature(path)
    cached = _BREAKDOWN_CACHE.get(key)
    if cached and cached[0] == sig:
        return cached[1]
    counts: dict[str, int] = {}
    memory_split = {"memory": 0, "user": 0}
    archive_split = {"memory": 0, "user": 0}
    try:
        index = _Index(path)
        counts = index.type_counts()
        paths = [active_path(t) for t in TARGETS] + [archive_path(t) for t in TARGETS]
        for d in index.list_docs(paths):
            target = (d.get("path") or "").split(":", 1)[-1]
            bucket = archive_split if d.get("type") == ARCHIVE_TYPE else memory_split
            if target in bucket:
                bucket[target] += 1
    except Exception:
        counts = {}
    result = {
        "documents": sum(counts.values()),
        "conversations": counts.get("session_turn", 0),
        "memory": memory_split,
        "archives": archive_split,
        "notes": counts.get("explicit", 0),
        "other": sum(v for k, v in counts.items()
                     if k not in ("session_turn", ACTIVE_TYPE, ARCHIVE_TYPE, "explicit")),
        "disk_bytes": _disk_bytes(path),
    }
    _BREAKDOWN_CACHE[key] = (sig, result)
    return result
