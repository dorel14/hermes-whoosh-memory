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

Collections de photos (``kind: photos``) : créées avec un ``photo_schema`` (champs choisis par
l'utilisateur, voir :mod:`photo_schema`) ; chaque image est décrite par le backend vision selon
ces champs puis indexée (voir :mod:`photo_index`). Elles ne participent jamais au rappel
automatique.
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

from . import photo_index
from .extractors import SUPPORTED_EXTENSIONS, chunk_text, compile_deny_patterns, extract_file
from .photo_schema import (
    PROMPT_MODES,
    PhotoField,
    SchemaError,
    fold,
    normalize_schema,
    schema_hash,
)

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


def _is_photos(entry: dict[str, Any]) -> bool:
    return entry.get("kind") == "photos"


def _prompt_mode(mode: Any) -> str:
    mode = str(mode or "complete").strip().lower()
    if mode not in PROMPT_MODES:
        raise CollectionError(f"prompt_mode inconnu : {mode!r} ({', '.join(PROMPT_MODES)})")
    return mode


def _photo_fields(spec: Any) -> list[PhotoField]:
    try:
        return normalize_schema(spec)
    except SchemaError as exc:
        raise CollectionError(f"photo_schema invalide : {exc}") from exc


def _photo_filter(schema: Any, f: PhotoField, value: Any) -> Any:
    """Filtre ``where`` d'un champ : choix exact, mots-clés tous présents, intervalle, texte."""
    from whoosh.qparser import QueryParser
    from whoosh.query import And, NullQuery, NumericRange, Or, Term

    key = photo_index.FIELD_PREFIX + f.name
    if key not in schema:
        return NullQuery
    items = value if isinstance(value, list) else [value]
    if f.type == "choice":
        lookup = {fold(v): v for v in f.values}
        chosen = [lookup.get(fold(str(v))) for v in items]
        bad = [str(v) for v, c in zip(items, chosen) if c is None]
        if bad:
            raise CollectionError(
                f"{f.name} : valeur(s) {', '.join(bad)} hors liste ({' | '.join(f.values)})"
            )
        return Or([Term(key, c) for c in chosen])
    if f.type == "keywords":
        return And([Term(key, fold(str(v)).strip()) for v in items if str(v).strip()])
    if f.type == "number":
        if isinstance(value, dict):
            low, high = value.get("min"), value.get("max")
            return NumericRange(key, None if low is None else float(low),
                                None if high is None else float(high))
        return Or([NumericRange(key, float(v), float(v)) for v in items])
    parser = QueryParser(key, schema)
    return parser.parse(" ".join(str(v) for v in items))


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
        photo_schema: Any = None,
        prompt: str = "",
        prompt_mode: str = "complete",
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
        entry: dict[str, Any] = {
            "kind": "files",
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
        if photo_schema is not None:
            fields = _photo_fields(photo_schema)
            entry.update(
                kind="photos",
                fields=[f.to_dict() for f in fields],
                schema_hash=schema_hash(fields),
                recall=False,  # descriptions d'images : jamais injectées avant les tours
                prompt=(prompt or "").strip(),
                prompt_mode=_prompt_mode(prompt_mode),
            )
            if not entry["extensions"]:
                entry["extensions"] = photo_index.default_extensions()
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
        photo_schema: Any = None,
        prompt: Optional[str] = None,
        prompt_mode: Optional[str] = None,
    ) -> dict[str, Any]:
        registry = self._load()
        entry = registry.get(name)
        if entry is None:
            self.get(name)  # message d'erreur standard
        assert entry is not None
        if photo_schema is not None:
            self._update_photo_schema(name, entry, photo_schema)
        if prompt is not None or prompt_mode is not None:
            if not _is_photos(entry):
                raise CollectionError("prompt ne s'applique qu'à une collection de photos")
            if prompt is not None:
                entry["prompt"] = prompt.strip()
            if prompt_mode is not None:
                entry["prompt_mode"] = _prompt_mode(prompt_mode)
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
            entry["recall"] = bool(recall) and not _is_photos(entry)
        if private is not None:
            entry["private"] = bool(private)
        registry[name] = entry
        self._save(registry)
        return {"name": name, **entry}

    def _update_photo_schema(self, name: str, entry: dict[str, Any], spec: Any) -> None:
        """Nouveau jeu de champs : ajout possible, changement de type refusé."""
        if not _is_photos(entry):
            raise CollectionError("photo_schema ne s'applique qu'à une collection de photos")
        old = {f.name: f for f in photo_index.fields_from_entry(entry)}
        new = _photo_fields(spec)
        changed = [f.name for f in new if f.name in old and old[f.name].type != f.type]
        if changed:
            raise CollectionError(
                "changement de type refusé pour : " + ", ".join(changed)
                + " (créer un nouveau champ, ou recréer la collection)"
            )
        added = [f for f in new if f.name not in old]
        if added:
            ix = self._index(name)
            writer = ix.writer(timeout=_LOCK_TIMEOUT, delay=0.1)
            try:
                for f in added:
                    key = photo_index.FIELD_PREFIX + f.name
                    if key not in ix.schema:
                        writer.add_field(key, photo_index.field_for(f))
                writer.commit()
            except Exception:
                writer.cancel()
                raise
            self._indexes.pop(name, None)
        entry["fields"] = [f.to_dict() for f in new]
        entry["schema_hash"] = schema_hash(new)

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
            if exists_in(str(d)):
                ix = open_dir(str(d))
            else:
                entry = self._load().get(name) or {}
                schema = (
                    photo_index.build_index_schema(photo_index.fields_from_entry(entry))
                    if _is_photos(entry) else _schema()
                )
                ix = create_in(str(d), schema)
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

    def scan(
        self,
        name: str,
        *,
        full: bool = False,
        describe: Optional[photo_index.Describer] = None,
        limit: int = 200,
        progress: Any = None,
    ) -> dict[str, Any]:
        """Indexe les fichiers nouveaux ou modifiés des sources, retire les disparus.

        Collection de photos : ``describe(path, fields)`` décrit une image (backend vision),
        ``limit`` borne le nombre d'appels au modèle pour ce passage.
        """
        entry = self.get(name)
        if _is_photos(entry):
            stats = photo_index.scan_photos(
                self._index(name),
                self.base_dir / name,
                self._iter_files(entry),
                photo_index.fields_from_entry(entry),
                describe,
                limit=max(0, int(limit)),
                full=full,
                variant=f"{entry.get('prompt_mode', '')}\n{entry.get('prompt', '')}",
                progress=progress,
            )
            self._record_scan(name, stats)
            return stats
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
        if (changed or removed or full) and progress is not None:
            progress.start(len(changed), unit="fichiers")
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
                    if progress is not None:
                        progress.step(current=Path(path).name)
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
            except Exception as exc:
                writer.cancel()
                if progress is not None:
                    progress.fail(str(exc))
                raise
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        stats["seconds"] = round(time.time() - start, 2)
        self._record_scan(name, stats)
        if progress is not None and progress.state.get("state") == "running":
            progress.finish(stats)
        return stats

    def _record_scan(self, name: str, stats: dict[str, Any]) -> None:
        registry = self._load()
        if name in registry:
            registry[name]["last_scan"] = {**stats, "at": int(time.time())}
            self._save(registry)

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
        if _is_photos(self.get(name)):
            raise CollectionError("collection de photos : le contenu vient du scan (action=index)")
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
        where: Optional[dict[str, Any]] = None,
        explicit: bool = False,
        return_fields: Optional[Iterable[str]] = None,
    ) -> list[dict[str, Any]]:
        """Recherche plein texte ; ``where`` filtre les champs d'une collection de photos.

        Sans ``query``, ``where`` seul suffit (résultats par date décroissante). Les collections
        sans les champs demandés sont ignorées, sauf si elles sont nommées explicitement
        (``explicit``) : erreur.
        """
        query = (query or "").strip()
        where = dict(where or {})
        if not query and not where:
            return []
        tag_list = [t.lower() for t in _as_list(tags)]
        scored: list[tuple[float, dict[str, Any]]] = []
        for name in names:
            entry = self.get(name)
            if _is_photos(entry):
                fields = photo_index.fields_from_entry(entry)
                missing = sorted(set(where) - {f.name for f in fields})
                if missing:
                    if explicit:
                        known = ", ".join(f.name for f in fields)
                        raise CollectionError(
                            f"{name} : champ(s) inconnu(s) {', '.join(missing)} (champs : {known})"
                        )
                    continue
                scored.extend(self._search_photos(name, fields, query, where, tag_list, limit))
                continue
            if where:
                if explicit:
                    raise CollectionError(
                        f"{name} : where ne s'applique qu'aux collections de photos"
                    )
                continue
            scored.extend(self._search_files(name, query, tag_list, limit))
        scored.sort(key=lambda s: s[0], reverse=True)
        results = [item for _score, item in scored[:limit]]
        wanted = set(return_fields or [])
        if wanted:  # photos : ne renvoyer que les champs demandés (économie de contexte)
            for item in results:
                if "fields" in item:
                    item["fields"] = {k: v for k, v in item["fields"].items() if k in wanted}
        return results

    def _search_files(
        self, name: str, query: str, tag_list: list[str], limit: int
    ) -> list[tuple[float, dict[str, Any]]]:
        from whoosh.qparser import MultifieldParser, OrGroup
        from whoosh.query import And, Or, Term

        ix = self._index(name)
        parser = MultifieldParser(["title", "content", "tags"], ix.schema,
                                  group=OrGroup.factory(0.9))
        q = parser.parse(query)
        if tag_list:
            q = And([q, Or([Term("tags", t) for t in tag_list])])
        out: list[tuple[float, dict[str, Any]]] = []
        seen: set[str] = set()
        with ix.searcher() as searcher:
            for hit in searcher.search(q, limit=max(limit * 6, 30)):
                stored = hit.fields()
                if stored["path"] in seen:
                    continue  # meilleur extrait seulement, une entrée par fichier / note
                seen.add(stored["path"])
                snippet = _TAG_RE.sub("", hit.highlights("content", top=2) or "").strip()
                out.append((float(hit.score), {
                    "collection": name,
                    "kind": stored.get("kind"),
                    "path": stored.get("path"),
                    "title": stored.get("title"),
                    "snippet": snippet or stored.get("content", "")[:300],
                    "tags": [t for t in (stored.get("tags") or "").split(",") if t],
                    "score": round(float(hit.score), 3),
                }))
        return out

    def _search_photos(
        self,
        name: str,
        fields: list[PhotoField],
        query: str,
        where: dict[str, Any],
        tag_list: list[str],
        limit: int,
    ) -> list[tuple[float, dict[str, Any]]]:
        from whoosh.qparser import MultifieldParser, OrGroup
        from whoosh.query import And, Every, Or, Term

        ix = self._index(name)
        prefix = photo_index.FIELD_PREFIX
        by_name = {f.name: f for f in fields}
        parts: list[Any] = []
        if query:
            searchable = ["content", "filename"] + [
                prefix + f.name for f in fields
                if f.type in ("text", "keywords") and prefix + f.name in ix.schema
            ]
            parser = MultifieldParser(searchable, ix.schema, group=OrGroup.factory(0.9))
            parts.append(parser.parse(query))
        for key, value in where.items():
            parts.append(_photo_filter(ix.schema, by_name[key], value))
        keyword_fields = [prefix + f.name for f in fields if f.type == "keywords"]
        if tag_list and keyword_fields:
            parts.append(Or([Term(k, fold(t)) for k in keyword_fields for t in tag_list]))
        q = parts[0] if len(parts) == 1 else And(parts) if parts else Every()
        out: list[tuple[float, dict[str, Any]]] = []
        with ix.searcher() as searcher:
            kwargs: dict[str, Any] = {"limit": limit}
            if not query:
                kwargs.update(sortedby="mtime", reverse=True)
            for hit in searcher.search(q, **kwargs):
                stored = hit.fields()
                values: dict[str, Any] = {}
                for f in fields:
                    raw = stored.get(prefix + f.name)
                    if f.type == "keywords":
                        values[f.name] = [t for t in (raw or "").split(",") if t]
                    elif raw is None:
                        values[f.name] = None if f.type == "number" else ""
                    else:
                        values[f.name] = raw
                score = float(hit.score) if query else 0.0
                out.append((score, {
                    "collection": name,
                    "kind": "photo",
                    "path": stored.get("path"),
                    "filename": stored.get("filename"),
                    "fields": values,
                    "score": round(score, 3),
                }))
        return out

    def summary(self, name: str) -> dict[str, Any]:
        entry = self.get(name)
        docs = 0
        try:
            with self._index(name).searcher() as searcher:
                docs = searcher.doc_count()
        except Exception:
            pass
        return {"name": name, **entry, "documents": docs}
