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

Tous les types acceptent un ``schema`` de champs en plus de leurs champs de base (voir
:mod:`collection_types`) : documents (remplis par les métadonnées des fichiers), veille et fiches
(``kind: records``, sans fichier source : remplis par l'agent, valeurs validées).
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

from . import collection_types, photo_index
from .extractors import (
    SUPPORTED_EXTENSIONS,
    chunk_text,
    compile_deny_patterns,
    extract_file,
    extract_metadata,
)
from .photo_schema import (
    PROMPT_MODES,
    PhotoField,
    SchemaError,
    filled_fields,
    fold,
    normalize_date,
    normalize_schema,
    record_problems,
    schema_hash,
    validate_record,
)
from .search import natural_query
from .secrets_mask import mask_secrets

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


def hermes_read_block(path: str) -> Optional[str]:
    """Raison pour laquelle Hermes interdit de lire ``path`` (fichiers d'identifiants du home et
    des profils : ``auth.json``, ``mcp-tokens/``, ``webhook_subscriptions.json``…, ``.env``,
    fichiers système), via ``agent.file_safety.get_read_block_error`` ; ``None`` si la lecture
    est permise.

    Hors de Hermes (module absent : tests, outil autonome), seuls :data:`SENSITIVE_PATTERNS`
    s'appliquent. Si la vérification échoue, le fichier est considéré comme bloqué."""
    try:
        from agent.file_safety import get_read_block_error
    except ImportError:
        return None
    try:
        return get_read_block_error(str(path))
    except Exception as exc:
        return f"vérification de Hermes impossible ({exc})"
_TAG_RE = re.compile(r"<[^>]+>")


class CollectionError(ValueError):
    """Erreur de configuration ou d'usage d'une collection (message destiné à l'agent)."""


def _schema(fields: Optional[list[PhotoField]] = None):
    """Index d'une collection de documents ou de fiches : champs de base + ``f_<nom>``."""
    from whoosh.analysis import CharsetFilter, StandardAnalyzer
    from whoosh.fields import ID, KEYWORD, NUMERIC, STORED, TEXT, Schema
    from whoosh.support.charset import accent_map

    analyzer = StandardAnalyzer() | CharsetFilter(accent_map)
    return Schema(
        **photo_index.dynamic_fields(fields or []),
        doc_id=ID(stored=True, unique=True),
        path=ID(stored=True),
        kind=ID(stored=True),  # file | note | record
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


def _is_records(entry: dict[str, Any]) -> bool:
    return entry.get("kind") == "records"


def _fields(entry: dict[str, Any]) -> list[PhotoField]:
    return photo_index.fields_from_entry(entry)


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


def parse_synonyms(value: Any) -> dict[str, list[str]]:
    """Synonymes d'une collection : ``{mot: [synonymes]}`` ou texte, une ligne par mot
    (``mot: syn1, syn2``). Lignes vides et ``#`` ignorées."""
    from .expansion import _clean

    if isinstance(value, str):
        data: dict[str, Any] = {}
        for line in value.splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if ":" not in line:
                raise CollectionError(f"synonymes : « mot: syn1, syn2 » attendu, lu « {line} »")
            key, _, rest = line.partition(":")
            data[key] = rest.split(",")
        value = data
    if value is not None and not isinstance(value, dict):
        raise CollectionError("synonymes : dictionnaire {mot: [synonymes]} attendu")
    return _clean(value or {})


def _set_expansion(entry: dict[str, Any], synonyms: Any, bridge: Optional[str], kind: str) -> None:
    from .expansion import BRIDGES

    if synonyms is not None:
        parsed = parse_synonyms(synonyms)
        if parsed:
            entry["synonyms"] = parsed
        else:
            entry.pop("synonyms", None)
    if bridge is not None:
        bridge = str(bridge or "").strip().lower()
        if bridge and bridge not in BRIDGES:
            raise CollectionError(f"query_bridge inconnu : {bridge!r} ({', '.join(BRIDGES)})")
        if bridge:
            entry["query_bridge"] = bridge
        else:
            entry.pop("query_bridge", None)


def _media(value: Any) -> str:
    media = str(value or "images").strip().lower()
    if media not in photo_index.MEDIA:
        raise CollectionError(f"media inconnu : {media!r} ({', '.join(photo_index.MEDIA)})")
    return media


def _vision_tool(value: Any) -> str:
    tool = str(value or "").strip()
    if len(tool) > 128 or any(c.isspace() for c in tool):
        raise CollectionError(f"vision_tool invalide : {tool!r}")
    return tool


def describe_variant(entry: dict[str, Any]) -> str:
    """Empreinte de ce qui change les descriptions en dehors du schéma : consigne, son mode et
    l'outil MCP propre à la collection (absent : empreinte inchangée pour les anciennes)."""
    variant = f"{entry.get('prompt_mode', '')}\n{entry.get('prompt', '')}"
    tool = str(entry.get("vision_tool") or "")
    return f"{variant}\n{tool}" if tool else variant


def _prompt_mode(mode: Any) -> str:
    mode = str(mode or "complete").strip().lower()
    if mode not in PROMPT_MODES:
        raise CollectionError(f"prompt_mode inconnu : {mode!r} ({', '.join(PROMPT_MODES)})")
    return mode


def _schema_fields(spec: Any, kind: str = "photos") -> list[PhotoField]:
    """Schéma donné par l'utilisateur → champs validés (vide accepté sauf pour les photos)."""
    try:
        return normalize_schema(spec, reserved=collection_types.reserved_names(kind),
                                allow_empty=kind != "photos")
    except SchemaError as exc:
        raise CollectionError(f"schéma invalide : {exc}") from exc


def _field_filter(schema: Any, f: PhotoField, value: Any) -> Any:
    """Filtre ``where`` d'un champ : choix exact, mots-clés tous présents, intervalle (nombre,
    date), préfixe de date (``2026-11``), texte."""
    from whoosh.qparser import QueryParser
    from whoosh.query import And, NullQuery, NumericRange, Or, Prefix, Term, TermRange

    if f.type == "embedding":
        raise CollectionError(f"{f.name} : la recherche par le sens n'est pas encore disponible")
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
    if f.type == "date":
        if isinstance(value, dict):
            low = normalize_date(value.get("min")) or None
            high = normalize_date(value.get("max")) or None
            return TermRange(key, low, high)
        out = []
        for v in items:
            text = str(v).strip()
            full = normalize_date(text) if len(text) >= 10 else ""
            # Filtre : score constant (whoosh-ng 7 classe les préfixes par pertinence).
            out.append(Term(key, full) if full else Prefix(key, text, constantscore=True))
        return Or(out)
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
        redact_secrets: bool = True,
    ) -> None:
        self.base_dir = Path(base_dir)
        #: Masque clés d'API, jetons et mots de passe des documents avant l'indexation.
        self.redact_secrets = bool(redact_secrets)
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
        """Registre des collections ; ``{}`` s'il n'existe pas encore.

        Un registre présent mais illisible (droits après une copie, JSON abîmé) lève
        :class:`CollectionError` au lieu de passer pour vide : sinon la première création
        l'écraserait et toutes les collections seraient perdues."""
        try:
            text = self._registry_path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return {}
        except OSError as exc:
            raise CollectionError(
                f"registre des collections illisible : {self._registry_path} ({exc}). "
                "Vérifiez le propriétaire et les droits du dossier whoosh-memory."
            ) from exc
        try:
            data = json.loads(text)
        except ValueError as exc:
            raise CollectionError(
                f"registre des collections abîmé : {self._registry_path} ({exc}). "
                "Restaurez-le depuis une sauvegarde ; il n'est pas écrasé."
            ) from exc
        if not isinstance(data, dict):
            raise CollectionError(f"registre des collections invalide : {self._registry_path}")
        return data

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
        blocked = hermes_read_block(str(path))
        if blocked:
            raise CollectionError(f"chemin protégé par Hermes : {path} ({blocked})")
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
        schema: Any = None,
        synonyms: Any = None,
        query_bridge: str = "",
        media: str = "images",
        vision_tool: str = "",
    ) -> dict[str, Any]:
        """``kind`` : ``files`` (défaut), ``photos`` (déduit de ``photo_schema``), ``veille``
        (sources web enregistrées par l'agent, ``settings`` : voir :data:`VEILLE_DEFAULTS`) ou
        ``records`` (fiches remplies par l'agent). ``schema`` : champs ajoutés aux champs de base
        (``photo_schema`` en est l'ancien nom, gardé pour les photos). Photos : ``media``
        (``images`` ou ``videos`` : GIF animés et courtes vidéos, serveur MCP requis) et
        ``vision_tool`` (outil MCP de la collection ; vide : celui des réglages)."""
        spec = schema if schema is not None else photo_schema
        kind = (kind or ("photos" if photo_schema is not None else "files")).strip().lower()
        if kind not in collection_types.KINDS:
            raise CollectionError(f"kind inconnu : {kind!r} ({', '.join(collection_types.KINDS)})")
        if kind == "photos" and spec in (None, "", {}):
            raise CollectionError("un schéma est obligatoire pour une collection de photos")
        fields = _schema_fields(spec, kind) if spec is not None else []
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
        _set_expansion(entry, synonyms, query_bridge, kind)
        if fields:
            entry.update(fields=[f.to_dict() for f in fields], schema_hash=schema_hash(fields))
        if kind == "records":
            if entry["sources"]:
                raise CollectionError("une collection de fiches n'a pas de dossier source "
                                      "(alimentée par whoosh_collection_add)")
            entry["kind"] = "records"
        if kind == "photos":
            entry.update(
                kind="photos",
                fields=[f.to_dict() for f in fields],
                schema_hash=schema_hash(fields),
                recall=False,  # descriptions d'images : jamais injectées avant les tours
                prompt=(prompt or "").strip(),
                prompt_mode=_prompt_mode(prompt_mode),
                media=_media(media),
            )
            if _vision_tool(vision_tool):
                entry["vision_tool"] = _vision_tool(vision_tool)
            if not entry["extensions"]:
                entry["extensions"] = photo_index.default_extensions(entry["media"])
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
        schema: Any = None,
        synonyms: Any = None,
        query_bridge: Optional[str] = None,
        media: Optional[str] = None,
        vision_tool: Optional[str] = None,
    ) -> dict[str, Any]:
        registry = self._load()
        entry = registry.get(name)
        if entry is None:
            self.get(name)  # message d'erreur standard
        assert entry is not None
        spec = schema if schema is not None else photo_schema
        if spec is not None:
            self._update_schema(name, entry, spec)
        if prompt is not None or prompt_mode is not None:
            if not _is_photos(entry):
                raise CollectionError("prompt ne s'applique qu'à une collection de photos")
            if prompt is not None:
                entry["prompt"] = prompt.strip()
            if prompt_mode is not None:
                entry["prompt_mode"] = _prompt_mode(prompt_mode)
        if media is not None or vision_tool is not None:
            if not _is_photos(entry):
                raise CollectionError("media et vision_tool ne s'appliquent qu'à une collection "
                                      "de photos")
            if media is not None:
                entry["media"] = _media(media)
            if vision_tool is not None:
                if _vision_tool(vision_tool):
                    entry["vision_tool"] = _vision_tool(vision_tool)
                else:
                    entry.pop("vision_tool", None)
        if settings is not None:
            if not _is_veille(entry):
                raise CollectionError("settings ne s'applique qu'à une collection de veille")
            entry["settings"] = veille_settings(settings, entry.get("settings"))
            self._veille_cache.pop(name, None)
        if description is not None and description.strip():
            entry["description"] = description.strip()
        if (_is_veille(entry) or _is_records(entry)) and _as_list(add_paths):
            raise CollectionError("une collection de veille ou de fiches n'a pas de dossier source")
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
            entry["recall"] = bool(recall) and entry.get("kind", "files") in ("files", "records")
        if private is not None:
            entry["private"] = bool(private)
        if synonyms is not None or query_bridge is not None:
            _set_expansion(entry, synonyms, query_bridge, entry.get("kind") or "files")
        registry[name] = entry
        self._save(registry)
        return {"name": name, **entry}

    def _update_schema(self, name: str, entry: dict[str, Any], spec: Any) -> None:
        """Nouveau jeu de champs : ajout et retrait possibles, changement de type refusé.

        Un champ ajouté reçoit sa colonne tout de suite (sans réindexer) ; documents : le
        manifeste est vidé pour relire les métadonnées au prochain passage."""
        kind = entry.get("kind", "files")
        old = {f.name: f for f in _fields(entry)}
        new = _schema_fields(spec, kind)
        changed = [f.name for f in new if f.name in old and old[f.name].type != f.type]
        if changed:
            raise CollectionError(
                "changement de type refusé pour : " + ", ".join(changed)
                + " (créer un nouveau champ, ou recréer la collection)"
            )
        added = [f for f in new if f.name not in old]
        if added:
            if _is_veille(entry):
                self.veille(name).add_fields(added)
            elif photo_index.add_missing_fields(self._index(name), added):
                self._indexes.pop(name, None)
            if kind == "files" and filled_fields(added):
                self._manifest_path(name).unlink(missing_ok=True)
        entry["fields"] = [f.to_dict() for f in new]
        entry["schema_hash"] = schema_hash(new)
        self._veille_cache.pop(name, None)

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
            index = VeilleIndex(self.base_dir / name, half_life_days=settings["half_life_days"],
                                fields=_fields(entry))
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
                entry = self._load().get(name) or {}
                if exists_in(str(d)):
                    ix = open_dir(str(d))
                    if photo_index.add_missing_fields(ix, _fields(entry)):
                        ix = open_dir(str(d))
                else:
                    schema = (
                        photo_index.build_index_schema(_fields(entry))
                        if _is_photos(entry) else _schema(_fields(entry))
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
                if hermes_read_block(str(real)):
                    continue  # identifiants de Hermes : jamais indexés (retirés s'ils l'étaient)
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
        if _is_records(entry):
            stats = {"records": True, "documents": self.summary(name).get("documents", 0),
                     "hint": "alimentée par whoosh_collection_add, pas par un dossier"}
            self._record_scan(name, {"documents": stats["documents"]})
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
                variant=describe_variant(entry),
                progress=progress,
                enforce_required=not (entry.get("prompt_mode") == "replace"
                                      and str(entry.get("prompt") or "").strip()),
            )
            self._record_scan(name, stats)
            return stats
        ix = self._index(name)
        fields = filled_fields(_fields(entry))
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
                    text = doc.text
                    if self.redact_secrets:
                        text, masked = mask_secrets(text)
                        if masked:
                            stats["secrets_masked"] = stats.get("secrets_masked", 0) + masked
                    chunks = chunk_text(text, size=self.chunk_size)
                    if not chunks:
                        stats["empty"] += 1
                        manifest[path] = current[path]
                        continue
                    # Champs du schéma : depuis les métadonnées du fichier, sur chaque morceau
                    # (les filtres where portent sur les morceaux).
                    extra = photo_index.field_values(fields, collection_types.metadata_values(
                        extract_metadata(path), fields)) if fields else {}
                    if extra:
                        stats["with_metadata"] = stats.get("with_metadata", 0) + 1
                    for n, chunk in enumerate(chunks):
                        writer.add_document(
                            doc_id=f"file:{hashlib.sha256(path.encode()).hexdigest()[:16]}#{n}",
                            path=path,
                            kind="file",
                            title=Path(path).name,
                            content=chunk,
                            mtime=int(current[path][0] // 1_000_000_000),
                            chunk=n,
                            **extra,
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
        title: str = "",
        content: str = "",
        tags: Iterable[str] | str = (),
        path: str = "",
        added_by: str = "",
        fields: Optional[dict[str, Any]] = None,
    ) -> dict[str, Any]:
        """Dépose un contenu produit par l'agent : note (documents) ou fiche (``records``) ;
        même ``path`` = remplacement. ``fields`` : valeurs des champs du schéma, validées."""
        entry = self.get(name)
        if _is_veille(entry):
            raise CollectionError("collection de veille : utiliser whoosh_veille_add")
        if _is_photos(entry):
            raise CollectionError("collection de photos : le contenu vient du scan (action=index)")
        schema_fields = _fields(entry)
        if fields and not filled_fields(schema_fields):
            raise CollectionError(f"{name} n'a pas de schéma : fields ne s'applique pas")
        try:
            values = validate_record(fields or {}, schema_fields) if schema_fields else {}
        except SchemaError as exc:
            raise CollectionError(f"{name} : {exc}") from exc
        title = (title or "").strip()
        content = (content or "").strip()
        record = _is_records(entry)
        if record and not (title or content or any(v not in ("", None, []) for v in
                                                   values.values())):
            raise CollectionError("une fiche demande au moins title, content ou fields")
        if not record and not content:
            raise CollectionError("content est obligatoire")
        # Texte cherchable : contenu, puis valeurs textuelles des champs.
        parts = [content] + [
            " ".join(v) if isinstance(v, list) else str(v)
            for f in filled_fields(schema_fields)
            if f.type in ("text", "choice", "keywords") and (v := values.get(f.name))
        ]
        text = "\n".join(x for x in parts if x) or title
        seed = path.strip() or (
            f"record:{hashlib.sha256((title + text).encode()).hexdigest()[:16]}" if record
            else f"note:{hashlib.sha256(content.encode()).hexdigest()[:16]}"
        )
        key = seed
        prefix = "record" if record else "note"
        extra = photo_index.field_values(schema_fields, values)
        ix = self._index(name)
        writer = ix.writer(timeout=_LOCK_TIMEOUT, delay=0.1)
        try:
            writer.delete_by_term("path", key)
            if self.redact_secrets:
                text = mask_secrets(text)[0]
            chunks = chunk_text(text, size=self.chunk_size) or [text]
            for n, chunk in enumerate(chunks):
                writer.add_document(
                    doc_id=f"{prefix}:{hashlib.sha256(key.encode()).hexdigest()[:16]}#{n}",
                    path=key,
                    kind=prefix,
                    title=title or ("Fiche" if record else "Note"),
                    content=chunk,
                    tags=",".join(t.lower() for t in _as_list(tags)),
                    mtime=int(time.time()),
                    added_by=added_by,
                    chunk=n,
                    **extra,
                )
            writer.commit()
        except Exception:
            writer.cancel()
            raise
        out: dict[str, Any] = {"collection": name, "path": key, "chunks": len(chunks)}
        if values:
            out["fields"] = values
        return out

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
        expansion_mode: str = "off",
        expanded: Optional[list[dict[str, Any]]] = None,
    ) -> list[dict[str, Any]]:
        """Recherche plein texte ; ``where`` filtre les champs du schéma d'une collection.

        Sans ``query``, ``where`` seul suffit (résultats par date décroissante). Les collections
        sans les champs demandés sont ignorées, sauf si elles sont nommées explicitement
        (``explicit``) : erreur. ``expansion_mode`` (``off`` | ``synonyms`` | ``synonyms+prf``)
        ajoute les synonymes du profil et de chaque collection (``synonyms``, ``query_bridge``) ;
        les termes ajoutés sont ajoutés à ``expanded`` (``{collection, term, ...}``).
        """
        query = (query or "").strip()
        where = dict(where or {})
        if not query and not where:
            return []
        tag_list = [t.lower() for t in _as_list(tags)]
        scored: list[tuple[float, dict[str, Any]]] = []
        for name in names:
            entry = self.get(name)
            fields = _fields(entry)
            exp = self._expansion(entry, expansion_mode) if query else None
            missing = sorted(set(where) - {f.name for f in fields})
            if missing:
                if explicit:
                    known = ", ".join(f.name for f in filled_fields(fields)) or "aucun"
                    raise CollectionError(
                        f"{name} : champ(s) inconnu(s) {', '.join(missing)} (champs : {known})"
                    )
                continue
            if _is_photos(entry):
                scored.extend(self._search_photos(name, fields, query, where, tag_list, limit,
                                                  expansion=exp))
            elif _is_veille(entry):
                for item in self.veille(name).search(query, topics=tag_list, limit=limit,
                                                     where=where, expansion=exp):
                    score = float(item.get("score") or 0.0)
                    scored.append((score, {"collection": name, "kind": "veille", **item}))
            else:
                scored.extend(self._search_files(name, query, tag_list, limit, fields, where,
                                                 expansion=exp))
            if exp is not None and expanded is not None:
                expanded.extend({"collection": name, **t} for t in exp.added)
        scored.sort(key=lambda s: s[0], reverse=True)
        results = [item for _score, item in scored[:limit]]
        wanted = set(return_fields or [])
        if wanted:  # photos : ne renvoyer que les champs demandés (économie de contexte)
            for item in results:
                if "fields" in item:
                    item["fields"] = {k: v for k, v in item["fields"].items() if k in wanted}
        return results

    def _expansion(self, entry: dict[str, Any], mode: str) -> Any:
        """Synonymes d'une collection : fournis, profil, ``synonyms`` de la collection et
        ``query_bridge`` (photos). ``None`` si l'expansion est coupée ou indisponible."""
        from . import expansion

        if mode == "off" or not expansion.available():
            return None
        mapping = expansion.load_dictionary(
            self.base_dir.parent.parent, extra=entry.get("synonyms") or {},
            bridge=str(entry.get("query_bridge") or ""))
        exp = expansion.Expansion(mapping, mode=mode)
        return exp if exp.enabled else None

    def _search_files(
        self, name: str, query: str, tag_list: list[str], limit: int,
        fields: Optional[list[PhotoField]] = None, where: Optional[dict[str, Any]] = None,
        expansion: Any = None,
    ) -> list[tuple[float, dict[str, Any]]]:
        """Documents, notes et fiches ; ``where`` filtre les champs du schéma."""
        from whoosh.qparser import MultifieldParser, OrGroup
        from whoosh.query import And, Every, Or, Term

        ix = self._index(name)
        by_name = {f.name: f for f in fields or []}
        fields = filled_fields(fields or [])
        prefix = photo_index.FIELD_PREFIX
        parts: list[Any] = []
        if query:
            searchable = ["title", "content", "tags"] + [
                prefix + f.name for f in fields
                if f.type in ("text", "keywords") and prefix + f.name in ix.schema
            ]
            parser = MultifieldParser(searchable, ix.schema, group=OrGroup.factory(0.9))
            parts.append(parser.parse(natural_query(query)))
        out: list[tuple[float, dict[str, Any]]] = []
        seen: set[str] = set()
        with ix.searcher() as searcher:
            if parts and expansion is not None:
                parts[0] = expansion.expand_query(
                    parts[0], ix.schema, ["content", *[f for f in searchable if f != "content"]],
                    searcher=searcher)
            for key, value in (where or {}).items():
                parts.append(_field_filter(ix.schema, by_name[key], value))
            if tag_list:
                parts.append(Or([Term("tags", t) for t in tag_list]))
            q = parts[0] if len(parts) == 1 else And(parts) if parts else Every()
            kwargs: dict[str, Any] = {"limit": max(limit * 6, 30)}
            if not query:
                kwargs.update(sortedby="mtime", reverse=True)
            for hit in searcher.search(q, **kwargs):
                stored = hit.fields()
                if stored["path"] in seen:
                    continue  # meilleur extrait seulement, une entrée par fichier / note
                seen.add(stored["path"])
                snippet = _TAG_RE.sub("", hit.highlights("content", top=2) or "").strip()
                score = float(hit.score) if query else 0.0
                item = {
                    "collection": name,
                    "kind": stored.get("kind"),
                    "path": stored.get("path"),
                    "title": stored.get("title"),
                    "snippet": snippet or stored.get("content", "")[:300],
                    "tags": [t for t in (stored.get("tags") or "").split(",") if t],
                    "score": round(score, 3),
                }
                if fields:
                    item["fields"] = photo_index.stored_values(fields, stored)
                out.append((score, item))
                if len(out) >= limit:
                    break
        return out

    def _search_photos(
        self,
        name: str,
        fields: list[PhotoField],
        query: str,
        where: dict[str, Any],
        tag_list: list[str],
        limit: int,
        expansion: Any = None,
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
            parts.append(parser.parse(natural_query(query)))
        out: list[tuple[float, dict[str, Any]]] = []
        with ix.searcher() as searcher:
            if parts and expansion is not None:
                parts[0] = expansion.expand_query(parts[0], ix.schema, searchable,
                                                  searcher=searcher)
            for key, value in where.items():
                parts.append(_field_filter(ix.schema, by_name[key], value))
            keyword_fields = [prefix + f.name for f in fields if f.type == "keywords"]
            if tag_list and keyword_fields:
                parts.append(Or([Term(k, fold(t)) for k in keyword_fields for t in tag_list]))
            q = parts[0] if len(parts) == 1 else And(parts) if parts else Every()
            kwargs: dict[str, Any] = {"limit": limit}
            if not query:
                kwargs.update(sortedby="mtime", reverse=True)
            for hit in searcher.search(q, **kwargs):
                stored = hit.fields()
                values = photo_index.stored_values(fields, stored)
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

    # -- aperçu : contrôle du contenu indexé --

    def _preview_items(self, name: str, entry: dict[str, Any],
                       fields: list[PhotoField]) -> list[dict[str, Any]]:
        """Une entrée par élément indexé (fichier, photo, fiche, source), du plus récent."""
        items: list[dict[str, Any]] = []
        if _is_veille(entry):
            index = self.veille(name)
            with index._ix.searcher() as searcher:
                for stored in searcher.all_stored_fields():
                    item = index._to_item(stored)
                    items.append({
                        "id": item["id"], "path": item.get("url") or "", "title": item["title"],
                        "snippet": item["summary"][:400], "tags": item["topics"],
                        "values": item.get("fields") or {},
                        "date": item["last_seen"], "_sort": float(stored.get("last_seen") or 0),
                    })
        elif _is_photos(entry):
            with self._index(name).searcher() as searcher:
                for stored in searcher.all_stored_fields():
                    if stored.get("kind") != "photo":
                        continue
                    items.append({
                        "id": stored.get("doc_id"), "path": stored.get("path") or "",
                        "title": stored.get("filename") or "", "snippet": "",
                        "values": photo_index.stored_values(fields, stored),
                        "model": stored.get("described_by") or "", "sha": stored.get("sha256"),
                        "_sort": float(stored.get("mtime") or 0),
                    })
        else:
            by_path: dict[str, dict[str, Any]] = {}
            with self._index(name).searcher() as searcher:
                for stored in searcher.all_stored_fields():
                    path = stored.get("path") or stored.get("doc_id") or ""
                    chunk = int(stored.get("chunk") or 0)
                    item = by_path.get(path)
                    if item is None:
                        item = by_path[path] = {
                            "id": stored.get("doc_id"), "path": path, "chunks": 0,
                            "kind": stored.get("kind"), "_chunk": None,
                            "_sort": float(stored.get("mtime") or 0),
                        }
                    item["chunks"] += 1
                    if item["_chunk"] is None or chunk < item["_chunk"]:
                        item.update(
                            _chunk=chunk, id=stored.get("doc_id"),
                            title=stored.get("title") or Path(path).name,
                            snippet=(stored.get("content") or "")[:400],
                            tags=[t for t in (stored.get("tags") or "").split(",") if t],
                            values=photo_index.stored_values(fields, stored) if fields else {},
                        )
            items = list(by_path.values())
            for item in items:
                item.pop("_chunk", None)
        for item in items:
            item["problems"] = record_problems(fields, item["values"]) if fields else []
        items.sort(key=lambda i: i.pop("_sort", 0.0), reverse=True)
        return items

    def preview(
        self,
        name: str,
        *,
        offset: int = 0,
        limit: int = 24,
        problems_only: bool = False,
        field: str = "",
        value: Optional[str] = None,
        query: str = "",
    ) -> dict[str, Any]:
        """Contenu réel de l'index d'une collection, pour vérifier qu'il suit le schéma.

        Renvoie une page d'éléments (valeurs extraites et écarts avec le schéma), la répartition
        des valeurs des champs « choix » et « mots-clés », le nombre de valeurs vides par champ et,
        pour les photos, les descriptions qui ont échoué. Filtres : ``problems_only``,
        ``field`` + ``value`` (``""`` : champ vide), ``query`` (texte dans le titre ou l'extrait).
        """
        entry = self.get(name)
        fields = filled_fields(_fields(entry))
        by_name = {f.name: f for f in fields}
        if field and field not in by_name:
            raise CollectionError(f"{name} : champ inconnu {field}")
        items = self._preview_items(name, entry, fields)

        distribution: dict[str, dict[str, int]] = {}
        empty: dict[str, int] = {f.name: 0 for f in fields}
        issues: dict[str, int] = {}
        for item in items:
            for f in fields:
                v = item["values"].get(f.name)
                if v in (None, "", []):
                    empty[f.name] += 1
                elif f.type == "choice":
                    counts = distribution.setdefault(f.name, {})
                    counts[str(v)] = counts.get(str(v), 0) + 1
                elif f.type == "keywords":
                    counts = distribution.setdefault(f.name, {})
                    for t in v:
                        counts[t] = counts.get(t, 0) + 1
            for p in item["problems"]:
                issues[p["issue"]] = issues.get(p["issue"], 0) + 1
        for key, counts in distribution.items():
            top = sorted(counts.items(), key=lambda kv: kv[1], reverse=True)
            distribution[key] = dict(top[:20 if by_name[key].type == "keywords" else 50])

        def keep(item: dict[str, Any]) -> bool:
            if problems_only and not item["problems"]:
                return False
            if field:
                v = item["values"].get(field)
                if value in (None, ""):
                    if v not in (None, "", []):
                        return False
                elif isinstance(v, list):
                    if fold(value) not in {fold(t) for t in v}:
                        return False
                elif fold(str(v if v is not None else "")) != fold(value):
                    return False
            if query:
                q = fold(query)
                hay = fold(" ".join([item.get("title") or "", item.get("snippet") or "",
                                     item.get("path") or ""]))
                if q not in hay:
                    return False
            return True

        matched = [i for i in items if keep(i)]
        offset, limit = max(0, int(offset)), max(1, min(int(limit), 200))
        out: dict[str, Any] = {
            "name": name, "kind": entry.get("kind") or "files",
            "fields": [f.to_dict() for f in fields],
            "total": len(items), "matched": len(matched), "offset": offset, "limit": limit,
            "items": matched[offset:offset + limit],
            "with_problems": sum(1 for i in items if i["problems"]),
            "issues": issues, "empty": empty, "distribution": distribution,
        }
        if _is_photos(entry):
            failures = {p: v for p, v in photo_index.failures_of(self.base_dir / name).items()
                        if os.path.exists(p)}  # photo supprimée depuis : plus à signaler
            out["failure_count"] = len(failures)
            out["quality"] = photo_index.quality(
                self.base_dir / name, photo_index.fields_from_entry(entry),
                describe_variant(entry))
            out["failures"] = [
                {"path": p, **(v if isinstance(v, dict) else {"error": str(v)})}
                for p, v in sorted(failures.items())[:50]
            ]
        return out

    def preview_item(self, name: str, path: str) -> dict[str, Any]:
        """Détail d'un élément de l'aperçu : texte indexé complet (fichiers, fiches, veille) ou
        réponse brute du modèle de vision et problèmes relevés à la description (photos)."""
        entry = self.get(name)
        fields = filled_fields(_fields(entry))
        if _is_veille(entry):
            index = self.veille(name)
            with index._ix.searcher() as searcher:
                stored = searcher.document(url=path) or searcher.document(doc_id=path)
            if not stored:
                raise CollectionError(f"élément introuvable : {path}")
            item = index._to_item(stored)
            return {"path": path, "title": item["title"], "text": item["summary"],
                    "key_points": item["key_points"], "values": item.get("fields") or {},
                    "problems": record_problems(fields, item.get("fields") or {})}
        with self._index(name).searcher() as searcher:
            docs = list(searcher.documents(path=path))
        if not docs:
            raise CollectionError(f"élément introuvable : {path}")
        docs.sort(key=lambda d: int(d.get("chunk") or 0))
        first = docs[0]
        values = photo_index.stored_values(fields, first) if fields else {}
        out: dict[str, Any] = {"path": path, "values": values,
                               "problems": record_problems(fields, values) if fields else []}
        if _is_photos(entry):
            desc = photo_index.description_of(self.base_dir / name, str(first.get("sha256") or ""))
            out.update(title=first.get("filename") or "", model=first.get("described_by") or "",
                       raw=desc.get("raw", ""), described_at=desc.get("at"),
                       model_problems=desc.get("problems") or [])
            return out
        text = "\n\n".join(str(d.get("content") or "") for d in docs)
        out.update(title=first.get("title") or Path(path).name, chunks=len(docs),
                   text=text[:20000], truncated=len(text) > 20000)
        return out

    def forget_photo(self, name: str, path: str) -> bool:
        """Oublie la description d'une photo pour qu'un prochain passage la redécrive."""
        entry = self.get(name)
        if not _is_photos(entry):
            raise CollectionError(f"{name} n'est pas une collection de photos")
        return photo_index.forget_photo(self.base_dir / name, path)

    def summary(self, name: str) -> dict[str, Any]:
        entry = self.get(name)
        extra: dict[str, Any] = {}
        if any(f.type == "embedding" for f in _fields(entry)):
            extra["semantic_search"] = (
                "pending: semantic fields are recorded and will be computed once whoosh-ng "
                "provides vector search"
            )
        if _is_veille(entry):
            try:
                stats = self.veille(name).stats()
            except Exception:
                stats = {"documents": 0}
            return {"name": name, **entry, **stats, **extra}
        docs = 0
        try:
            with self._index(name).searcher() as searcher:
                docs = searcher.doc_count()
        except Exception:
            pass
        return {"name": name, **entry, "documents": docs, **extra}
