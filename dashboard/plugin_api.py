"""Routes de l'onglet « Whoosh Memory » du dashboard Hermes.

Montées sous ``/api/plugins/whoosh-memory/`` :

- ``GET /browse?path=`` : parcours des dossiers du serveur, limité aux racines autorisées
  (``HERMES_HOME`` + ``collections_allowed_roots``), avec le nombre d'images de chaque dossier ;
- ``GET /thumb?path=`` : une image (aperçu), sous les mêmes racines ; ``GET /thumb.json`` : la
  même en ``data:`` URL réduite, pour ``ctx.rest`` ;
- ``GET /status`` : taille des index (mémoire, skills, veille), avancement des indexations, état
  du plugin codemode ; ``POST /codemode/connect`` lui ajoute les outils whoosh-memory ;
- ``GET/POST /collections``, ``PATCH/DELETE /collections/{nom}``,
  ``POST /collections/{nom}/index`` ;
- ``GET/PUT /settings`` : réglages des collections, des photos et du modèle de vision (hors de la
  page Mémoire de Hermes) ; les secrets vont dans le ``.env`` du profil par ``hermes_cli.config``
  et ne sont jamais renvoyés (seulement « défini / non défini »).

Le dashboard est réservé à l'administrateur (même authentification que le reste du dashboard).
Le profil servi est celui de la requête (``get_hermes_home()``, rattaché à la requête par le
gateway) ; les indexations en arrière-plan reçoivent une copie de ce contexte. Les routes bloquantes
sont des ``def`` : FastAPI les exécute hors de la boucle d'évènements.

Ces routes servent l'onglet de l'ancien dashboard (``dist/index.js``) et la page du Webapp et de
Hermes Desktop (``desktop/plugin.js``, par ``ctx.rest``).
"""

from __future__ import annotations

import contextvars
import importlib
import importlib.util
import json
import logging
import os
import re
import sys
import threading
import time
from pathlib import Path
from typing import Any, Optional

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from fastapi.responses import FileResponse

logger = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parents[1]
_PKG = "whoosh_memory_dashboard"


def _engine():
    """Charge le sous-package ``whoosh_memory`` du plugin (ce fichier est importé seul)."""
    mod = sys.modules.get(_PKG)
    if mod is None:
        spec = importlib.util.spec_from_file_location(
            _PKG, ROOT / "whoosh_memory" / "__init__.py",
            submodule_search_locations=[str(ROOT / "whoosh_memory")],
        )
        assert spec is not None and spec.loader is not None
        mod = importlib.util.module_from_spec(spec)
        sys.modules[_PKG] = mod
        try:
            spec.loader.exec_module(mod)
        except Exception:
            sys.modules.pop(_PKG, None)
            raise
    return (
        importlib.import_module(f"{_PKG}.collections"),
        importlib.import_module(f"{_PKG}.config"),
        importlib.import_module(f"{_PKG}.photo_jobs"),
        importlib.import_module(f"{_PKG}.photo_index"),
    )


def _progress_mod():
    _engine()
    return importlib.import_module(f"{_PKG}.progress")


def _i18n():
    _engine()
    return importlib.import_module(f"{_PKG}.i18n")


#: Langue de la requête (paramètre ``lang`` envoyé par la page) : libellés et messages.
_LANG: contextvars.ContextVar[str] = contextvars.ContextVar("whoosh_memory_lang", default="fr")


async def _request_lang(lang: str = Query("")) -> None:
    # Dépendance asynchrone : elle s'exécute dans le contexte de la requête, que les routes
    # ``def`` (lancées dans un thread avec une copie de ce contexte) voient ensuite.
    _LANG.set(lang or _i18n().hermes_language(_home()))


def _t(message: str) -> str:
    """Message traduit dans la langue de la requête."""
    return _i18n().tr_message(message, _LANG.get())


def _http(status_code: int, message: str) -> HTTPException:
    return HTTPException(status_code, _t(message))


def _provider():
    _engine()
    module = importlib.import_module(f"{_PKG}.provider")
    provider = module.WhooshMemoryProvider()
    provider._hermes_home = _home()  # choix dynamiques (serveurs MCP déclarés dans Hermes)
    return provider


def _secret_is_set(env_var: str) -> bool:
    _engine()
    return bool(importlib.import_module(f"{_PKG}.hermes_config").secret(env_var))


def _coerce(field: dict[str, Any], value: Any) -> Any:
    key, kind = field["key"], field.get("type") or "string"
    try:
        if kind == "boolean":
            return value if isinstance(value, bool) else str(value).strip().lower() in (
                "1", "true", "oui", "yes", "on")
        if kind in ("integer", "number"):
            number = int(value) if kind == "integer" else float(value)
            low, high = field.get("minimum"), field.get("maximum")
            if (low is not None and number < low) or (high is not None and number > high):
                raise _http(400, f"{key} : hors des bornes [{low}, {high}]")
            return number
    except (TypeError, ValueError) as exc:
        raise _http(400, f"{key} : valeur invalide {value!r}") from exc
    text = "" if value is None else str(value)
    choices = field.get("choices")
    if choices and text not in [str(c) for c in choices]:
        raise _http(400, f"{key} : valeur hors liste ({', '.join(map(str, choices))})")
    return text


def _code_tools():
    _engine()
    return importlib.import_module(f"{_PKG}.code_tools")


def _codemode_status() -> dict[str, Any]:
    try:
        return _code_tools().codemode_status(home=_home())
    except Exception as exc:
        return {"enabled": False, "installed": False, "error": str(exc)}


def _data_dir() -> Path:
    return _home() / "whoosh-memory"


def _doc_count(index_dir: Path) -> Optional[int]:
    try:
        from whoosh.index import exists_in, open_dir

        if not exists_in(str(index_dir)):
            return None
        ix = open_dir(str(index_dir))
        try:
            return int(ix.doc_count())
        finally:
            ix.close()
    except Exception:
        return None


def _home() -> Path:
    override = os.environ.get("WHOOSH_MEMORY_DASHBOARD_HOME")  # tests
    if override:
        return Path(override)
    from hermes_constants import get_hermes_home

    return Path(get_hermes_home())


def _config() -> dict[str, Any]:
    _c, config_mod, _j, _i = _engine()
    return config_mod.load_config(_home() / "whoosh-memory" / "config.json")


def _roots(config: dict[str, Any]) -> list[Path]:
    extra = config.get("collections_allowed_roots") or ""
    if isinstance(extra, str):
        extra = [p for p in extra.replace(";", ",").split(",")]
    roots = [_home(), *[Path(str(p).strip()).expanduser() for p in extra if str(p).strip()]]
    out: list[Path] = []
    for r in roots:
        real = Path(os.path.realpath(r))
        if real not in out and real.is_dir():
            out.append(real)
    return out


