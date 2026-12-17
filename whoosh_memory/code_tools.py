"""Outils whoosh-memory appelables depuis le plugin ``codemode`` (junbo-hh/hermes-codemode).

``codemode`` laisse le modèle écrire un script JavaScript qui appelle des outils en boucle et ne
renvoie que le résultat final : une dizaine d'appels coûtent un seul tour. Il n'atteint que les
outils du registre de Hermes (``tools.registry``) : MCP et la liste ``extra_tools``. Les outils
d'un fournisseur de mémoire n'y sont pas ; ce module en enregistre donc une version **sans
état de session** :

- ``wm_skill_search`` : index des skills ;
- ``wm_collection_search`` : collections **non privées** (tous types, filtres ``where`` sur les
  champs du schéma) ;
- ``wm_veille_search`` / ``wm_veille_add`` : index de veille.

Les conversations (``whoosh_search``) n'y figurent pas : leurs règles de confidentialité dépendent
de l'auteur du message, que ces appels ne connaissent pas.

Le toolset ``whoosh-memory-code`` est désactivé par défaut (``default_platforms`` ne nomme aucune
plateforme réelle) : le modèle ne voit pas ces schémas en double, ``codemode`` les appelle via le
registre.

Intégration automatique (réglage ``codemode_integration = auto``) :

- codemode activé dans le profil → les outils sont enregistrés et ajoutés à
  ``plugins.entries.codemode.settings.extra_tools`` (``hermes_cli.config.save_config`` avec
  ``merge_existing``, API publique : verrouillé, refusé en installation gérée) ;
- codemode absent → mode normal : rien n'est enregistré, le statut (``whoosh_stats``, dashboard)
  explique ce que son installation apporterait.
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger(__name__)

TOOLSET = "whoosh-memory-code"
# Plateforme fictive : toolset éteint partout tant que l'utilisateur ne l'active pas.
DEFAULT_PLATFORMS = ("codemode",)
TOOL_NAMES = ("wm_skill_search", "wm_collection_search", "wm_veille_search", "wm_veille_add")

# Noms possibles de codemode dans plugins.enabled : nom du manifeste, nom du dépôt, nom au
# catalogue ; le dossier d'installation réel (clé de ses réglages) est trouvé par _codemode_dirs.
CODEMODE_IDS = ("codemode", "code-mode", "hermes-codemode")
CODEMODE_MANIFEST_NAME = "codemode"
CODEMODE_DEFAULT_EXTRA = ["web_search", "web_extract"]
CODEMODE_INSTALL = "hermes plugins install junbo-hh/hermes-codemode --enable"
CODEMODE_BENEFIT = (
    "Le plugin codemode permet à l'agent d'écrire un court script qui enchaîne les appels d'outils "
    "(MCP, recherches whoosh-memory, veille) et ne renvoie que le résultat : une dizaine d'appels "
    "coûtent un seul tour, et les gros résultats intermédiaires n'entrent pas dans le contexte."
)

RUNTIME_FILE = "runtime.json"

_lock = threading.Lock()
_registered: list[str] = []  # outils enregistrés par CE processus (register)
_codemode_at_start: list[bool] = []  # codemode activé quand CE processus a chargé le plugin
_cache: dict[str, dict[str, Any]] = {}


def _home() -> Path:
    from hermes_constants import get_hermes_home

    return Path(get_hermes_home())


def _engines(home: Path) -> dict[str, Any]:
    """Index du profil (ouverts une fois par profil)."""
    key = str(home)
    with _lock:
        cached = _cache.get(key)
        if cached is not None:
            return cached
        from .config import load_config

        data = home / "whoosh-memory"
        config = load_config(data / "config.json")
        engines: dict[str, Any] = {"config": config}
        try:
            from .skills_index import (
                ProjectSkills,
                SkillsIndex,
                default_disabled_skills,
                default_skills_dirs,
            )

            engines["skills"] = SkillsIndex(
                data / "skills", default_skills_dirs(home), disabled=default_disabled_skills
            )
            if config.get("skills_project_dirs", True):
                engines["project_skills"] = ProjectSkills(
                    data / "skills-projects", home / "skills", disabled=default_disabled_skills
                )
        except Exception as exc:
            logger.debug("whoosh-memory code: index des skills indisponible: %s", exc)
        try:
            from .collections import Collections

            extra = config.get("collections_allowed_roots") or ""
            roots = [home, *[Path(r.strip()).expanduser()
                             for r in str(extra).replace(";", ",").split(",") if r.strip()]]
            engines["collections"] = Collections(data / "collections", allowed_roots=roots)
        except Exception as exc:
            logger.debug("whoosh-memory code: collections indisponibles: %s", exc)
        _cache[key] = engines
        return engines


def _json(payload: Any) -> str:
    return json.dumps(payload, ensure_ascii=False, default=str)


def _limit(args: dict[str, Any], default: int = 5, top: int = 20) -> int:
    try:
        return min(max(int(args.get("limit", default)), 1), top)
    except (TypeError, ValueError):
        return default


def skill_search(args: dict[str, Any], **_kw: Any) -> str:
    engine = _engines(_home()).get("skills")
    if engine is None:
        return _json({"error": "index des skills indisponible"})
    query = str(args.get("query") or "").strip()
    if not query:
        return _json({"error": "query est obligatoire"})
    from .skills_index import active_project, current_workspace, search_with_project

    home = _home()
    root, project = None, None
    manager = _engines(home).get("project_skills")
    if manager is not None:
        try:  # skills du projet approuvé de la conversation, comme dans Hermes
            root = active_project(home, current_workspace())
            project = manager.index_for(root, refresh=False) if root is not None else None
        except Exception as exc:
            logger.debug("whoosh-memory code: skills du projet ignorés: %s", exc)
    return _json({"results": search_with_project(
        engine, project, query, limit=_limit(args, 5, 10), project_root=root,
        category=args.get("category") or None,
    )})


def collection_search(args: dict[str, Any], **_kw: Any) -> str:
    from .collections import CollectionError

    colls = _engines(_home()).get("collections")
    if colls is None:
        return _json({"error": "collections indisponibles"})
    public = [n for n in colls.names() if not colls.get(n).get("private")]
    wanted = [str(n) for n in args.get("collections") or []]
    hidden = [n for n in wanted if n not in public]
    if hidden:
        return _json({"error": f"collection inconnue ou privée : {', '.join(hidden)}"})
    where = args.get("where") or {}
    if not isinstance(where, dict):
        return _json({"error": "where doit être un objet {champ: valeur}"})
    query = str(args.get("query") or "")
    if not query.strip() and not where:
        return _json({"error": "query ou where est obligatoire"})
    try:
        results = colls.search(
            query, names=wanted or public, tags=args.get("tags") or [], limit=_limit(args),
            where=where, explicit=bool(wanted), return_fields=args.get("fields") or None,
        )
    except CollectionError as exc:
        return _json({"error": str(exc)})
    return _json({"results": results})


def _public_veille(colls: Any) -> list[str]:
    return [n for n in colls.veille_names() if not colls.get(n).get("private")]


def veille_search(args: dict[str, Any], **_kw: Any) -> str:
    colls = _engines(_home()).get("collections")
    if colls is None:
        return _json({"error": "collections indisponibles"})
    public = _public_veille(colls)
    wanted = [str(n) for n in args.get("collections") or []] or public
    refused = [n for n in wanted if n not in public]
    if refused:
        return _json({"error": f"collection de veille inconnue ou privée : {', '.join(refused)}"})
    since = args.get("since_days")
    items = []
    for name in wanted:
        for item in colls.veille(name).search(
            str(args.get("query") or ""), topics=args.get("topics") or [],
            since_days=float(since) if since else None, limit=_limit(args),
        ):
            items.append({"collection": name, **item})
    items.sort(key=lambda i: float(i.get("score") or 0), reverse=True)
    return _json({"results": items[:_limit(args)]})


def veille_add(args: dict[str, Any], **_kw: Any) -> str:
    colls = _engines(_home()).get("collections")
    if colls is None:
        return _json({"error": "collections indisponibles"})
    public = _public_veille(colls)
    wanted = str(args.get("collection") or "").strip()
    if wanted and wanted not in public:
        return _json({"error": f"collection de veille inconnue ou privée : {wanted}"})
    if not wanted:
        if len(public) != 1:
            return _json({"error": "préciser collection (collections de veille : "
                                   + (", ".join(public) or "aucune") + ")"})
        wanted = public[0]
    veille = colls.veille(wanted)
    try:
        return _json(veille.add(
            url=str(args.get("url") or ""), title=str(args.get("title") or ""),
            summary=str(args.get("summary") or ""), key_points=args.get("key_points") or [],
            topics=args.get("topics") or [], published_at=args.get("published_at"),
            collected_by="codemode", lang=str(args.get("lang") or ""),
            fields=args.get("fields") or None,
        ))
    except ValueError as exc:
        return _json({"error": str(exc)})


_STR = {"type": "string"}
_LIST = {"type": "array", "items": {"type": "string"}}
_LIM = {"type": "integer", "minimum": 1, "maximum": 20}

SCHEMAS: dict[str, dict[str, Any]] = {
    "wm_skill_search": {
        "name": "wm_skill_search",
        "description": "whoosh-memory: search the content of installed skills "
                       "(skill, section, excerpt).",
        "parameters": {"type": "object", "properties": {
            "query": _STR, "limit": {"type": "integer", "minimum": 1, "maximum": 10},
            "category": _STR,
        }, "required": ["query"], "additionalProperties": False},
    },
    "wm_collection_search": {
        "name": "wm_collection_search",
        "description": "whoosh-memory: search non-private collections; where filters schema "
                       "fields ({field: value | [values] | {min, max}}; date: YYYY-MM-DD or a "
                       "prefix), fields limits the returned fields.",
        "parameters": {"type": "object", "properties": {
            "query": _STR, "collections": _LIST, "tags": _LIST, "where": {"type": "object"},
            "fields": _LIST, "limit": _LIM,
        }, "additionalProperties": False},
    },
    "wm_veille_search": {
        "name": "wm_veille_search",
        "description": "whoosh-memory: search saved research (recent first); without query, "
                       "the most recent.",
        "parameters": {"type": "object", "properties": {
            "query": _STR, "topics": _LIST, "since_days": {"type": "integer", "minimum": 1},
            "collections": _LIST, "limit": _LIM,
        }, "additionalProperties": False},
    },
    "wm_veille_add": {
        "name": "wm_veille_add",
        "description": "whoosh-memory: save a research source (one URL = one entry, summary "
                       "in your own words).",
        "parameters": {"type": "object", "properties": {
            "url": _STR, "title": _STR, "summary": _STR, "key_points": _LIST, "topics": _LIST,
            "published_at": _STR, "lang": _STR, "collection": _STR,
            "fields": {"type": "object"},
        }, "required": ["url", "title", "summary"], "additionalProperties": False},
    },
}

HANDLERS = {
    "wm_skill_search": skill_search,
    "wm_collection_search": collection_search,
    "wm_veille_search": veille_search,
    "wm_veille_add": veille_add,
}


def _raw_config() -> dict[str, Any]:
    from .hermes_config import read_config

    return read_config()


def _safe_home() -> Optional[Path]:
    try:
        return _home()
    except Exception:
        return None


def _codemode_dirs(home: Optional[Path]) -> list[str]:
    """Dossiers de ``<home>/plugins`` dont le manifeste s'appelle ``codemode`` (leur nom est la clé
    de ``plugins.enabled`` et de ``plugins.entries``, ex. ``code-mode`` selon l'installation)."""
    if home is None:
        return []
    found = []
    try:
        children = sorted(p for p in (Path(home) / "plugins").iterdir() if p.is_dir())
    except OSError:
        return []
    for child in children:
        manifest = child / "plugin.yaml"
        try:
            text = manifest.read_text(encoding="utf-8")
        except OSError:
            continue
        if re.search(rf"^name:\s*[\"']?{CODEMODE_MANIFEST_NAME}[\"']?\s*$", text, re.M):
            found.append(child.name)
    return found


