"""Routes de l'onglet « Whoosh Memory » du dashboard Hermes.

Montées sous ``/api/plugins/whoosh-memory/`` :

- ``GET /browse?path=`` : parcours des dossiers du serveur, limité aux racines autorisées
  (``HERMES_HOME`` + ``collections_allowed_roots``), avec le nombre d'images de chaque dossier ;
- ``GET /thumb?path=`` : une image (aperçu), sous les mêmes racines ;
- ``GET /status`` : taille des index (mémoire, skills, veille), avancement des indexations, état
  du plugin codemode ; ``POST /codemode/connect`` lui ajoute les outils whoosh-memory ;
- ``GET/POST /collections``, ``PATCH/DELETE /collections/{nom}``, ``POST /collections/{nom}/index``.

Le dashboard est réservé à l'administrateur (même authentification que le reste du dashboard).
Le profil servi est celui de la requête (``get_hermes_home()``). Les routes bloquantes sont des
``def`` : FastAPI les exécute hors de la boucle d'évènements.
"""

from __future__ import annotations

import importlib
import importlib.util
import os
import sys
import threading
from pathlib import Path
from typing import Any, Optional

from fastapi import APIRouter, Body, HTTPException, Query
from fastapi.responses import FileResponse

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
    ), config


def _inside(path: Path, roots: list[Path]) -> bool:
    return any(path == r or r in path.parents for r in roots)


def _resolve(raw: str, roots: list[Path]) -> Path:
    path = Path(os.path.realpath(os.path.expanduser(raw.strip())))
    if not _inside(path, roots):
        raise HTTPException(
            403, "chemin hors des racines autorisées (réglage collections_allowed_roots)"
        )
    return path


router = APIRouter()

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
        ], "images": 0, "sample": []}
    folder = _resolve(path, roots)
    if not folder.is_dir():
        raise HTTPException(404, "dossier introuvable")
    exts = set(photo_index.PHOTO_EXTENSIONS)
    dirs: list[dict[str, Any]] = []
    images: list[str] = []
    try:
        entries = sorted(os.scandir(folder), key=lambda e: e.name.lower())
    except OSError as exc:
        raise HTTPException(403, f"lecture impossible : {exc}") from exc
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
        except OSError:
            continue
    parent = folder.parent if folder not in roots and _inside(folder.parent, roots) else None
    return {
        "path": str(folder),
        "parent": str(parent) if parent else "",
        "roots": [str(r) for r in roots],
        "dirs": dirs,
        "images": len(images),
        "sample": images[:12],
    }


@router.get("/status")
def status() -> dict[str, Any]:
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
            "veille": _doc_count(data / "veille"),
        },
        "jobs": jobs,
        "codemode": _codemode_status(),
    }


@router.post("/codemode/connect")
def codemode_connect() -> dict[str, Any]:
    """Ajoute les outils whoosh-memory à ``extra_tools`` de codemode (s'il est activé)."""
    status = _codemode_status()
    if not status.get("enabled"):
        raise HTTPException(400, status.get("hint") or "codemode n'est pas activé")
    if status.get("restart_required"):
        raise HTTPException(409, status.get("hint") or "redémarrer Hermes")
    result = _code_tools().connect_codemode(status)
    if result.get("error"):
        raise HTTPException(400, result.get("hint") or result["error"])
    return result


@router.get("/thumb")
def thumb(path: str = Query(...)) -> FileResponse:
    _c, _cfg, _j, photo_index = _engine()
    file = _resolve(path, _roots(_config()))
    if file.suffix.lower() not in photo_index.PHOTO_EXTENSIONS or not file.is_file():
        raise HTTPException(404, "image introuvable")
    return FileResponse(str(file), headers={"Cache-Control": "private, max-age=300"})


def _summary(colls: Any, name: str) -> dict[str, Any]:
    out = colls.summary(name)
    job = _jobs.get(f"{_home()}:{name}")
    out["running"] = bool(job and job.is_alive())
    return out


@router.get("/collections")
def list_collections() -> dict[str, Any]:
    colls, config = _collections()
    return {
        "collections": [_summary(colls, n) for n in colls.names()],
        "vision_backend": str(config.get("vision_backend") or "none"),
        "photos_batch_size": int(config.get("photos_batch_size", 200)),
    }


def _error(exc: Exception) -> HTTPException:
    return HTTPException(400, str(exc))


@router.post("/collections")
def create_collection(body: dict = Body(...)) -> dict[str, Any]:
    colls, _config_values = _collections()
    collections_mod = sys.modules[f"{_PKG}.collections"]
    photo_schema = body.get("photo_schema")
    if body.get("kind") == "photos" and not photo_schema:
        raise HTTPException(400, "photo_schema est obligatoire pour une collection de photos")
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
            photo_schema=photo_schema if body.get("kind") == "photos" else None,
            prompt=str(body.get("prompt") or ""),
            prompt_mode=str(body.get("prompt_mode") or "complete"),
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
            photo_schema=body.get("photo_schema"),
            prompt=body.get("prompt"),
            prompt_mode=body.get("prompt_mode"),
        )
    except collections_mod.CollectionError as exc:
        raise _error(exc) from exc


@router.delete("/collections/{name}")
def drop_collection(name: str, confirm: str = Query(default="")) -> dict[str, Any]:
    if confirm != name:
        raise HTTPException(400, "confirmation requise : confirm doit être égal au nom")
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
        raise HTTPException(404, str(exc)) from exc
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
            return {"running": True, "hint": "un passage est déjà en cours"}

        def run() -> None:
            try:
                _run_scan(name, full, None if limit in (None, "") else int(limit))
            except Exception as exc:  # visible dans last_scan au prochain list
                colls_err, _cfg2 = _collections()
                colls_err._record_scan(name, {"error": str(exc)})

        job = threading.Thread(target=run, name=f"whoosh-memory-dash-{name}", daemon=True)
        _jobs[key] = job
        job.start()
    return {"queued": True, "notes": notes}
