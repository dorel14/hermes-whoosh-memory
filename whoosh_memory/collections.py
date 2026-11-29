"""Collections : index nommés créés à la demande (par un admin, via l'agent).

Une collection = un index whoosh-ng dédié (``<home>/whoosh-memory/collections/<nom>/``) et
une entrée dans ``registry.json`` :

- ``description`` : à quoi elle sert (montrée à l'agent pour qu'il sache où chercher) ;
- ``sources`` : dossiers ou fichiers à indexer, **limités aux racines autorisées**
  (``allowed_roots`` : ``HERMES_HOME`` + celles configurées), symlinks résolus ;
- ``extensions`` / ``exclude`` : filtres ; les fichiers sensibles (``.env``, clés, ``auth.json``…)
  sont toujours exclus ;
- ``recall`` : rappel automatique avant chaque tour (bloc à part) ; ``private`` : recherche
  réservée aux admins.

L'indexation est incrémentale (``manifest.json`` : ``mtime_ns`` et taille par fichier) et
réutilise ``extractors.py`` (PDF, DOCX, Markdown, texte, code). L'agent peut aussi y déposer
du contenu qu'il a produit lui-même (``add``).
"""

from __future__ import annotations

import fnmatch
import hashlib
import json
import logging
import os
import re
import shutil
import time
from pathlib import Path
from typing import Any, Iterable, Optional

from .extractors import SUPPORTED_EXTENSIONS, chunk_text, compile_deny_patterns, extract_file

logger = logging.getLogger(__name__)

__all__ = ["Collections", "CollectionError", "RESERVED_NAMES"]

NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{1,39}$")
RESERVED_NAMES = {"memory", "index", "skills", "veille", "photos", "collections", "all"}

#: Toujours exclus, quelle que soit la configuration (motifs sur le nom de fichier).
SENSITIVE_PATTERNS = (
    ".env", ".env.*", "*.pem", "*.key", "*.p12", "*.pfx", "id_rsa*", "id_ed25519*",
    "auth.json", "credentials*", "*.kdbx", "*secret*", ".netrc", ".pgpass",
)
_LOCK_TIMEOUT = 10.0
_TAG_RE = re.compile(r"<[^>]+>")


class CollectionError(ValueError):
    """Erreur de configuration ou d'usage d'une collection (message destiné à l'agent)."""


def _schema():
    from whoosh.analysis import CharsetFilter, StandardAnalyzer
    from whoosh.fields import ID, KEYWORD, NUMERIC, STORED, TEXT, Schema
    from whoosh.support.charset import accent_map

    analyzer = StandardAnalyzer() | CharsetFilter(accent_map)
    return Schema(
        doc_id=ID(stored=True, unique=True),
        path=ID(stored=True),
        kind=ID(stored=True),  # file | note
        title=TEXT(stored=True, analyzer=analyzer, field_boost=3.0),
        content=TEXT(stored=True, analyzer=analyzer),
        tags=KEYWORD(stored=True, commas=True, lowercase=True, scorable=True, field_boost=2.5),
        mtime=NUMERIC(int, bits=64, stored=True, sortable=True),
        added_by=ID(stored=True),
        chunk=NUMERIC(int, stored=True),
        meta=STORED(),
    )


def _as_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        value = re.split(r"[,;\n]", value)
    return [str(v).strip() for v in value if str(v).strip()]


def _norm_ext(ext: str) -> str:
    ext = ext.strip().lower()
    return ext if ext.startswith(".") else "." + ext