def write_runtime(home: Optional[Path] = None) -> None:
    """Note, pour le dashboard (qui peut tourner dans un autre processus), si la passerelle a
    chargé les outils codemode à son démarrage."""
    try:
        home = _home() if home is None else Path(home)
        folder = home / "whoosh-memory"
        folder.mkdir(parents=True, exist_ok=True)
        tmp = folder / (RUNTIME_FILE + ".tmp")
        tmp.write_text(json.dumps({"codemode_enabled": codemode_active(),
                                   "codemode_tools": list(_registered), "at": time.time()}),
                       encoding="utf-8")
        tmp.replace(folder / RUNTIME_FILE)
    except Exception as exc:
        logger.debug("whoosh-memory: runtime.json non écrit: %s", exc)


def codemode_active() -> bool:
    """codemode était activé quand ce processus a chargé le plugin (donc chargé avec lui)."""
    return bool(_codemode_at_start and _codemode_at_start[-1])


def _codemode_loaded(home: Optional[Path], in_process: bool) -> Optional[bool]:
    """codemode chargé par la passerelle : ce processus, sinon ce que la passerelle a noté dans
    runtime.json ; ``None`` si on ne sait pas."""
    if in_process:
        return codemode_active() if _codemode_at_start else None
    if home is None:
        return None
    try:
        data = json.loads((Path(home) / "whoosh-memory" / RUNTIME_FILE).read_text(encoding="utf-8"))
        if "codemode_enabled" in data:
            return bool(data["codemode_enabled"])
        return bool(data.get("codemode_tools"))  # format 0.11
    except (OSError, ValueError, AttributeError):
        return None


