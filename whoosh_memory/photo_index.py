"""Index des collections de photos : schéma whoosh dérivé des champs choisis et scan décrit.

Le schéma de l'index est construit à partir des champs définis par l'utilisateur
(:mod:`photo_schema`) :

- quand ``whoosh_modern`` est importable, on laisse ``SchemaDiscovery.from_sample`` déduire les
  types d'une fiche d'exemple ; avec whoosh-ng ≥ 5.5 les options ``stored`` /
  ``text_analyzer`` / ``keyword_options`` sont passées directement, sinon les champs sont
  reconstruits après coup (même résultat) ;
- sinon (``whoosh_modern`` absent, ou numpy manquant en 5.4.0), correspondance directe.

Champs dynamiques préfixés ``f_`` : ``choice`` → ``ID`` (filtre exact), ``keywords`` →
``KEYWORD`` (virgules, minuscules), ``text`` → ``TEXT`` sans accents, ``number`` →
``NUMERIC(float)``. Tous stockés, pour renvoyer les valeurs dans les résultats.

Le scan ne décrit que les images nouvelles ou dont le schéma a changé ; les descriptions sont
mises en cache par empreinte sha256 (``descriptions.json``) : un fichier renommé ou déplacé n'est
pas renvoyé au modèle. ``limit`` borne le nombre d'appels au modèle par passage ; le reste est
signalé ``pending`` et traité au passage suivant.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import time
from pathlib import Path
from typing import Any, Callable, Iterable, Optional

from .photo_schema import PhotoField, filled_fields, schema_hash, validate_photo

logger = logging.getLogger(__name__)

__all__ = [
    "MEDIA",
    "PHOTO_EXTENSIONS",
    "VIDEO_EXTENSIONS",
    "FIELD_PREFIX",
    "build_index_schema",
    "fields_from_entry",
    "photo_document",
    "scan_photos",
]

PHOTO_EXTENSIONS = (
    ".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp", ".tif", ".tiff", ".heic",
)
#: Collections ``media: videos`` : GIF animés et courtes vidéos, envoyés tels quels à l'outil MCP.
VIDEO_EXTENSIONS = (".gif", ".mp4", ".webm", ".mov", ".mkv", ".m4v")
MEDIA = ("images", "videos")
FIELD_PREFIX = "f_"
_COMMIT_EVERY = 10
_LOCK_TIMEOUT = 10.0


def _analyzer():
    from whoosh.analysis import CharsetFilter, StandardAnalyzer
    from whoosh.support.charset import accent_map

    return StandardAnalyzer() | CharsetFilter(accent_map)


def _fixed_fields() -> dict[str, Any]:
    from whoosh.fields import ID, NUMERIC, TEXT

    return {
        "doc_id": ID(stored=True, unique=True),
        "path": ID(stored=True),
        "filename": TEXT(stored=True, analyzer=_analyzer(), field_boost=1.5),
        "sha256": ID(stored=True),
        "mtime": NUMERIC(int, bits=64, stored=True, sortable=True),
        "kind": ID(stored=True),
        "content": TEXT(stored=True, analyzer=_analyzer()),
        "described_by": ID(stored=True),
    }


_KEYWORD_OPTIONS = {"commas": True, "lowercase": True, "scorable": True}


def _sample_value(f: PhotoField) -> Any:
    return {"keywords": ["exemple"], "number": 1.5}.get(f.type, "exemple de texte")


def _direct_field(f: PhotoField) -> Any:
    from whoosh.fields import ID, KEYWORD, NUMERIC, TEXT

    if f.type == "choice":
        return ID(stored=True)
    if f.type == "date":  # AAAA-MM-JJ : l'ordre alphabétique est l'ordre chronologique
        return ID(stored=True, sortable=True)
    if f.type == "keywords":
        return KEYWORD(stored=True, **_KEYWORD_OPTIONS)
    if f.type == "number":
        return NUMERIC(float, stored=True)
    return TEXT(stored=True, analyzer=_analyzer())


def _finish(field: Any) -> Any:
    """Champ déduit par whoosh-ng 5.4.0 (options par défaut) → champ prêt à indexer."""
    from whoosh.fields import KEYWORD, NUMERIC, TEXT

    if isinstance(field, type):
        field = field()
    if isinstance(field, TEXT):
        return TEXT(stored=True, analyzer=_analyzer())
    if isinstance(field, KEYWORD):
        return KEYWORD(stored=True, **_KEYWORD_OPTIONS)
    if isinstance(field, NUMERIC):
        return NUMERIC(float, stored=True)  # 5.4.0 déduit NUMERIC() entier pour 1.5
    return field


def _discovered_fields(fields: list[PhotoField]) -> Optional[dict[str, Any]]:
    """Types déduits par ``SchemaDiscovery`` ; ``None`` si ``whoosh_modern`` est inutilisable."""
    try:
        from whoosh_modern.schema_discovery import SchemaDiscovery
    except Exception as exc:  # absent, ou dépendance manquante (numpy en 5.4.0)
        logger.debug("whoosh-memory: SchemaDiscovery indisponible (%s), schéma direct", exc)
        return None
    direct = ("choice", "date")
    sample = {FIELD_PREFIX + f.name: _sample_value(f) for f in fields if f.type not in direct}
    overrides = {FIELD_PREFIX + f.name: _direct_field(f) for f in fields if f.type in direct}
    if not sample:
        return overrides
    try:
        schema = SchemaDiscovery.from_sample(
            [sample],
            overrides=overrides,
            stored=True,
            text_analyzer=_analyzer(),
            keyword_options=_KEYWORD_OPTIONS,
        )
        return {name: schema[name] for name in schema.names()}
    except TypeError:  # whoosh-ng ≤ 5.4 : ni options de champ ni ``overrides``
        pass
    except Exception as exc:
        logger.debug("whoosh-memory: SchemaDiscovery a échoué (%s), schéma direct", exc)
        return None
    try:
        schema = SchemaDiscovery.from_sample([sample])
        found = {name: _finish(schema[name]) for name in schema.names()}
        found.update(overrides)
        return found
    except Exception as exc:
        logger.debug("whoosh-memory: SchemaDiscovery a échoué (%s), schéma direct", exc)
        return None


def dynamic_fields(fields: list[PhotoField]) -> dict[str, Any]:
    """Champs whoosh ``f_<nom>`` d'un schéma utilisateur (``embedding`` : aucun pour l'instant,
    la recherche vectorielle n'est pas encore branchée)."""
    fields = filled_fields(fields)
    if not fields:
        return {}
    dynamic = _discovered_fields(fields)
    if dynamic is None:
        dynamic = {FIELD_PREFIX + f.name: _direct_field(f) for f in fields}
    return dynamic