class Collections:
    def __init__(
        self,
        base_dir: Path,
        *,
        allowed_roots: Iterable[Path],
        max_file_mb: float = 20.0,
        max_files: int = 20000,
        chunk_size: int = 1500,
    ) -> None:
        self.base_dir = Path(base_dir)
        self.base_dir.mkdir(parents=True, exist_ok=True)
        self.allowed_roots = [Path(os.path.realpath(r)) for r in allowed_roots if str(r).strip()]
        self.max_bytes = int(max(0.1, float(max_file_mb)) * 1024 * 1024)
        self.max_files = int(max_files)
        self.chunk_size = int(chunk_size)
        self._registry_path = self.base_dir / "registry.json"
        self._indexes: dict[str, Any] = {}
        self._deny = compile_deny_patterns()

    # -- registre --

    def _load(self) -> dict[str, dict[str, Any]]:
        try:
            data = json.loads(self._registry_path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def _save(self, registry: dict[str, dict[str, Any]]) -> None:
        tmp = self._registry_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(registry, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self._registry_path)

    def get(self, name: str) -> dict[str, Any]:
        entry = self._load().get(name)
        if entry is None:
            known = ", ".join(sorted(self._load())) or "aucune"
            raise CollectionError(f"collection '{name}' inconnue (existantes : {known})")
        return entry

    def names(self) -> list[str]:
        return sorted(self._load())

    # -- chemins --

    def _check_path(self, raw: str) -> str:
        path = Path(os.path.realpath(os.path.expanduser(str(raw).strip())))
        if not str(raw).strip():
            raise CollectionError("chemin vide")
        if not any(path == root or root in path.parents for root in self.allowed_roots):
            roots = ", ".join(str(r) for r in self.allowed_roots) or "aucune"
            raise CollectionError(
                f"chemin hors des racines autorisées : {path} (autorisées : {roots} ; "
                "réglage collections_allowed_roots)"
            )
        if not path.exists():
            raise CollectionError(f"chemin introuvable : {path}")
        return str(path)

    # -- cycle de vie --

    def create(
        self,
        name: str,
        *,
        description: str,
        paths: Iterable[str] = (),
        extensions: Iterable[str] | str | None = None,
        exclude: Iterable[str] | str | None = None,
        recall: bool = False,
        private: bool = False,
        created_by: str = "",
    ) -> dict[str, Any]:
        name = (name or "").strip().lower()
        if not NAME_RE.match(name):
            raise CollectionError(
                "nom invalide : 2 à 40 caractères, minuscules, chiffres, '-' ou '_'"
            )
        if name in RESERVED_NAMES:
            raise CollectionError(f"nom réservé : {name}")
        if not (description or "").strip():
            raise CollectionError("description obligatoire (elle dit à l'agent quand chercher ici)")
        registry = self._load()
        if name in registry:
            raise CollectionError(f"la collection '{name}' existe déjà (utiliser action=update)")
        entry = {
            "description": description.strip(),
            "sources": [self._check_path(p) for p in _as_list(paths)],
            "extensions": sorted({_norm_ext(e) for e in _as_list(extensions)}),
            "exclude": _as_list(exclude),
            "recall": bool(recall),
            "private": bool(private),
            "created_by": created_by,
            "created_at": int(time.time()),
            "last_scan": None,
        }
        registry[name] = entry
        self._save(registry)
        return {"name": name, **entry}

    def update(
        self,
        name: str,
        *,
        description: Optional[str] = None,
        add_paths: Iterable[str] = (),
        remove_paths: Iterable[str] = (),
        extensions: Iterable[str] | str | None = None,
        exclude: Iterable[str] | str | None = None,
        recall: Optional[bool] = None,
        private: Optional[bool] = None,
    ) -> dict[str, Any]:
        registry = self._load()
        entry = registry.get(name)
        if entry is None:
            self.get(name)  # message d'erreur standard
        assert entry is not None
        if description is not None and description.strip():
            entry["description"] = description.strip()
        sources = list(entry.get("sources") or [])
        for p in _as_list(add_paths):
            checked = self._check_path(p)
            if checked not in sources:
                sources.append(checked)
        removed = {os.path.realpath(os.path.expanduser(p)) for p in _as_list(remove_paths)}
        sources = [s for s in sources if s not in removed]
        entry["sources"] = sources
        if extensions is not None:
            entry["extensions"] = sorted({_norm_ext(e) for e in _as_list(extensions)})
        if exclude is not None:
            entry["exclude"] = _as_list(exclude)
        if recall is not None:
            entry["recall"] = bool(recall)
        if private is not None:
            entry["private"] = bool(private)
        registry[name] = entry
        self._save(registry)
        return {"name": name, **entry}

    def drop(self, name: str) -> dict[str, Any]:
        registry = self._load()
        if name not in registry:
            self.get(name)
        registry.pop(name)
        self._save(registry)
        self._indexes.pop(name, None)
        shutil.rmtree(self.base_dir / name, ignore_errors=True)
        return {"dropped": name}

    # -- index --

    def _index(self, name: str):
        from whoosh.index import create_in, exists_in, open_dir

        ix = self._indexes.get(name)
        if ix is None:
            d = self.base_dir / name
            d.mkdir(parents=True, exist_ok=True)
            ix = open_dir(str(d)) if exists_in(str(d)) else create_in(str(d), _schema())
            self._indexes[name] = ix
        return ix

    def _manifest_path(self, name: str) -> Path:
        return self.base_dir / name / "manifest.json"

    def _iter_files(self, entry: dict[str, Any]):
        allowed = set(entry.get("extensions") or []) or SUPPORTED_EXTENSIONS
        excludes = list(entry.get("exclude") or [])
        count = 0
        for source in entry.get("sources") or []:
            root = Path(source)
            candidates = [root] if root.is_file() else None
            if candidates is None:
                candidates = []
                for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
                    rel_dir = os.path.relpath(dirpath, root)
                    dirnames[:] = [
                        d for d in dirnames
                        if not self._denied(os.path.join(rel_dir, d) + "/", d, excludes)
                    ]
                    for fn in sorted(filenames):
                        candidates.append(Path(dirpath) / fn)
            for path in candidates:
                rel = os.path.relpath(path, root) if path != root else path.name
                if path.suffix.lower() not in allowed or self._denied(rel, path.name, excludes):
                    continue
                real = Path(os.path.realpath(path))
                if not any(real == r or r in real.parents for r in self.allowed_roots):
                    continue  # symlink qui sort des racines autorisées
                try:
                    st = real.stat()
                except OSError:
                    continue
                if st.st_size > self.max_bytes or not real.is_file():
                    continue
                count += 1
                if count > self.max_files:
                    logger.warning("whoosh-memory: scan tronqué à %d fichiers", self.max_files)
                    return
                yield str(real), [st.st_mtime_ns, st.st_size]

    def _denied(self, rel: str, filename: str, excludes: list[str]) -> bool:
        rel_posix = rel.replace(os.sep, "/").lstrip("./")
        if any(fnmatch.fnmatch(filename.lower(), p) for p in SENSITIVE_PATTERNS):
            return True
        if any(pat.search("/" + rel_posix) for pat in self._deny):
            return True
        return any(
            fnmatch.fnmatch(rel_posix, p) or fnmatch.fnmatch(filename, p)
            or fnmatch.fnmatch(rel_posix.rstrip("/"), p.rstrip("/"))
            for p in excludes
        )

    def scan(self, name: str, *, full: bool = False) -> dict[str, Any]:
        """Indexe les fichiers nouveaux ou modifiés des sources, retire les disparus."""
        entry = self.get(name)
        ix = self._index(name)
        manifest_path = self._manifest_path(name)
        try:
            manifest = {} if full else json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            manifest = {}
        current = dict(self._iter_files(entry))
        changed = [p for p, stamp in current.items() if manifest.get(p) != stamp]
        removed = [p for p in manifest if p not in current]
        stats = {"files": len(current), "indexed": 0, "removed": 0, "errors": 0, "empty": 0}
        start = time.time()
        if changed or removed or full:
            writer = ix.writer(timeout=_LOCK_TIMEOUT, delay=0.1)
            try:
                if full:
                    from whoosh.query import Term

                    writer.delete_by_query(Term("kind", "file"))
                for path in removed:
                    writer.delete_by_term("path", path)
                    manifest.pop(path, None)
                    stats["removed"] += 1
                for path in changed:
                    writer.delete_by_term("path", path)
                    doc = extract_file(path)
                    if doc.error:
                        stats["errors"] += 1
                        continue
                    chunks = chunk_text(doc.text, size=self.chunk_size)
                    if not chunks:
                        stats["empty"] += 1
                        manifest[path] = current[path]
                        continue
                    for n, chunk in enumerate(chunks):
                        writer.add_document(
                            doc_id=f"file:{hashlib.sha256(path.encode()).hexdigest()[:16]}#{n}",
                            path=path,
                            kind="file",
                            title=Path(path).name,
                            content=chunk,
                            mtime=int(current[path][0] // 1_000_000_000),
                            chunk=n,
                        )
                    manifest[path] = current[path]
                    stats["indexed"] += 1
                writer.commit()
            except Exception:
                writer.cancel()
                raise
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        stats["seconds"] = round(time.time() - start, 2)
        registry = self._load()
        if name in registry:
            registry[name]["last_scan"] = {**stats, "at": int(time.time())}
            self._save(registry)
        return stats

    def add(
        self,
        name: str,
        *,
        title: str,
        content: str,
        tags: Iterable[str] | str = (),
        path: str = "",
        added_by: str = "",
    ) -> dict[str, Any]:
        """Dépose un contenu produit par l'agent (note) ; même ``path`` = remplacement."""
        self.get(name)
        content = (content or "").strip()
        if not content:
            raise CollectionError("content est obligatoire")
        key = path.strip() or f"note:{hashlib.sha256(content.encode()).hexdigest()[:16]}"
        ix = self._index(name)
        writer = ix.writer(timeout=_LOCK_TIMEOUT, delay=0.1)
        try:
            writer.delete_by_term("path", key)
            chunks = chunk_text(content, size=self.chunk_size) or [content]
            for n, chunk in enumerate(chunks):
                writer.add_document(
                    doc_id=f"note:{hashlib.sha256(key.encode()).hexdigest()[:16]}#{n}",
                    path=key,
                    kind="note",
                    title=(title or "").strip() or "Note",
                    content=chunk,
                    tags=",".join(t.lower() for t in _as_list(tags)),
                    mtime=int(time.time()),
                    added_by=added_by,
                    chunk=n,
                )
            writer.commit()
        except Exception:
            writer.cancel()
            raise
        return {"collection": name, "path": key, "chunks": len(chunks)}

    # -- lecture --

    def search(
        self,
        query: str,
        *,
        names: Iterable[str],
        tags: Iterable[str] | str = (),
        limit: int = 5,
    ) -> list[dict[str, Any]]:
        from whoosh.qparser import MultifieldParser, OrGroup
        from whoosh.query import And, Or, Term

        query = (query or "").strip()
        if not query:
            return []
        tag_list = [t.lower() for t in _as_list(tags)]
        scored: list[tuple[float, dict[str, Any]]] = []
        for name in names:
            ix = self._index(name)
            parser = MultifieldParser(["title", "content", "tags"], ix.schema,
                                      group=OrGroup.factory(0.9))
            q = parser.parse(query)
            if tag_list:
                q = And([q, Or([Term("tags", t) for t in tag_list])])
            seen: set[str] = set()
            with ix.searcher() as searcher:
                for hit in searcher.search(q, limit=max(limit * 6, 30)):
                    stored = hit.fields()
                    if stored["path"] in seen:
                        continue  # meilleur extrait seulement, une entrée par fichier / note
                    seen.add(stored["path"])
                    snippet = _TAG_RE.sub("", hit.highlights("content", top=2) or "").strip()
                    scored.append((float(hit.score), {
                        "collection": name,
                        "kind": stored.get("kind"),
                        "path": stored.get("path"),
                        "title": stored.get("title"),
                        "snippet": snippet or stored.get("content", "")[:300],
                        "tags": [t for t in (stored.get("tags") or "").split(",") if t],
                        "score": round(float(hit.score), 3),
                    }))
        scored.sort(key=lambda s: s[0], reverse=True)
        return [item for _score, item in scored[:limit]]

    def summary(self, name: str) -> dict[str, Any]:
        entry = self.get(name)
        docs = 0
        try:
            with self._index(name).searcher() as searcher:
                docs = searcher.doc_count()
        except Exception:
            pass
        return {"name": name, **entry, "documents": docs}