def codemode_status(raw: Optional[dict[str, Any]] = None,
                    home: Optional[Path] = None, *, in_process: bool = False) -> dict[str, Any]:
    """État de codemode dans le profil : installé, activé, outils whoosh présents dans
    ``extra_tools`` ; sans codemode, ce que son installation apporterait."""
    raw = _raw_config() if raw is None else raw
    plugins = raw.get("plugins") if isinstance(raw.get("plugins"), dict) else {}
    enabled_list = plugins.get("enabled") if isinstance(plugins.get("enabled"), list) else []
    disabled_list = plugins.get("disabled") if isinstance(plugins.get("disabled"), list) else []
    dirs = _codemode_dirs(home if home is not None else _safe_home())
    names = list(dict.fromkeys([*dirs, *CODEMODE_IDS]))
    plugin_id = next((i for i in names if i in enabled_list), dirs[0] if dirs else names[0])
    enabled = plugin_id in enabled_list and not set(names) & set(disabled_list)
    installed = enabled or bool(dirs)
    entries = plugins.get("entries") if isinstance(plugins.get("entries"), dict) else {}
    entry = entries.get(plugin_id) if isinstance(entries.get(plugin_id), dict) else {}
    settings = entry.get("settings") if isinstance(entry.get("settings"), dict) else {}
    from .hermes_config import string_list

    extra = settings.get("extra_tools")
    extra = string_list(extra) if extra is not None else None
    current = extra if extra is not None else list(CODEMODE_DEFAULT_EXTRA)
    status: dict[str, Any] = {
        "installed": installed,
        "enabled": enabled,
        "plugin_id": plugin_id,
        "tools": list(TOOL_NAMES),
        "missing": [t for t in TOOL_NAMES if t not in current] if enabled else list(TOOL_NAMES),
        "extra_tools": current,
    }
    if enabled:
        loaded = _codemode_loaded(home, in_process)
        status["restart_required"] = loaded is False
        if status["restart_required"]:
            status["hint"] = (
                "codemode est activé dans la configuration mais pas encore chargé par la "
                "passerelle : redémarrer Hermes (hermes gateway restart) pour connecter les "
                "outils whoosh-memory."
            )
    if not enabled:
        how = (" Il est installé mais désactivé : hermes plugins enable codemode." if installed
               else f" Installation : {CODEMODE_INSTALL}, puis redémarrer Hermes.")
        status["hint"] = CODEMODE_BENEFIT + how
    return status


