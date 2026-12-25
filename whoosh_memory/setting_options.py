"""Listes de choix des réglages qui dépendent de ce qui est disponible.

- modèles d'embeddings du fournisseur choisi (registre libembedding-ng, fastembed, cache
  Hugging Face de sentence-transformers, modèles d'Ollama) ;
- rerankers du registre libembedding-ng ;
- modèles d'une API de vision compatible OpenAI (``GET /models``) ;
- sous-dossiers d'un dossier, pour choisir les dossiers autorisés en naviguant.

Chaque liste renvoie ``{"options": [{"value", "label", "installed"}], "source", "error"}``.
Une liste qui ne peut pas être lue renvoie ``options`` vide et ``error`` ; la valeur enregistrée
reste affichée par l'interface (« introuvable »), jamais effacée.

Les modèles à licence non compatible MIT que libembedding-ng refuse de télécharger (sauf
``LIBEMBEDDING_ALLOW_RESTRICTED_LICENSES=1``) ne sont pas proposés.
"""

from __future__ import annotations

import json
import os
import urllib.request
from pathlib import Path
from typing import Any, Optional

#: Plateformes de Hermes (``gateway.config.Platform``) plus les sessions locales. Lue chez
#: Hermes quand il est importable ; cette liste sert hors de Hermes.
LOCAL_PLATFORMS = ("cli", "tui", "desktop")
_FALLBACK_PLATFORMS = ("local", "telegram", "discord", "whatsapp", "whatsapp_cloud", "slack",
                       "signal", "mattermost", "matrix", "email", "sms", "api_server", "webhook")

#: Contextes d'agent passés par Hermes à ``initialize`` (``agent_context``).
AGENT_CONTEXTS = ("primary", "subagent", "cron", "flush")

#: Langues proposées pour les descriptions de photos (nom anglais, compris par les modèles).
PHOTO_LANGUAGES = ("auto", "French", "English", "German", "Spanish", "Italian", "Portuguese",
                   "Dutch", "Polish", "Japanese", "Chinese")

#: Dépôts refusés par libembedding-ng pour leur licence (download_manager.hpp).
RESTRICTED_CODES = frozenset({"jinaai/jina-reranker-v2-base-multilingual",
                              "onnx-community/embeddinggemma-300m-ONNX"})

#: Dossiers jamais proposés par le navigateur : identifiants et données de Hermes.
HIDDEN_DIRS = frozenset({".ssh", ".gnupg", ".aws", ".azure", ".kube", ".docker", ".hermes",
                         ".password-store", ".config", ".local"})

_MAX_DIRS = 500


def platforms() -> list[str]:
    try:
        from gateway.config import Platform  # type: ignore[import-not-found]

        names = [p.value for p in Platform]
    except Exception:
        names = list(_FALLBACK_PLATFORMS)
    return list(LOCAL_PLATFORMS) + [n for n in names if n not in LOCAL_PLATFORMS]


def _restricted_allowed() -> bool:
    return os.environ.get("LIBEMBEDDING_ALLOW_RESTRICTED_LICENSES", "").strip() == "1"


def _libembedding_cached(code: str, cache_dirs: list[Path]) -> bool:
    folder = "models--" + code.replace("/", "-")
    return any((d / folder).is_dir() for d in cache_dirs)


def _libembedding_cache_dirs(cache_dir: Optional[Path]) -> list[Path]:
    dirs = [Path.home() / ".cache" / "libembedding"]
    if cache_dir is not None:
        dirs.insert(0, Path(cache_dir) / "models")
    return dirs


def _libembedding_list(kind: str, cache_dir: Optional[Path]) -> dict[str, Any]:
    try:
        from libembedding import models  # type: ignore[import-not-found]
    except Exception as exc:
        return {"options": [], "source": "libembedding-ng",
                "error": f"libembedding-ng absent : {exc}"}
    listing = models.list_reranker_models() if kind == "reranker" else models.list_text_models()
    dirs = _libembedding_cache_dirs(cache_dir)
    seen: dict[str, dict[str, Any]] = {}
    for info in listing:
        if info.model_code in RESTRICTED_CODES and not _restricted_allowed():
            continue
        name = info.model_name
        installed = _libembedding_cached(info.model_code, dirs)
        size = int(getattr(info, "download_size_mb", -1) or -1)
        current = seen.get(name)
        if current is None:
            seen[name] = {"value": name, "installed": installed, "size_mb": size,
                          "dim": int(getattr(info, "dim", 0) or 0)}
        else:  # variantes (quantifiée, GGUF…) : une seule entrée
            current["installed"] = current["installed"] or installed
            if size > 0 and (current["size_mb"] <= 0 or size < current["size_mb"]):
                current["size_mb"] = size
    options = []
    for entry in sorted(seen.values(), key=lambda e: (not e["installed"], e["value"].lower())):
        bits = [entry["value"]]
        if entry["dim"]:
            bits.append(f"{entry['dim']} d")
        if entry["size_mb"] > 0:
            bits.append(f"{entry['size_mb']} Mo")
        label = (" · ".join(bits)) + (" · ●" if entry["installed"] else "")
        options.append({"value": entry["value"], "label": label, "installed": entry["installed"]})
    return {"options": options, "source": "libembedding-ng", "error": ""}