def build_index_schema(fields: list[PhotoField]) -> Any:
    """Schéma whoosh d'une collection de photos (champs fixes + ``f_<nom>``)."""
    from whoosh.fields import Schema

    return Schema(**_fixed_fields(), **dynamic_fields(fields))


def field_for(f: PhotoField) -> Any:
    """Champ whoosh d'un champ ajouté après coup (``writer.add_field``) ; ``None`` pour un champ
    sans colonne (``embedding``)."""
    return dynamic_fields([f]).get(FIELD_PREFIX + f.name)


def add_missing_fields(ix: Any, fields: list[PhotoField]) -> bool:
    """Ajoute à l'index les colonnes ``f_<nom>`` absentes ; vrai si l'index a changé."""
    missing = {k: v for k, v in dynamic_fields(fields).items() if k not in ix.schema}
    if not missing:
        return False
    writer = ix.writer(timeout=_LOCK_TIMEOUT, delay=0.1)
    try:
        for key, field in missing.items():
            writer.add_field(key, field)
        writer.commit()
    except Exception:
        writer.cancel()
        raise
    return True


def field_values(fields: list[PhotoField], values: dict[str, Any]) -> dict[str, Any]:
    """Valeurs typées → colonnes ``f_<nom>`` d'un document whoosh (vides omises)."""
    doc: dict[str, Any] = {}
    for f in filled_fields(fields):
        value = values.get(f.name)
        key = FIELD_PREFIX + f.name
        if f.type == "keywords":
            if value:
                doc[key] = ",".join(value)
        elif f.type == "number":
            if isinstance(value, (int, float)):
                doc[key] = float(value)
        elif value:
            doc[key] = str(value)
    return doc