def connect_codemode(status: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    """Ajoute les outils whoosh manquants à ``extra_tools`` de codemode (s'il est activé)."""
    status = codemode_status() if status is None else status
    if not status["enabled"] or not status["missing"] or status.get("restart_required"):
        return {**status, "changed": False}
    value = list(status["extra_tools"]) + list(status["missing"])
    try:
        from hermes_cli import config as hermes_config

        if hermes_config.is_managed():
            raise PermissionError("installation gérée : configuration en lecture seule")
        partial = {"plugins": {"entries": {status["plugin_id"]: {"settings": {
            "extra_tools": value}}}}}
        hermes_config.save_config(partial, merge_existing=True)
    except Exception as exc:  # installation gérée, clé verrouillée par l'admin, Hermes ancien…
        logger.info("whoosh-memory: extra_tools de codemode non modifié (%s)", exc)
        return {**status, "changed": False, "error": str(exc),
                "hint": "Ajouter à la main dans plugins.entries.codemode.settings.extra_tools : "
                        + ", ".join(status["missing"])}
    logger.info("whoosh-memory: outils ajoutés à codemode.extra_tools : %s", status["missing"])
    return {**status, "changed": True, "added": status["missing"], "missing": [],
            "extra_tools": value}


def register(ctx: Any, *, enabled: Optional[bool] = None) -> list[str]:
    """Enregistre les outils dans le registre de Hermes ; renvoie les noms enregistrés.

    Toujours enregistrés, dans un toolset éteint par défaut : le modèle ne les voit pas, et les
    capacités déclarées (``provides_tools``) restent les mêmes avec ou sans codemode. ``enabled``
    dit si codemode est activé (lu dans la configuration si ``None``) ; il décide du skill
    ``code-mode`` et de l'ajout à ``extra_tools``, pas de l'enregistrement.
    """
    if enabled is None:
        try:
            enabled = bool(codemode_status()["enabled"])
        except Exception:
            enabled = False
    _codemode_at_start.append(bool(enabled))
    done = []
    for name in TOOL_NAMES:
        schema = SCHEMAS[name]
        try:
            ctx.register_tool(
                name=name, toolset=TOOLSET, schema=schema, handler=HANDLERS[name],
                description=schema["description"], emoji="🔎",
                default_platforms=DEFAULT_PLATFORMS,
            )
            done.append(name)
            if name not in _registered:
                _registered.append(name)
        except TypeError:  # Hermes sans default_platforms : on n'expose pas en double
            logger.debug("whoosh-memory: register_tool sans default_platforms, %s ignoré", name)
            break
        except Exception as exc:
            logger.debug("whoosh-memory: outil codemode %s non enregistré: %s", name, exc)
    write_runtime()
    return done