def _fastembed_list() -> dict[str, Any]:
    try:
        from fastembed import TextEmbedding  # type: ignore[import-not-found]

        listing = TextEmbedding.list_supported_models()
    except Exception as exc:
        return {"options": [], "source": "fastembed", "error": f"fastembed absent : {exc}"}
    options = []
    for item in listing:
        name = str(item.get("model") or "")
        if name:
            dim = item.get("dim")
            options.append({"value": name, "label": f"{name} · {dim} d" if dim else name,
                            "installed": False})
    return {"options": options, "source": "fastembed", "error": ""}


def _hf_cache_dirs() -> list[Path]:
    base = os.environ.get("HF_HUB_CACHE") or os.environ.get("HUGGINGFACE_HUB_CACHE")
    if base:
        return [Path(base)]
    home = os.environ.get("HF_HOME")
    return [Path(home) / "hub" if home else Path.home() / ".cache" / "huggingface" / "hub"]


def _sentence_transformers_list() -> dict[str, Any]:
    """Modèles sentence-transformers déjà dans le cache Hugging Face (``modules.json``)."""
    options = []
    for hub in _hf_cache_dirs():
        try:
            entries = sorted(hub.glob("models--*"))
        except OSError:
            continue
        for folder in entries:
            if not any(folder.glob("snapshots/*/modules.json")):
                continue
            name = folder.name[len("models--"):].replace("--", "/")
            options.append({"value": name, "label": f"{name} · ●", "installed": True})
    error = "" if options else "aucun modèle sentence-transformers dans le cache Hugging Face"
    return {"options": options, "source": "cache Hugging Face", "error": error}


def _get_json(url: str, headers: Optional[dict[str, str]] = None, timeout: float = 5.0) -> Any:
    from .http import open_url

    request = urllib.request.Request(url, headers=headers or {}, method="GET")
    with open_url(request, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _ollama_list(host: str) -> dict[str, Any]:
    source = f"Ollama ({host})"
    try:
        data = _get_json(host.rstrip("/") + "/api/tags")
    except Exception as exc:
        return {"options": [], "source": source, "error": f"Ollama injoignable : {exc}"}
    names = sorted(str(m.get("name") or "") for m in (data.get("models") or [])
                   if isinstance(m, dict) and m.get("name"))
    return {"options": [{"value": n, "label": f"{n} · ●", "installed": True} for n in names],
            "source": source, "error": "" if names else "aucun modèle installé dans Ollama"}


def embedding_models(provider: str, *, cache_dir: Optional[Path] = None,
                     ollama_host: str = "http://localhost:11434") -> dict[str, Any]:
    provider = (provider or "none").strip().lower()
    if provider in ("libembedding", "auto"):
        return _libembedding_list("text", cache_dir)
    if provider == "fastembed":
        return _fastembed_list()
    if provider == "sentence-transformers":
        return _sentence_transformers_list()
    if provider == "ollama":
        return _ollama_list(ollama_host)
    return {"options": [], "source": "", "error": "aucun fournisseur d'embeddings choisi"}


def rerank_models(*, cache_dir: Optional[Path] = None) -> dict[str, Any]:
    listing = _libembedding_list("reranker", cache_dir)
    listing["options"].insert(0, {"value": "", "label": "aucun", "installed": True})
    return listing


def openai_models(base_url: str, headers: Optional[dict[str, str]] = None) -> dict[str, Any]:
    if not base_url.strip():
        return {"options": [], "source": "", "error": "adresse de l'API vide"}
    url = base_url.rstrip("/") + "/models"
    try:
        data = _get_json(url, headers=headers)
    except Exception as exc:
        return {"options": [], "source": url, "error": f"liste des modèles illisible : {exc}"}
    items = data.get("data") if isinstance(data, dict) else data
    names = sorted({str(m.get("id") or "") for m in (items or [])
                    if isinstance(m, dict) and m.get("id")})
    return {"options": [{"value": n, "label": n, "installed": True} for n in names],
            "source": url, "error": "" if names else "le serveur ne liste aucun modèle"}


def list_dirs(path: str = "") -> dict[str, Any]:
    """Sous-dossiers de ``path`` (par défaut le dossier personnel), pour le navigateur.

    Ni fichiers, ni dossiers cachés, ni dossiers d'identifiants (:data:`HIDDEN_DIRS`). Liens
    symboliques résolus. ``parent`` vaut ``""`` à la racine du système de fichiers."""
    folder = Path(os.path.expanduser(path or "~")).resolve()
    if not folder.is_dir():
        raise FileNotFoundError(str(folder))
    dirs = []
    with os.scandir(folder) as entries:
        for entry in sorted(entries, key=lambda e: e.name.lower()):
            if entry.name.startswith(".") or entry.name in HIDDEN_DIRS:
                continue
            try:
                if entry.is_dir(follow_symlinks=True):
                    dirs.append({"name": entry.name, "path": str(Path(entry.path).resolve())})
            except OSError:
                continue
            if len(dirs) >= _MAX_DIRS:
                break
    parent = folder.parent if folder.parent != folder else None
    chain = reversed([folder, *folder.parents])
    crumbs = [{"name": p.name or str(p), "path": str(p)} for p in chain]
    return {"path": str(folder), "parent": str(parent) if parent else "",
            "home": str(Path.home()), "crumbs": crumbs, "dirs": dirs}


__all__ = ["AGENT_CONTEXTS", "HIDDEN_DIRS", "LOCAL_PLATFORMS", "PHOTO_LANGUAGES",
           "RESTRICTED_CODES", "embedding_models", "list_dirs", "openai_models", "platforms",
           "rerank_models"]