def _collections():
    collections_mod, _cfg, _j, _i = _engine()
    config = _config()
    return collections_mod.Collections(
        _home() / "whoosh-memory" / "collections",
        allowed_roots=_roots(config),
        max_file_mb=float(config.get("collections_max_file_mb", 20)),
        max_files=int(config.get("collections_max_files", 20000)),
        redact_secrets=bool(config.get("redact_secrets", True)),
    ), config


def _inside(path: Path, roots: list[Path]) -> bool:
    return any(path == r or r in path.parents for r in roots)


def _resolve(raw: str, roots: list[Path]) -> Path:
    path = Path(os.path.realpath(os.path.expanduser(raw.strip())))
    if not _inside(path, roots):
        raise _http(403, "chemin hors des racines autorisées (réglage collections_allowed_roots)")
    return path


router = APIRouter(dependencies=[Depends(_request_lang)])

_MAX_ENTRIES = 5000
_jobs: dict[str, threading.Thread] = {}
_jobs_lock = threading.Lock()


@router.get("/browse")
def browse(path: str = Query(default="")) -> dict[str, Any]:
    _c, _cfg, _j, photo_index = _engine()
    roots = _roots(_config())
    if not path:
        return {"path": "", "parent": None, "roots": [str(r) for r in roots], "dirs": [
            {"name": str(r), "path": str(r)} for r in roots
        ], "images": 0, "videos": 0, "sample": []}
    folder = _resolve(path, roots)
    if not folder.is_dir():
        raise _http(404, "dossier introuvable")
    exts = set(photo_index.PHOTO_EXTENSIONS)
    video_exts = set(photo_index.VIDEO_EXTENSIONS) - exts
    dirs: list[dict[str, Any]] = []
    images: list[str] = []
    videos = 0
    try:
        entries = sorted(os.scandir(folder), key=lambda e: e.name.lower())
    except OSError as exc:
        raise _http(403, f"lecture impossible : {exc}") from exc
    for entry in entries[:_MAX_ENTRIES]:
        if entry.name.startswith("."):
            continue
        try:
            if entry.is_dir(follow_symlinks=True):
                real = Path(os.path.realpath(entry.path))
                if _inside(real, roots):
                    dirs.append({"name": entry.name, "path": str(real)})
            elif Path(entry.name).suffix.lower() in exts:
                images.append(entry.name)
            elif Path(entry.name).suffix.lower() in video_exts:
                videos += 1
        except OSError:
            continue
    parent = folder.parent if folder not in roots and _inside(folder.parent, roots) else None
    return {
        "path": str(folder),
        "parent": str(parent) if parent else "",
        "roots": [str(r) for r in roots],
        "dirs": dirs,
        "images": len(images),
        "videos": videos,
        "sample": images[:12],
    }


@router.get("/status")
def status() -> dict[str, Any]:
    _maybe_scan_skills()
    data = _data_dir()
    jobs = _progress_mod().read_all(data)
    for job in jobs:
        key = f"{_home()}:{job.get('job', '').removeprefix('collection-')}"
        if job.get("state") == "stale" and key in _jobs and _jobs[key].is_alive():
            job["state"] = "running"
    return {
        "indexes": {
            "memory": _doc_count(data / "index"),
            "skills": _doc_count(data / "skills"),
            "veille": _veille_count(),
        },
        "jobs": jobs,
        "codemode": _localized_codemode(_codemode_status()),
        "memory": _memory_detail(),
        "dependencies": _dependencies(),
        "versions": _versions(),
        "vectors": _vectors_status(),
        "facts": _facts_status(),
    }


def _facts_status() -> dict[str, Any]:
    """Faits tirés des conversations : réglage et compteurs de ``facts.db``."""
    enabled = bool(_config().get("facts_extraction", False))
    path = _data_dir() / "facts.db"
    if not enabled and not path.exists():
        return {"enabled": False}
    try:
        facts = importlib.import_module(f"{_PKG}.facts")
        store = facts.FactStore(path) if path.exists() else None
        stats = store.stats() if store is not None else {}
        review = sum(1 for f in store.active(limit=5000) if f.get("review")) if store else 0
        last = int(store.get_state("last_consolidation", "0") or 0) if store else 0
        summaries = len(store.summaries()) if store else 0
        graph = {}
        if store is not None and _config().get("entities_extraction", False):
            graph = importlib.import_module(f"{_PKG}.entities").EntityStore(path).stats()
    except Exception as exc:
        return {"enabled": enabled, "error": str(exc)}
    return {"enabled": enabled, "active": stats.get("active", 0),
            "superseded": stats.get("superseded", 0), "retracted": stats.get("retracted", 0),
            "sessions": stats.get("sessions", 0), "to_review": review, "summaries": summaries,
            "last_consolidation": last, "entities": graph.get("entities"),
            "relations": graph.get("relations")}