def stored_values(fields: list[PhotoField], stored: dict[str, Any]) -> dict[str, Any]:
    """Colonnes ``f_<nom>`` d'un résultat → valeurs typées."""
    values: dict[str, Any] = {}
    for f in filled_fields(fields):
        raw = stored.get(FIELD_PREFIX + f.name)
        if f.type == "keywords":
            values[f.name] = [t for t in (raw or "").split(",") if t]
        elif raw is None:
            values[f.name] = None if f.type == "number" else ""
        else:
            values[f.name] = raw
    return values


def fields_from_entry(entry: dict[str, Any]) -> list[PhotoField]:
    return [
        PhotoField(
            name=d["name"], type=d["type"], description=d.get("description", ""),
            values=list(d.get("values") or []), source=list(d.get("source") or []),
            required=bool(d.get("required")),
        )
        for d in entry.get("fields") or []
    ]


def photo_document(
    path: str, sha: str, mtime: int, values: dict[str, Any], fields: list[PhotoField],
    described_by: str,
) -> dict[str, Any]:
    doc: dict[str, Any] = {
        "doc_id": "photo:" + hashlib.sha256(path.encode()).hexdigest()[:16],
        "path": path,
        "filename": Path(path).name,
        "sha256": sha,
        "mtime": int(mtime),
        "kind": "photo",
        "described_by": described_by,
    }
    parts = [Path(path).stem.replace("_", " ").replace("-", " ")]
    doc.update(field_values(fields, values))
    for f in filled_fields(fields):
        value = values.get(f.name)
        if f.type == "keywords" and value:
            parts.append(" ".join(value))
        elif f.type in ("text", "choice") and value:
            parts.append(str(value))
    doc["content"] = "\n".join(p for p in parts if p)
    return doc


