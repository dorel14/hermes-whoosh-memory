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
import threading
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

_CREATE_LOCK = threading.Lock()

__all__ = ["Collections", "CollectionError", "RESERVED_NAMES"]

NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{1,39}$")
RESERVED_NAMES = {"memory", "index", "skills", "photos", "collections", "all"}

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


def _is_veille(entry: dict[str, Any]) -> bool:
    return entry.get("kind") == "veille"


#: Réglages d'une collection de veille (anciennement veille_* de la configuration mémoire).
VEILLE_DEFAULTS: dict[str, Any] = {
    "half_life_days": 30.0,      # demi-vie de la fraîcheur dans le classement
    "max_age_days": 180.0,       # fiches plus anciennes purgées (0 = jamais)
    "prefetch": False,           # injecter la veille pertinente avant chaque tour
    "prefetch_top_k": 2,
    "prefetch_days": 30.0,
    "prefetch_max_chars": 1200,
}


def veille_settings(raw: Any, base: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    """Réglages de veille validés (types, bornes) ; clés inconnues refusées."""
    out = dict(base or VEILLE_DEFAULTS)
    if raw is None:
        return out
    if not isinstance(raw, dict):
        raise CollectionError("settings doit être un objet")
    unknown = sorted(set(raw) - set(VEILLE_DEFAULTS))
    if unknown:
        raise CollectionError(f"réglage(s) de veille inconnu(s) : {', '.join(unknown)}")
    for key, value in raw.items():
        default = VEILLE_DEFAULTS[key]
        try:
            if isinstance(default, bool):
                out[key] = value if isinstance(value, bool) else str(value).lower() in (
                    "1", "true", "oui", "yes", "on")
            elif isinstance(default, int):
                out[key] = max(0, int(value))
            else:
                out[key] = max(0.0, float(value))
        except (TypeError, ValueError) as exc:
            raise CollectionError(f"{key} : valeur invalide {value!r}") from exc
    return out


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
        self._veille_cache: dict[str, Any] = {}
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

    def check_path(self, raw: str) -> str:
        """Chemin réel (liens résolus) sous une racine autorisée, sinon :class:`CollectionError`."""
        return self._check_path(raw)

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
        kind: str = "",
        settings: Optional[dict[str, Any]] = None,
    ) -> dict[str, Any]:
        """``kind`` : ``files`` (défaut), ``photos`` (déduit de ``photo_schema``) ou ``veille``
        (sources web enregistrées par l'agent, ``settings`` : voir :data:`VEILLE_DEFAULTS`)."""
        kind = (kind or ("photos" if photo_schema is not None else "files")).strip().lower()
        if kind not in ("files", "photos", "veille"):
            raise CollectionError(f"kind inconnu : {kind!r} (files, photos, veille)")
        if kind == "photos" and photo_schema is None:
            raise CollectionError("photo_schema est obligatoire pour une collection de photos")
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
        if kind == "veille":
            if entry["sources"]:
                raise CollectionError("une collection de veille n'a pas de dossier source "
                                      "(alimentée par whoosh_veille_add)")
            entry.update(kind="veille", recall=False, settings=veille_settings(settings))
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
        settings: Optional[dict[str, Any]] = None,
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
        if settings is not None:
            if not _is_veille(entry):
                raise CollectionError("settings ne s'applique qu'à une collection de veille")
            entry["settings"] = veille_settings(settings, entry.get("settings"))
            self._veille_cache.pop(name, None)
        if description is not None and description.strip():
            entry["description"] = description.strip()
        if _is_veille(entry) and _as_list(add_paths):
            raise CollectionError("une collection de veille n'a pas de dossier source")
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
            entry["recall"] = bool(recall) and entry.get("kind", "files") == "files"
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
        self._veille_cache.pop(name, None)
        shutil.rmtree(self.base_dir / name, ignore_errors=True)
        return {"dropped": name}

    # -- veille --

    def veille(self, name: str):
        """Index de veille (:class:`veille_index.VeilleIndex`) d'une collection ``kind: veille``."""
        entry = self.get(name)
        if not _is_veille(entry):
            raise CollectionError(f"{name} n'est pas une collection de veille")
        index = self._veille_cache.get(name)
        if index is None:
            from .veille_index import VeilleIndex

            settings = veille_settings(None, entry.get("settings"))
            index = VeilleIndex(self.base_dir / name, half_life_days=settings["half_life_days"])
            self._veille_cache[name] = index
        return index

    def veille_names(self, names: Optional[Iterable[str]] = None) -> list[str]:
        """Collections de veille parmi ``names`` (toutes par défaut)."""
        pool = list(names) if names is not None else self.names()
        registry = self._load()
        return [n for n in pool if _is_veille(registry.get(n) or {})]

    def adopt_veille_index(self, name: str, legacy_dir: Path, settings: dict[str, Any],
                           description: str) -> dict[str, Any]:
        """Reprend l'ancien index de veille (``<données>/veille``, avant 0.12) comme collection."""
        target = self.base_dir / name
        if name in self._load() or target.exists():
            raise CollectionError(f"la collection '{name}' existe déjà")
        entry = self.create(name, description=description, kind="veille", settings=settings,
                            created_by="migration")
        shutil.move(str(legacy_dir), str(target))
        self._veille_cache.pop(name, None)
        return entry

    # -- index --

    def _index(self, name: str):
        from whoosh.index import create_in, exists_in, open_dir

        ix = self._indexes.get(name)
        if ix is None:
            d = self.base_dir / name
            d.mkdir(parents=True, exist_ok=True)
            # Plusieurs instances (onglet du dashboard, thread de scan) peuvent ouvrir le même
            # index en même temps : la création est faite sous verrou, une seule fois.
            with _CREATE_LOCK:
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
        if _is_veille(entry):
            index = self.veille(name)
            max_age = veille_settings(None, entry.get("settings"))["max_age_days"]
            purged = index.purge(max_age) if max_age > 0 else 0
            stats = {"veille": True, "purged": purged, **index.stats(),
                     "hint": "alimentée par whoosh_veille_add, pas par un dossier"}
            self._record_scan(name, {"purged": purged, "documents": stats["documents"]})
            return stats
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
        if _is_veille(self.get(name)):
            raise CollectionError("collection de veille : utiliser whoosh_veille_add")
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
            if _is_veille(entry):
                for item in self.veille(name).search(query, topics=tag_list, limit=limit):
                    score = float(item.get("score") or 0.0)
                    scored.append((score, {"collection": name, "kind": "veille", **item}))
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
        if _is_veille(entry):
            try:
                stats = self.veille(name).stats()
            except Exception:
                stats = {"documents": 0}
            return {"name": name, **entry, **stats}
        docs = 0
        try:
            with self._index(name).searcher() as searcher:
                docs = searcher.doc_count()
        except Exception:
            pass
        return {"name": name, **entry, "documents": docs}