def _vectors_status() -> dict[str, Any]:
    """Recherche par le sens : réglage et avancement du calcul des vecteurs (fichier
    ``vectors.json`` écrit par l'agent)."""
    config = _config()
    provider = str(config.get("embedding_provider", "none") or "none").lower()
    out: dict[str, Any] = {"enabled": provider not in ("", "none", "off", "false"),
                           "provider": provider, "model": str(config.get("embedding_model", ""))}
    if not out["enabled"]:
        return out
    try:
        state = json.loads((_data_dir() / "vectors.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        state = {}
    expected = f"{provider}:{out['model']}:{int(config.get('embedding_dim', 384) or 384)}"
    current = str(state.get("key", "")) == expected
    out.update({
        "done": int(state.get("done", 0) or 0) if current else 0,
        "total": int(state.get("total", 0) or 0),
        "ready": bool(state.get("ready")) and current,
        "error": _t(str(state.get("error", ""))) if state.get("error") else "",
    })
    return out


def _versions() -> dict[str, Any]:
    """Version du plugin chargée par ce processus et version des fichiers installés : si elles
    diffèrent, le plugin a été mis à jour sans redémarrer Hermes."""
    _engine()
    loaded = str(getattr(sys.modules.get(_PKG), "__version__", "") or "")
    on_disk = ""
    try:
        manifest = (Path(__file__).resolve().parent.parent / "plugin.yaml").read_text("utf-8")
        match = re.search(r'^version:\s*["\']?([^"\'\s]+)', manifest, re.M)
        on_disk = match.group(1) if match else ""
    except OSError:
        pass
    deps = importlib.import_module(f"{_PKG}.deps")
    return {
        "plugin": loaded,
        "installed": on_disk or loaded,
        "restart_needed": bool(loaded and on_disk and loaded != on_disk),
        "whoosh_ng": deps._version("whoosh-ng"),
    }


def _dependencies() -> dict[str, Any]:
    """whoosh-ng présent dans l'environnement Python de Hermes, sinon marche à suivre."""
    _engine()
    return importlib.import_module(f"{_PKG}.deps").dependency_status(_LANG.get())


def _builtin_memory():
    _engine()
    return importlib.import_module(f"{_PKG}.builtin_memory")


def _memory_detail() -> Optional[dict[str, Any]]:
    """Index ``memory`` détaillé et état de MEMORY.md / USER.md (taille, plafonds de Hermes)."""
    try:
        module = _builtin_memory()
        config = _config()
        return {
            "index": module.index_breakdown(_data_dir() / "index"),
            "files": module.file_usage(_home()),
            "archive": bool(config.get("memory_archive", True)),
            "sync": bool(config.get("builtin_memory_sync", True)),
        }
    except Exception as exc:
        logger.debug("whoosh-memory: détail de la mémoire indisponible: %s", exc)
        return None


@router.post("/memory/sync")
def sync_builtin_memory() -> dict[str, Any]:
    """Aligne l'index sur MEMORY.md / USER.md (entrées manquantes ajoutées, disparues archivées)."""
    module = _builtin_memory()
    index_dir = _data_dir() / "index"
    index_dir.mkdir(parents=True, exist_ok=True)
    meta = {"scope": "global", "created_at": int(time.time())}
    try:
        result = module.sync(_home(), index_dir, meta,
                             archive=bool(_config().get("memory_archive", True)))
    except Exception as exc:  # index tenu par l'agent (verrou) : réessayer plus tard
        raise _error(exc) from exc
    return result


def _profile_name() -> str:
    """Profil dont la page lit et enregistre les réglages (celui de l'agent sélectionné)."""
    try:
        from hermes_constants import profile_name_for_home

        name = profile_name_for_home(_home())
        if name:
            return str(name)
    except Exception:  # Hermes trop ancien ou absent (tests)
        pass
    return _home().name


def _veille_count() -> Optional[int]:
    """Fiches de toutes les collections de veille (la veille n'est plus un index à part)."""
    try:
        colls, _cfg = _collections()
        counts = [_doc_count(colls.base_dir / n) for n in colls.names()
                  if colls.get(n).get("kind") == "veille"]
    except Exception:
        return None
    counts = [c for c in counts if c is not None]
    return sum(counts) if counts else None


def _localized_codemode(status: dict[str, Any]) -> dict[str, Any]:
    if status.get("hint"):
        status = {**status, "hint": _t(status["hint"])}
    return status


# -- index des skills ---------------------------------------------------------------
# L'agent met l'index des skills à jour au début d'une conversation et avant ses recherches.
# La page le fait aussi : à l'ouverture (au plus une fois par minute, rien d'écrit si rien n'a
# changé) et avec le bouton « Mettre à jour les skills » (avancement toujours affiché).

_SKILLS_RECHECK = 60.0
_skills_checked: dict[str, float] = {}


def _skills_index():
    _engine()
    module = importlib.import_module(f"{_PKG}.skills_index")
    config = _config()
    home = _home()
    return module.SkillsIndex(
        _data_dir() / "skills",
        module.default_skills_dirs(home),
        disabled=module.default_disabled_skills,
        max_file_kb=int(config.get("skills_max_file_kb", 256)),
    )


def _start_skills_scan(*, full: bool, announce: bool) -> bool:
    """Lance le scan des skills en arrière-plan ; ``False`` s'il tourne déjà ou est désactivé."""
    if not _config().get("skills_index", True):
        return False
    key = f"{_home()}:skills"
    progress = _progress_mod().Progress(_data_dir(), "skills", "Index des skills")

    def run() -> None:
        try:
            stats = _skills_index().scan(full=full, progress=progress)
            if announce and progress.state.get("state") == "idle":
                progress.start(0, unit="skills")  # rien n'avait changé : le dire quand même
                progress.finish(stats)
        except Exception as exc:  # index tenu par l'agent, whoosh-ng absent…
            deps = importlib.import_module(f"{_PKG}.deps")
            message = (deps.missing_message(lang=_LANG.get()) if deps.is_missing_whoosh(exc)
                       else str(exc))
            logger.info("whoosh-memory: index des skills non mis à jour depuis la page: %s", exc)
            if announce:
                progress.fail(message)

    with _jobs_lock:
        job = _jobs.get(key)
        if job is not None and job.is_alive():
            return False
        _skills_checked[key] = time.monotonic()
        job = threading.Thread(target=contextvars.copy_context().run, args=(run,),
                               name="whoosh-memory-dash-skills", daemon=True)
        _jobs[key] = job
        job.start()
    return True


def _maybe_scan_skills() -> None:
    """À l'ouverture de la page : index absent, ou vérifié il y a plus d'une minute."""
    key = f"{_home()}:skills"
    missing = _doc_count(_data_dir() / "skills") is None
    if missing or time.monotonic() - _skills_checked.get(key, 0.0) > _SKILLS_RECHECK:
        try:
            _start_skills_scan(full=False, announce=missing)
        except Exception as exc:
            logger.debug("whoosh-memory: scan des skills non lancé: %s", exc)


@router.post("/skills/index")
def index_skills(body: dict = Body(default={})) -> dict[str, Any]:
    """Met l'index des skills à jour (``{"full": true}`` : tout reconstruire)."""
    if not _config().get("skills_index", True):
        raise _http(400, "l'index des skills est désactivé (réglage skills_index)")
    started = _start_skills_scan(full=bool(body.get("full")), announce=True)
    return {"queued": started, "running": not started}


@router.post("/codemode/connect")
def codemode_connect() -> dict[str, Any]:
    """Ajoute les outils whoosh-memory à ``extra_tools`` de codemode (s'il est activé)."""
    status = _codemode_status()
    if not status.get("enabled"):
        raise _http(400, status.get("hint") or "codemode n'est pas activé")
    if status.get("restart_required"):
        raise _http(409, status.get("hint") or "redémarrer Hermes")
    result = _code_tools().connect_codemode(status)
    if result.get("error"):
        raise _http(400, result.get("hint") or result["error"])
    return result


@router.get("/settings")
def get_settings(view: str = Query("")) -> dict[str, Any]:
    """Réglages et valeurs. ``view=all`` : tous les réglages, rangés pour les onglets Réglages et
    Vision de la page ; sinon les sections de la page de réglages du plugin (vision, collections,
    affichage)."""
    provider = _provider()
    sections = (provider.grouped_settings_schema(_LANG.get()) if view == "all"
                else provider.tab_settings_schema(_LANG.get()))
    config = _config()
    values: dict[str, Any] = {}
    secrets: dict[str, bool] = {}
    for section in sections:
        for field in section["fields"]:
            if field.get("secret"):
                secrets[field["key"]] = _secret_is_set(field.get("env_var") or "")
            else:
                values[field["key"]] = config.get(field["key"], field.get("default"))
    return {"sections": sections, "values": values, "secrets": secrets,
            "profile": _profile_name()}


@router.put("/settings")
def put_settings(body: dict = Body(...)) -> dict[str, Any]:
    """Enregistre des réglages (tous les réglages du plugin).

    Corps : ``{"values": {clé: valeur}, "secrets": {clé: valeur}, "clear_secrets": [clé]}``.
    """
    provider = _provider()
    fields = {f["key"]: f for s in provider.grouped_settings_schema() for f in s["fields"]}
    values = body.get("values") or {}
    secrets = body.get("secrets") or {}
    clear = body.get("clear_secrets") or []
    if not isinstance(values, dict) or not isinstance(secrets, dict) or not isinstance(clear, list):
        raise _http(400, "values et secrets sont des objets, clear_secrets une liste")
    unknown = sorted((set(values) | set(secrets) | set(clear)) - set(fields))
    if unknown:
        raise _http(400, f"réglage(s) inconnu(s) : {', '.join(unknown)}")
    plain = {}
    for key, value in values.items():
        if fields[key].get("secret"):
            raise _http(400, f"{key} est un secret : le passer dans secrets")
        plain[key] = _coerce(fields[key], value)
    if plain:
        provider.save_config(plain, str(_home()))
    changed_secrets = []
    if secrets or clear:
        from hermes_cli import config as hermes_config  # API publique : écrit le .env du profil

        for key, value in secrets.items():
            field = fields[key]
            if not field.get("secret") or not field.get("env_var"):
                raise _http(400, f"{key} n'est pas un secret")
            if str(value).strip():
                hermes_config.save_env_value(field["env_var"], str(value).strip())
                changed_secrets.append(key)
        for key in clear:
            field = fields[key]
            if field.get("secret") and field.get("env_var"):
                hermes_config.remove_env_value(field["env_var"])
                changed_secrets.append(key)
    return {"saved": sorted(plain), "secrets": changed_secrets,
            "note": _t("Appliqué aux scans lancés depuis l'onglet ; l'agent les prend à sa "
                       "prochaine session.")}


def _thumb_file(path: str) -> Path:
    _c, _cfg, _j, photo_index = _engine()
    file = _resolve(path, _roots(_config()))
    if file.suffix.lower() not in photo_index.PHOTO_EXTENSIONS or not file.is_file():
        raise _http(404, "image introuvable")
    if sys.modules[f"{_PKG}.collections"].hermes_read_block(str(file)):
        raise _http(403, "image protégée par Hermes")
    return file


@router.get("/thumb")
def thumb(path: str = Query(...)) -> FileResponse:
    file = _thumb_file(path)
    return FileResponse(str(file), headers={"Cache-Control": "private, max-age=300"})


_THUMB_PX = 256
_THUMB_MAX_RAW = 3 * 1024 * 1024


@router.get("/thumb.json")
def thumb_json(path: str = Query(...)) -> dict[str, Any]:
    """Aperçu en ``data:`` URL : la page Desktop / Webapp ne reçoit que du JSON (``ctx.rest``).

    Réduit à 256 px avec Pillow s'il est installé ; sinon l'image d'origine si elle fait moins de
    3 Mo, ou ``{"data_url": null}``.
    """
    import base64
    import io
    import mimetypes

    file = _thumb_file(path)
    try:
        from PIL import Image

        with Image.open(file) as img:
            img.thumbnail((_THUMB_PX, _THUMB_PX))
            out = io.BytesIO()
            img.convert("RGB").save(out, "JPEG", quality=80)
        data, mime = out.getvalue(), "image/jpeg"
    except Exception:
        if file.stat().st_size > _THUMB_MAX_RAW:
            return {"data_url": None}
        data = file.read_bytes()
        mime = mimetypes.guess_type(file.name)[0] or "image/jpeg"
    return {"data_url": f"data:{mime};base64,{base64.b64encode(data).decode('ascii')}"}


def _summary(colls: Any, name: str) -> dict[str, Any]:
    out = colls.summary(name)
    job = _jobs.get(f"{_home()}:{name}")
    out["running"] = bool(job and job.is_alive())
    return out


@router.get("/collections")
def list_collections() -> dict[str, Any]:
    colls, config = _collections()
    try:
        names = colls.names()
    except sys.modules[f"{_PKG}.collections"].CollectionError as exc:
        raise _error(exc) from exc
    return {
        "collections": [_summary(colls, n) for n in names],
        "veille_defaults": sys.modules[f"{_PKG}.collections"].VEILLE_DEFAULTS,
        "veille_fields": [
            {"name": n, "type": _t(t), "filled_by": _t(by), "description": _t(d)}
            for n, t, by, d in importlib.import_module(f"{_PKG}.veille_index").RECORD_FIELDS
        ],
        "types": [
            {**t, "base_fields": [{**f, "type": _t(f["type"]), "description": _t(f["description"])}
                                  for f in t["base_fields"]]}
            for t in importlib.import_module(f"{_PKG}.collection_types").types(_LANG.get())
        ],
        "templates": _templates().list(_LANG.get()),
        "templates_shared": bool(config.get("templates_shared", False)),
        "vision_backend": str(config.get("vision_backend") or "none"),
        "photos_batch_size": int(config.get("photos_batch_size", 200)),
    }


def _templates_mod():
    _engine()
    return importlib.import_module(f"{_PKG}.templates")


def _templates():
    """Modèles de schéma : galerie, modèles du profil, et modèles partagés si le réglage
    ``templates_shared`` est actif."""
    return _templates_mod().Templates(
        _home(), shared=bool(_config().get("templates_shared", False)))


@router.post("/templates")
def save_template(body: dict = Body(...)) -> dict[str, Any]:
    templates_mod = _templates_mod()
    try:
        return _templates().save(
            title=str(body.get("title") or ""), kind=str(body.get("kind") or ""),
            schema=body.get("schema"), description=str(body.get("description") or ""),
            prompt=str(body.get("prompt") or ""), template_id=str(body.get("id") or ""),
            created_by="dashboard", scope=str(body.get("scope") or "profile"),
        )
    except templates_mod.TemplateError as exc:
        raise _error(exc) from exc


@router.delete("/templates/{template_id}")
def delete_template(template_id: str) -> dict[str, Any]:
    templates_mod = _templates_mod()
    try:
        return _templates().delete(template_id)
    except templates_mod.TemplateError as exc:
        raise _error(exc) from exc


def _error(exc: Exception) -> HTTPException:
    return _http(400, str(exc))


@router.post("/collections")
def create_collection(body: dict = Body(...)) -> dict[str, Any]:
    colls, _config_values = _collections()
    collections_mod = sys.modules[f"{_PKG}.collections"]
    schema = body.get("schema", body.get("photo_schema"))
    kind = str(body.get("kind") or "files")
    if kind == "photos" and not schema:
        raise _http(400, "un schéma est obligatoire pour une collection de photos")
    try:
        return colls.create(
            str(body.get("name") or ""),
            description=str(body.get("description") or ""),
            paths=body.get("paths") or [],
            extensions=body.get("extensions"),
            exclude=body.get("exclude"),
            recall=bool(body.get("recall", False)),
            private=bool(body.get("private", False)),
            created_by="dashboard",
            schema=schema or None,
            prompt=str(body.get("prompt") or ""),
            prompt_mode=str(body.get("prompt_mode") or "complete"),
            kind=kind,
            settings=body.get("settings") if kind == "veille" else None,
            synonyms=body.get("synonyms"),
            query_bridge=str(body.get("query_bridge") or ""),
            media=str(body.get("media") or "images"),
            vision_tool=str(body.get("vision_tool") or ""),
        )
    except collections_mod.CollectionError as exc:
        raise _error(exc) from exc


@router.patch("/collections/{name}")
def update_collection(name: str, body: dict = Body(...)) -> dict[str, Any]:
    colls, _config_values = _collections()
    collections_mod = sys.modules[f"{_PKG}.collections"]
    try:
        return colls.update(
            name,
            description=body.get("description"),
            add_paths=body.get("add_paths") or [],
            remove_paths=body.get("remove_paths") or [],
            extensions=body.get("extensions"),
            exclude=body.get("exclude"),
            recall=body.get("recall"),
            private=body.get("private"),
            schema=body.get("schema", body.get("photo_schema")),
            prompt=body.get("prompt"),
            prompt_mode=body.get("prompt_mode"),
            settings=body.get("settings"),
            synonyms=body.get("synonyms"),
            query_bridge=body.get("query_bridge"),
            media=body.get("media"),
            vision_tool=body.get("vision_tool"),
        )
    except collections_mod.CollectionError as exc:
        raise _error(exc) from exc


@router.delete("/collections/{name}")
def drop_collection(name: str, confirm: str = Query(default="")) -> dict[str, Any]:
    if confirm != name:
        raise _http(400, "confirmation requise : confirm doit être égal au nom")
    colls, _config_values = _collections()
    collections_mod = sys.modules[f"{_PKG}.collections"]
    try:
        return colls.drop(name)
    except collections_mod.CollectionError as exc:
        raise _error(exc) from exc


def _run_scan(name: str, full: bool, limit: Optional[int]) -> dict[str, Any]:
    colls, config = _collections()
    _c, _cfg, photo_jobs, _i = _engine()
    entry = colls.get(name)
    progress = _progress_mod().Progress(_data_dir(), f"collection-{name}", f"Collection {name}")
    if entry.get("kind") != "photos":
        return colls.scan(name, full=full, progress=progress)
    describe, _notes = photo_jobs.make_describer(config, _home(), entry)
    batch = int(config.get("photos_batch_size", 200)) if limit is None else max(0, int(limit))
    return colls.scan(name, full=full, describe=describe, limit=batch, progress=progress)


@router.post("/collections/{name}/index")
def index_collection(name: str, body: dict = Body(default={})) -> dict[str, Any]:
    colls, config = _collections()
    collections_mod = sys.modules[f"{_PKG}.collections"]
    try:
        entry = colls.get(name)
    except collections_mod.CollectionError as exc:
        raise _http(404, str(exc)) from exc
    full = bool(body.get("full", False))
    limit = body.get("limit")
    notes: list[str] = []
    if entry.get("kind") == "photos":
        _c, _cfg, photo_jobs, _i = _engine()
        _describe, notes = photo_jobs.make_describer(config, _home(), entry)
    key = f"{_home()}:{name}"
    with _jobs_lock:
        job = _jobs.get(key)
        if job is not None and job.is_alive():
            return {"running": True, "hint": _t("un passage est déjà en cours")}

        def run() -> None:
            try:
                _run_scan(name, full, None if limit in (None, "") else int(limit))
            except Exception as exc:  # visible dans last_scan au prochain list
                colls_err, _cfg2 = _collections()
                colls_err._record_scan(name, {"error": str(exc)})

        # Le gateway rattache chaque requête au profil demandé par une variable de contexte
        # (dossier du profil, secrets) ; un thread ne l'hérite pas : on lui passe une copie.
        job = threading.Thread(target=contextvars.copy_context().run, args=(run,),
                               name=f"whoosh-memory-dash-{name}", daemon=True)
        _jobs[key] = job
        job.start()
    return {"queued": True, "notes": [_t(n) for n in notes]}


# -- Aperçu : contrôle du contenu indexé d'une collection --


def _collection_or_404(name: str):
    colls, config = _collections()
    collections_mod = sys.modules[f"{_PKG}.collections"]
    try:
        entry = colls.get(name)
    except collections_mod.CollectionError as exc:
        raise _http(404, str(exc)) from exc
    return colls, config, entry, collections_mod


def _mark_sensitive(out: dict[str, Any], config: dict[str, Any],
                   entry: dict[str, Any]) -> dict[str, Any]:
    """Photos : ``sensitive`` sur chaque élément selon ``photos_sensitive_rule``, et le mode
    d'affichage (``blur`` | ``hide`` | ``show``). En ``hide``, la page ne télécharge pas la
    vignette d'une image sensible."""
    mode = str(config.get("photos_sensitive_display", "blur")).strip().lower()
    out["sensitive_display"] = mode if mode in ("blur", "hide", "show") else "blur"
    if entry.get("kind") != "photos":
        return out
    schema_mod = importlib.import_module(f"{_PKG}.photo_schema")
    rule = schema_mod.parse_sensitive_rule(config.get("photos_sensitive_rule", "niveau: nsfw"))
    for item in out.get("items", []):
        item["sensitive"] = schema_mod.is_sensitive(item.get("values") or {}, rule)
    return out


@router.get("/collections/{name}/preview")
def preview_collection(
    name: str,
    offset: int = Query(0, ge=0),
    limit: int = Query(24, ge=1, le=200),
    problems: bool = Query(False),
    field: str = Query(""),
    value: Optional[str] = Query(None),
    query: str = Query(""),
) -> dict[str, Any]:
    """Éléments réellement indexés, écarts avec le schéma, répartition des valeurs, échecs."""
    colls, config, entry, collections_mod = _collection_or_404(name)
    try:
        out = colls.preview(name, offset=offset, limit=limit, problems_only=problems,
                            field=field, value=value, query=query)
        return _mark_sensitive(out, config, entry)
    except collections_mod.CollectionError as exc:
        raise _error(exc) from exc


@router.get("/collections/{name}/item")
def preview_item(name: str, path: str = Query(...)) -> dict[str, Any]:
    """Détail d'un élément : texte indexé complet, ou réponse brute du modèle (photos)."""
    colls, _config, _entry, collections_mod = _collection_or_404(name)
    try:
        return colls.preview_item(name, path)
    except collections_mod.CollectionError as exc:
        raise _http(404, str(exc)) from exc


@router.post("/collections/{name}/test")
def test_description(name: str, body: dict = Body(...)) -> dict[str, Any]:
    """Décrit une image avec la consigne et le schéma de la collection, sans rien indexer."""
    colls, config, entry, _mod = _collection_or_404(name)
    if entry.get("kind") != "photos":
        raise _http(400, "test réservé aux collections de photos")
    file = _thumb_file(str(body.get("path") or ""))
    _c, _cfg, photo_jobs, photo_index = _engine()
    describe, notes = photo_jobs.make_describer(config, _home(), entry)
    if describe is None:
        raise _http(400, notes[0] if notes else "aucun backend vision configuré")
    schema_mod = importlib.import_module(f"{_PKG}.photo_schema")
    fields = photo_index.fields_from_entry(entry)
    start = time.perf_counter()
    try:
        raw, model = describe(str(file), fields)
    except Exception as exc:
        raise _http(502, f"le modèle de vision a échoué : {exc}") from exc
    values, problems = schema_mod.validate_values(raw, fields)
    rule = schema_mod.parse_sensitive_rule(config.get("photos_sensitive_rule", "niveau: nsfw"))
    mode = str(config.get("photos_sensitive_display", "blur")).strip().lower()
    return {
        "sensitive": schema_mod.is_sensitive(values, rule),
        "sensitive_display": mode if mode in ("blur", "hide", "show") else "blur",
        "path": str(file), "model": model,
        "elapsed_ms": round((time.perf_counter() - start) * 1000),
        "raw": photo_index._raw_text(raw), "values": values,
        "model_problems": problems, "problems": schema_mod.record_problems(fields, values),
        "notes": [_t(n) for n in notes],
    }


@router.post("/collections/{name}/redescribe")
def redescribe_photo(name: str, body: dict = Body(...)) -> dict[str, Any]:
    """Oublie la description d'une photo et lance un passage qui la redécrit."""
    colls, _config, entry, collections_mod = _collection_or_404(name)
    if entry.get("kind") != "photos":
        raise _http(400, "réservé aux collections de photos")
    path = str(_thumb_file(str(body.get("path") or "")))
    try:
        known = colls.forget_photo(name, path)
    except collections_mod.CollectionError as exc:
        raise _error(exc) from exc
    out = index_collection(name, {})
    return {**out, "forgotten": known}


# -- Tester le rappel (SPEC v0.17, phase C) --


# -- Explorateur, export et import de la mémoire --


def _governance():
    _engine()
    return importlib.import_module(f"{_PKG}.governance")


def _feedback_store():
    _engine()
    return importlib.import_module(f"{_PKG}.feedback").FeedbackStore(_data_dir() / "feedback.json")


@router.get("/memory/docs")
def memory_docs(q: str = Query(""), type: str = Query(""), offset: int = Query(0, ge=0),
                limit: int = Query(50, ge=1, le=200)) -> dict[str, Any]:
    """Souvenirs de l'index mémoire (tableau de bord : admin, tout est visible)."""
    return _governance().list_docs(_data_dir(), query=q, doc_type=type, offset=offset,
                                   limit=limit, pinned=_feedback_store().pinned())


@router.post("/memory/pin")
def memory_pin(body: dict = Body(...)) -> dict[str, Any]:
    doc_id = str(body.get("id") or "").strip()
    if not doc_id:
        raise _http(400, "id est obligatoire")
    return _feedback_store().set_pinned(doc_id, bool(body.get("pinned", True)))


@router.post("/memory/forget")
def memory_forget(body: dict = Body(...)) -> dict[str, Any]:
    """Oubli complet : le souvenir, les faits qui n'avaient que lui pour source, leurs
    documents et les réglages de confiance."""
    doc_id = str(body.get("id") or "").strip()
    if not doc_id:
        raise _http(400, "id est obligatoire")
    tools = importlib.import_module(f"{_PKG}.tools")
    index_dir = str(_data_dir() / "index")
    removed = tools.whoosh_forget(index_dir, id=doc_id)
    retracted: list[str] = []
    facts_db = _data_dir() / "facts.db"
    if facts_db.exists():
        store = importlib.import_module(f"{_PKG}.facts").FactStore(facts_db)
        if doc_id.startswith("fact:"):
            store.retract(doc_id)
        else:
            retracted = store.drop_source(doc_id)
            for fact_id in retracted:
                tools.whoosh_forget(index_dir, id=fact_id)
    feedback = _feedback_store()
    for item in (doc_id, *retracted):
        feedback.forget(item)
    return {"removed": removed, "facts_retracted": retracted}


def _consolidation_store() -> Any:
    path = _data_dir() / "facts.db"
    if not path.exists():
        raise _http(404, "aucun fait enregistré")
    return importlib.import_module(f"{_PKG}.facts").FactStore(path)


def _sync_fact_index(store: Any, *, removed: list[str], refreshed: list[str],
                     summaries: list[str]) -> None:
    """Reporte dans l'index les faits et résumés qu'un rangement vient de changer."""
    tools = importlib.import_module(f"{_PKG}.tools")
    facts = importlib.import_module(f"{_PKG}.facts")
    consolidation = importlib.import_module(f"{_PKG}.consolidation")
    index_dir = str(_data_dir() / "index")
    for doc_id in [*removed, *store.pop_dropped_summaries()]:
        tools.whoosh_forget(index_dir, id=doc_id)
    for fact_id in dict.fromkeys(refreshed):
        fact = store.get(fact_id)
        if fact and fact["status"] == "active":
            doc = facts.fact_document(fact)
            tools.whoosh_add(index_dir, id=doc["id"], path=doc["path"], title=doc["title"],
                             content=doc["content"], type="fact", meta=doc["meta"])
    by_id = {x["id"]: x for x in store.summaries()}
    for sid in summaries:
        if sid in by_id:
            doc = consolidation.summary_document(by_id[sid])
            tools.whoosh_add(index_dir, id=doc["id"], path=doc["path"], title=doc["title"],
                             content=doc["content"], type="summary", meta=doc["meta"])


def _op_view(store: Any, op: dict[str, Any]) -> dict[str, Any]:
    """Une opération du plan, avec le texte des faits concernés (lisible dans la page)."""
    text = lambda i: (store.get(i) or {}).get("text", "")  # noqa: E731
    if op.get("op") == "supersede":
        return {"op": "supersede", "why": op.get("why", ""), "old": text(op["old"]),
                "new": text(op["new"])}
    if op.get("op") == "review":
        return {"op": "review", "note": op.get("note", ""),
                "facts": [text(i) for i in op.get("ids", [])]}
    return {"op": "summary", "subject": op.get("subject", ""), "text": op.get("text", "")}


@router.get("/memory/consolidation")
def memory_consolidation() -> dict[str, Any]:
    """Plan de rangement en attente (mode ``plan``) et derniers passages annulables."""
    path = _data_dir() / "facts.db"
    config = _config()
    out: dict[str, Any] = {"mode": str(config.get("consolidation_mode", "auto")),
                           "plan": [], "batches": []}
    if not path.exists():
        return out
    store = _consolidation_store()
    consolidation = importlib.import_module(f"{_PKG}.consolidation")
    plan = consolidation.pending_plan(store) or {"ops": [], "ts": 0}
    out["plan"] = [_op_view(store, op) for op in plan["ops"]]
    out["plan_ts"] = plan["ts"]
    out["batches"] = store.journal_batches()
    return out


@router.post("/memory/consolidation/apply")
def memory_consolidation_apply() -> dict[str, Any]:
    store = _consolidation_store()
    consolidation = importlib.import_module(f"{_PKG}.consolidation")
    try:
        cap = max(0, int(_config().get("consolidation_max_ops", 20) or 0))
    except (TypeError, ValueError):
        cap = 20
    report = consolidation.apply_plan(store, max_ops=cap)
    flagged = [f["id"] for f in store.active(limit=5000) if f.get("review")]
    _sync_fact_index(store, removed=report["removed"], refreshed=flagged,
                     summaries=report["summaries"])
    return report


@router.post("/memory/consolidation/discard")
def memory_consolidation_discard() -> dict[str, Any]:
    store = _consolidation_store()
    consolidation = importlib.import_module(f"{_PKG}.consolidation")
    return {"discarded": consolidation.discard_plan(store)}


@router.post("/memory/consolidation/undo")
def memory_consolidation_undo(body: dict = Body(...)) -> dict[str, Any]:
    batch = str(body.get("batch") or "").strip()
    if not batch:
        raise _http(400, "batch est obligatoire")
    store = _consolidation_store()
    consolidation = importlib.import_module(f"{_PKG}.consolidation")
    report = consolidation.undo(store, batch)
    _sync_fact_index(store, removed=[], refreshed=[*report["restored"], *report["flagged"]],
                     summaries=report["summaries"])
    return report


@router.get("/memory/export")
def memory_export() -> dict[str, Any]:
    """Export JSONL (format versionné, voir ``governance``), renvoyé en texte à télécharger."""
    version = str((_versions() or {}).get("plugin") or "")
    content = "\n".join(_governance().export_lines(_data_dir(), plugin_version=version)) + "\n"
    stamp = time.strftime("%Y%m%d-%H%M%S")
    return {"filename": f"whoosh-memory-{stamp}.jsonl", "content": content,
            "lines": content.count("\n")}


@router.post("/memory/import")
def memory_import(body: dict = Body(...)) -> dict[str, Any]:
    content = str(body.get("content") or "")
    if not content.strip():
        raise _http(400, "content est obligatoire")
    try:
        return _governance().import_lines(_data_dir(), content.splitlines())
    except ValueError as exc:
        raise _http(400, _t(str(exc))) from exc


# -- partage entre agents et journal des accès (étape 6) ------------------------------


def _sharing():
    _engine()
    return importlib.import_module(f"{_PKG}.sharing")


@router.get("/memory/graph")
def get_entity_graph(limit: int = Query(150, ge=1, le=500)) -> dict[str, Any]:
    """Entités et relations (vue du graphe de l'explorateur ; tableau de bord = admin)."""
    path = _data_dir() / "facts.db"
    if not _config().get("entities_extraction", False) or not path.exists():
        return {"enabled": False, "nodes": [], "edges": []}
    module = importlib.import_module(f"{_PKG}.entities")
    return {"enabled": True, **module.graph(module.EntityStore(path), limit=limit)}


@router.get("/memory/sessions")
def get_sessions(q: str = Query(""), limit: int = Query(50, ge=1, le=500)) -> dict[str, Any]:
    """Conversations connues de la mémoire, de la plus récente à la plus ancienne."""
    _engine()
    module = importlib.import_module(f"{_PKG}.sessions_view")
    return {"sessions": module.list_sessions(_data_dir(), limit=limit, query=q)}


@router.get("/memory/session")
def get_session(id: str = Query(..., min_length=1)) -> dict[str, Any]:
    """Une conversation : échanges, rappels, notes, actions, faits et médias."""
    _engine()
    module = importlib.import_module(f"{_PKG}.sessions_view")
    return module.session_detail(_data_dir(), id)


@router.get("/memory/map")
def get_memory_map(limit: int = Query(300, ge=10, le=1500), focus: str = Query(""),
                   depth: int = Query(1, ge=1, le=3)) -> dict[str, Any]:
    """Graphe de toute la mémoire, façon Obsidian : souvenirs et liens de provenance."""
    _engine()
    module = importlib.import_module(f"{_PKG}.memory_graph")
    out = module.build(_data_dir(), limit=limit, focus=focus, depth=depth)
    pins = _feedback_store().pinned()
    for node in out["nodes"]:
        node["pinned"] = node["id"] in pins
    return out


@router.get("/memory/doc")
def get_memory_doc(id: str = Query(..., min_length=1)) -> dict[str, Any]:
    """Texte d'un souvenir (panneau du graphe)."""
    tools = importlib.import_module(f"{_PKG}.tools")
    doc = tools.whoosh_open(str(_data_dir() / "index"), id=id, max_chars=4000)
    if doc is None:
        raise _http(404, "souvenir introuvable")
    return doc


@router.get("/sharing")
def get_sharing() -> dict[str, Any]:
    """« Quoi à qui » (``shares``), les autres agents, les collections, et ce que les autres
    agents partagent avec celui-ci."""
    sharing = _sharing()
    home = _home()
    colls, config = _collections()
    registry = colls._load()
    return {
        "profile": sharing.profile_name(home),
        "profiles": sorted(sharing.profiles(exclude=home)),
        "shares": sharing.shares_of(config, registry),
        "collections": [{"name": n, "private": bool(e.get("private")),
                         "kind": e.get("kind", "files")}
                        for n, e in sorted(registry.items()) if isinstance(e, dict)],
        "incoming": [{"agent": s["agent"], "collections": s["collections"],
                      "facts": s["facts"], "entities": s["entities"]}
                     for s in sharing.incoming(home)],
    }


@router.put("/sharing")
def put_sharing(body: dict = Body(...)) -> dict[str, Any]:
    """Corps : ``{"shares": {agent: ["coll:<nom>", "facts", "entities"]}}``, tout le partage.

    Agents : profils Hermes existants. Collections : existantes et non privées. L'ancien format
    (``share_with``, drapeau ``shared``, ``share_facts``, ``share_entities``) est remplacé et
    retiré du fichier."""
    sharing = _sharing()
    wanted = body.get("shares")
    if not isinstance(wanted, dict):
        raise _http(400, "shares est un objet {agent: [contenus]}")
    known = set(sharing.profiles(exclude=_home()))
    colls, _config = _collections()
    registry = colls._load()
    shares: dict[str, list[str]] = {}
    for agent, items in wanted.items():
        name = str(agent).strip()
        if name not in known:
            raise _http(400, f"agent inconnu : {name}")
        if not isinstance(items, list):
            raise _http(400, f"contenus de {name} : une liste")
        kept = sorted({str(i) for i in items})
        for item in kept:
            if not sharing.valid_item(item):
                raise _http(400, f"contenu inconnu : {item}")
            if item.startswith("coll:"):
                entry = registry.get(item[5:])
                if not isinstance(entry, dict):
                    raise _http(400, f"collection inconnue : {item[5:]}")
                if entry.get("private"):
                    raise _http(400, f"une collection privée ne se partage pas : {item[5:]}")
        if kept:
            shares[name] = kept
    _provider().save_config({"shares": shares}, str(_home()))
    _drop_legacy_sharing(colls, registry)
    return {"shares": shares}


def _drop_legacy_sharing(colls: Any, registry: dict[str, Any]) -> None:
    """Retire l'ancien format de partage, remplacé par ``shares``."""
    path = _data_dir() / "config.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = None
    if isinstance(data, dict) and any(k in data for k in _LEGACY_SHARING):
        for key in _LEGACY_SHARING:
            data.pop(key, None)
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(path)
    if any(isinstance(e, dict) and "shared" in e for e in registry.values()):
        for entry in registry.values():
            if isinstance(entry, dict):
                entry.pop("shared", None)
        colls._save(registry)


_LEGACY_SHARING = ("share_with", "share_facts", "share_entities")


@router.get("/access-log")
def get_access_log(limit: int = Query(100, ge=1, le=500), offset: int = Query(0, ge=0),
                   agent: str = Query(""), action: str = Query(""),
                   direction: str = Query(""), q: str = Query("")) -> dict[str, Any]:
    _engine()
    module = importlib.import_module(f"{_PKG}.access_log")
    return module.read(_data_dir(), limit=limit, offset=offset, agent=agent, action=action,
                       direction=direction, query=q)


@router.post("/recall/test")
def recall_test(body: dict = Body(...)) -> dict[str, Any]:
    """Ce que le rappel automatique injecterait pour une requête, vu d'une session locale
    (admin : tous les souvenirs), et le classement unifié détaillé de chaque ligne."""
    query = str(body.get("query") or "").strip()
    if not query:
        raise _http(400, "query est obligatoire")
    provider = _provider()
    provider.initialize("dashboard-recall-test", hermes_home=str(_home()), platform="desktop",
                        agent_context="subagent")  # lecture seule : aucune écriture
    try:
        block = provider.prefetch(query, session_id="dashboard-recall-test")
        unified = provider.recall(query, session_id="dashboard-recall-test")
        return {
            "mode": provider._recall_mode(),
            "block": block,
            "unified": unified,
            "weights": provider._recall_weights(),
            "expanded_terms": provider._last_memory_expansion,
        }
    finally:
        provider.shutdown()


# -- Notes en cours de travail --


@router.get("/notes")
def work_notes(limit: int = Query(100, ge=1, le=500)) -> dict[str, Any]:
    """Dernières notes envoyées pendant le travail des agents, avec le verdict de l'agent."""
    notes_mod = importlib.import_module(f"{_PKG}.notes")
    items = notes_mod.read_log(_home() / "whoosh-memory" / "notes.jsonl", limit=limit)
    counts: dict[str, int] = {}
    for item in items:
        key = item.get("verdict") or "none"
        counts[key] = counts.get(key, 0) + 1
    return {"enabled": bool(_config().get("work_notes", False)), "notes": items,
            "verdicts": counts}


# -- Outils d'un serveur MCP de vision (liste déroulante des réglages) --

_MCP_KEYS = ("vision_mcp_server", "vision_mcp_url", "vision_mcp_transport", "vision_mcp_headers")


@router.post("/vision/mcp/tools")
def vision_mcp_tools(body: dict = Body(default={})) -> dict[str, Any]:
    """Outils du serveur MCP choisi dans le formulaire (valeurs pas encore enregistrées
    comprises) : nom, description, paramètres, argument image deviné. Le jeton reste celui
    enregistré dans Hermes."""
    _engine()
    vision = importlib.import_module(f"{_PKG}.vision")
    overrides = {k: v for k, v in (body.get("values") or {}).items() if k in _MCP_KEYS}
    saved = _config()
    backend_kind = str(saved.get("vision_backend") or "none")
    config = {**saved, **overrides, "vision_backend": "mcp"}
    try:
        backend = vision.build_backend(config, _home())
        tools = backend.list_tools()
    except vision.VisionError as exc:
        return {"tools": [], "error": _t(str(exc)), "backend": backend_kind}
    except Exception as exc:  # serveur injoignable, délai dépassé…
        return {"tools": [], "error": _t(f"serveur MCP injoignable : {exc}"),
                "backend": backend_kind}
    return {"tools": tools, "backend": backend_kind,
            "default_tool": str(saved.get("vision_mcp_tool") or "")}


@router.post("/settings/options")
def settings_options(body: dict = Body(default={})) -> dict[str, Any]:
    """Choix d'un réglage qui dépend de ce qui est disponible. Corps :
    ``{"key": "embedding_model" | "rerank_model" | "vision_openai_model", "values": {...}}``
    (``values`` : réglages en cours de saisie, pas encore enregistrés). Renvoie
    ``{"options": [{"value", "label", "installed"}], "source", "error"}``."""
    _engine()
    options = importlib.import_module(f"{_PKG}.setting_options")
    key = str(body.get("key") or "")
    config = {**_config(), **{k: v for k, v in (body.get("values") or {}).items()
                              if k in _OPTION_KEYS}}
    cache = config.get("embedding_cache_dir") or (_data_dir() / "embeddings_cache")
    cache_dir = Path(os.path.expanduser(str(cache)))
    if key == "embedding_model":
        return options.embedding_models(
            str(config.get("embedding_provider") or "none"), cache_dir=cache_dir,
            ollama_host=str(config.get("ollama_host") or "http://localhost:11434"))
    if key == "rerank_model":
        return options.rerank_models(cache_dir=cache_dir)
    if key == "vision_openai_model":
        vision = importlib.import_module(f"{_PKG}.vision")
        headers = vision.auth_headers(
            str(config.get("vision_auth") or "none"), token=vision._secret(),
            header=str(config.get("vision_auth_header") or ""),
            username=str(config.get("vision_auth_username") or ""))
        return options.openai_models(str(config.get("vision_openai_base_url") or ""), headers)
    raise _http(400, f"réglage sans liste : {key}")


_OPTION_KEYS = ("embedding_provider", "ollama_host", "vision_openai_base_url", "vision_auth",
                "vision_auth_header", "vision_auth_username")


@router.get("/dirs")
def get_dirs(path: str = Query("")) -> dict[str, Any]:
    """Sous-dossiers d'un dossier (navigateur des dossiers autorisés) : ni fichiers, ni dossiers
    cachés, ni dossiers d'identifiants."""
    _engine()
    options = importlib.import_module(f"{_PKG}.setting_options")
    try:
        return options.list_dirs(path)
    except FileNotFoundError as exc:
        raise _http(404, "dossier introuvable") from exc
    except OSError as exc:
        raise _http(403, f"lecture impossible : {exc}") from exc