def _sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def _read_json(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_json(path: Path, data: dict[str, Any]) -> None:
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


Describer = Callable[[str, list[PhotoField]], tuple[Any, str]]


def description_hash(fields: list[PhotoField], variant: str = "") -> str:
    """Empreinte des descriptions : schéma, plus consigne (``variant``) si elle est donnée."""
    shash = schema_hash(fields)
    if variant.strip():
        shash += ":" + hashlib.sha256(variant.encode("utf-8")).hexdigest()[:8]
    return shash


def quality(folder: Path, fields: list[PhotoField], variant: str = "") -> dict[str, Any]:
    """Rapport de qualité d'une collection de photos (SPEC v0.17, phase E) : fiches valides,
    corrigées (valeur hors liste remplacée par « indéterminé »), écartées et à réessayer ; valeurs
    inconnues les plus fréquentes par champ ; photos décrites avec un ancien schéma ou une ancienne
    consigne (dérive : à redécrire au prochain passage)."""
    shash = description_hash(fields, variant)
    manifest = _read_json(folder / "manifest.json")
    cache = _read_json(folder / "descriptions.json")
    failures = {p: v for p, v in _read_json(folder / FAILURES_FILE).items()
                if isinstance(v, dict) and os.path.exists(p)}
    valid = corrected = 0
    unknown: dict[str, dict[str, int]] = {}
    drift: list[str] = []
    for path, entry in manifest.items():
        if not isinstance(entry, dict):
            continue
        if entry.get("schema") != shash:
            drift.append(path)
            continue
        desc = cache.get(str(entry.get("sha") or ""))
        corrections = (desc or {}).get("corrections") or [] if isinstance(desc, dict) else []
        if corrections:
            corrected += 1
            for c in corrections:
                counts = unknown.setdefault(str(c.get("field")), {})
                value = str(c.get("value"))
                counts[value] = counts.get(value, 0) + 1
        else:
            valid += 1
    top = {f: dict(sorted(v.items(), key=lambda kv: kv[1], reverse=True)[:10])
           for f, v in unknown.items()}
    rejected = sorted(p for p, v in failures.items()
                      if v.get("kind") == "rejected" and v.get("schema") == shash)
    return {
        "valid": valid, "corrected": corrected, "rejected": len(rejected),
        "retrying": sum(1 for v in failures.values() if v.get("kind") != "rejected"
                        or v.get("schema") != shash),
        "unknown_values": top, "drift": len(drift), "drift_sample": sorted(drift)[:10],
        "max_tries": MAX_TRIES,
    }


def scan_photos(
    ix: Any,
    folder: Path,
    files: Iterable[tuple[str, list[int]]],
    fields: list[PhotoField],
    describe: Optional[Describer],
    *,
    limit: int = 200,
    full: bool = False,
    variant: str = "",
    progress: Any = None,
    enforce_required: bool = True,
) -> dict[str, Any]:
    """Indexe les photos ; ``describe(path, fields) -> (réponse brute, modèle)``.

    ``describe`` à ``None`` (aucun backend vision) : seules les descriptions en cache sont
    indexées, le reste est compté ``pending``. ``variant`` (consigne de la collection) entre dans
    l'empreinte des descriptions : la changer relance les descriptions.

    Contrat du schéma (SPEC v0.17, phase E) : une valeur hors liste devient « indéterminé »
    (``corrected``) ; une réponse inexploitable, ou sans un champ obligatoire
    (``enforce_required``, faux pour une consigne « seule » en texte libre), n'est pas indexée et
    repasse en file au passage suivant, :data:`MAX_TRIES` fois au plus (``rejected`` ensuite,
    jusqu'à un changement de schéma ou de consigne, ou « Redécrire »).
    """
    shash = description_hash(fields, variant)
    manifest_path = folder / "manifest.json"
    cache_path = folder / "descriptions.json"
    failures_path = folder / FAILURES_FILE
    manifest = {} if full else _read_json(manifest_path)
    cache = _read_json(cache_path)
    current = dict(files)
    failures = {} if full else {
        p: v for p, v in _read_json(failures_path).items() if p in current}
    removed = [p for p in manifest if p not in current]
    rejected = {p for p, v in failures.items() if isinstance(v, dict)
                and v.get("kind") == "rejected" and v.get("schema") == shash}
    todo = [
        p for p, stamp in current.items()
        if p not in rejected and (
            not isinstance(manifest.get(p), dict)
            or manifest[p].get("stamp") != stamp
            or manifest[p].get("schema") != shash)
    ]
    stats = {
        "files": len(current), "indexed": 0, "described": 0, "cached": 0, "errors": 0,
        "removed": 0, "pending": 0, "corrected": 0, "rejected": 0, "warnings": [],
    }
    start = time.time()
    if not (todo or removed or full):
        stats["seconds"] = 0.0
        return stats

    calls = 0
    writer = None
    if progress is not None:
        progress.start(len(todo), unit="photos")

    def open_writer():
        return ix.writer(timeout=_LOCK_TIMEOUT, delay=0.1)

    def checkpoint() -> None:
        nonlocal writer
        if writer is not None:
            writer.commit()
            writer = None
        _write_json(manifest_path, manifest)
        _write_json(cache_path, cache)
        _write_json(failures_path, failures)

    try:
        writer = open_writer()
        if full:
            from whoosh.query import Term

            writer.delete_by_query(Term("kind", "photo"))
        for path in removed:
            writer.delete_by_term("path", path)
            manifest.pop(path, None)
            failures.pop(path, None)
            stats["removed"] += 1
        pending_since_commit = 0
        for path in todo:
            if progress is not None:
                progress.step(current=Path(path).name)
            stamp = current[path]
            previous = manifest.get(path) if isinstance(manifest.get(path), dict) else {}
            try:
                if previous.get("stamp") == stamp and previous.get("sha"):
                    sha = str(previous["sha"])
                else:
                    sha = _sha256(path)
            except OSError as exc:
                stats["errors"] += 1
                failures[path] = {"error": f"lecture impossible : {exc}", "at": int(time.time())}
                continue
            cached = cache.get(sha)
            if isinstance(cached, dict) and cached.get("schema") == shash:
                values, model = cached.get("values") or {}, str(cached.get("model") or "")
                stats["cached"] += 1
            else:
                if describe is None or calls >= limit:
                    stats["pending"] += 1
                    continue
                calls += 1
                try:
                    raw, model = describe(path, fields)
                except Exception as exc:  # erreur réseau / modèle : on réessaiera au prochain scan
                    stats["errors"] += 1
                    failures[path] = {"error": str(exc)[:500], "at": int(time.time())}
                    if len(stats["warnings"]) < 5:
                        stats["warnings"].append(f"{Path(path).name} : {exc}")
                    continue
                result = validate_photo(raw, fields)
                values, problems = result.values, result.errors
                if result.invalid or (enforce_required and result.missing):
                    previous_fail = failures.get(path) if isinstance(failures.get(path), dict) \
                        else {}
                    tries = int(previous_fail.get("tries") or 0) + 1 \
                        if previous_fail.get("schema") == shash else 1
                    reason = ("réponse inexploitable" if result.invalid else
                              "obligatoire(s) vide(s) : " + ", ".join(result.missing))
                    failures[path] = {
                        "error": reason, "at": int(time.time()), "tries": tries,
                        "kind": "rejected" if tries >= MAX_TRIES else "retry",
                        "schema": shash, "raw": _raw_text(raw)[:1000], "model": model,
                    }
                    stats["rejected" if tries >= MAX_TRIES else "errors"] += 1
                    if len(stats["warnings"]) < 5:
                        stats["warnings"].append(f"{Path(path).name} : {reason} (essai {tries}"
                                                 f"/{MAX_TRIES})")
                    continue
                if problems and len(stats["warnings"]) < 5:
                    stats["warnings"].append(f"{Path(path).name} : {'; '.join(problems)}")
                cache[sha] = {"schema": shash, "values": values, "model": model,
                              "at": int(time.time()), "raw": _raw_text(raw),
                              "problems": problems[:10], "corrections": result.corrections}
                stats["described"] += 1
                if result.corrections:
                    stats["corrected"] += 1
            if writer is None:
                writer = open_writer()
            writer.update_document(
                **photo_document(path, sha, stamp[0] // 1_000_000_000, values, fields, model)
            )
            manifest[path] = {"stamp": stamp, "sha": sha, "schema": shash}
            failures.pop(path, None)
            stats["indexed"] += 1
            pending_since_commit += 1
            if pending_since_commit >= _COMMIT_EVERY:
                checkpoint()
                pending_since_commit = 0
        checkpoint()
    except Exception:
        if writer is not None:
            writer.cancel()
        _write_json(cache_path, cache)  # les descriptions payées ne sont pas perdues
        _write_json(failures_path, failures)
        if progress is not None:
            progress.fail("interrompu par une erreur")
        raise
    stats["seconds"] = round(time.time() - start, 2)
    if not stats["warnings"]:
        stats.pop("warnings")
    if progress is not None:
        progress.finish({k: v for k, v in stats.items() if k != "warnings"})
    return stats


#: Photos dont la description a échoué au dernier passage : ``{chemin: {"error", "at"}}``.
FAILURES_FILE = "failures.json"
#: Essais d'une photo dont la réponse ne respecte pas le contrat, avant de l'écarter.
MAX_TRIES = 3
_RAW_MAX = 4000


def _raw_text(raw: Any) -> str:
    """Réponse brute du modèle, gardée (tronquée) pour l'aperçu de la collection."""
    if isinstance(raw, str):
        text = raw
    else:
        try:
            text = json.dumps(raw, ensure_ascii=False)
        except (TypeError, ValueError):
            text = str(raw)
    return text[:_RAW_MAX]


def description_of(folder: Path, sha: str) -> dict[str, Any]:
    """Description en cache d'une photo (valeurs, modèle, réponse brute, problèmes relevés)."""
    entry = _read_json(folder / "descriptions.json").get(sha)
    return entry if isinstance(entry, dict) else {}


def failures_of(folder: Path) -> dict[str, Any]:
    return _read_json(folder / FAILURES_FILE)


def forget_photo(folder: Path, path: str) -> bool:
    """Oublie la description d'une photo : le prochain passage la redécrit. Vrai si elle était
    connue."""
    manifest_path, cache_path = folder / "manifest.json", folder / "descriptions.json"
    manifest, cache = _read_json(manifest_path), _read_json(cache_path)
    failures = _read_json(folder / FAILURES_FILE)
    if failures.pop(path, None) is not None:  # écartée ou en échec : nouvel essai
        _write_json(folder / FAILURES_FILE, failures)
        if path not in manifest:
            return True
    entry = manifest.pop(path, None)
    if not isinstance(entry, dict):
        return False
    sha = entry.get("sha")
    if sha:
        cache.pop(str(sha), None)
    _write_json(manifest_path, manifest)
    _write_json(cache_path, cache)
    return True


def default_extensions(media: str = "images") -> list[str]:
    return sorted(VIDEO_EXTENSIONS if media == "videos" else PHOTO_EXTENSIONS)
