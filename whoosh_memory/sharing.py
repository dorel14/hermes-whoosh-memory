"""Partage entre agents (profils Hermes) : collections, faits et entités.

Le partage se décide chez le propriétaire, en un seul réglage, depuis son tableau de bord :
``shares`` (config.json), « quoi à qui » ::

    {"default": ["coll:maison", "facts"], "bob": ["coll:recettes", "entities"]}

Un agent B voit une collection de A, en lecture seule, sous le nom ``A/collection``, si
``shares[B]`` contient ``coll:<collection>``. Une collection privée n'est jamais partagée. Rien
n'est copié : B lit l'index de A. Le rappel automatique de B ne les utilise pas ; seuls les outils
de recherche le font, et chaque accès est écrit dans le journal de A (:mod:`access_log`).

``facts`` et ``entities`` ouvrent les faits et les entités de A à B, en lecture seule : B les lit
dans la base de A, ouverte en lecture seule, filtrés par ses propres règles de visibilité
(conversation, auteur) ; chaque accès est écrit dans le journal de A.

Ancien format (avant ``shares``) : ``share_with`` (agents), drapeau ``shared`` des collections du
registre, ``share_facts`` et ``share_entities``. Il est lu tant que ``shares`` n'existe pas, et
converti par :func:`shares_of`.

Les profils viennent de Hermes (``hermes_cli.profiles``) ; hors de Hermes, aucun partage.
"""

from __future__ import annotations

import json
import logging
import time
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger(__name__)

_CACHE_SECONDS = 30.0


def _profiles_mod() -> Any:
    try:
        from hermes_cli import profiles
    except Exception:  # hors de Hermes (tests, CLI) : pas de profils
        return None
    return profiles


def profile_name(home: Path) -> str:
    """Nom du profil Hermes servi depuis ``home`` (``default`` pour la racine)."""
    home = Path(home).expanduser().resolve(strict=False)
    mod = _profiles_mod()
    if mod is not None:
        try:
            for name in mod.list_profile_names():
                if Path(mod.get_profile_dir(name)).expanduser().resolve(strict=False) == home:
                    return name
        except Exception as exc:
            logger.debug("whoosh-memory: profils illisibles : %s", exc)
    return home.name if home.parent.name == "profiles" else "default"


def profiles(exclude: Optional[Path] = None) -> dict[str, Path]:
    """Profils Hermes vivants ``{nom: dossier}``, sans celui de ``exclude``."""
    mod = _profiles_mod()
    if mod is None:
        return {}
    skip = Path(exclude).expanduser().resolve(strict=False) if exclude else None
    out: dict[str, Path] = {}
    try:
        for name in mod.list_profile_names():
            path = Path(mod.get_profile_dir(name)).expanduser()
            if skip is None or path.resolve(strict=False) != skip:
                out[name] = path
    except Exception as exc:
        logger.debug("whoosh-memory: profils illisibles : %s", exc)
    return out


def _read_json(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


FACTS, ENTITIES = "facts", "entities"
_COLL = "coll:"


def share_with(config: dict[str, Any]) -> list[str]:
    """Ancien format : agents avec qui partager (lu seulement pour la conversion)."""
    raw = config.get("share_with") or []
    if isinstance(raw, str):
        raw = raw.replace(";", ",").split(",")
    return sorted({str(x).strip() for x in raw if str(x).strip()})


def _legacy_names(registry: dict[str, Any]) -> list[str]:
    return sorted(n for n, e in registry.items()
                  if isinstance(e, dict) and e.get("shared") and not e.get("private"))


def shares_of(config: dict[str, Any], registry: Optional[dict[str, Any]] = None
              ) -> dict[str, list[str]]:
    """« Quoi à qui » : ``{agent: [items]}``, items ``coll:<nom>``, ``facts``, ``entities``.

    Lit ``shares`` ; à défaut, convertit l'ancien format (``share_with`` + drapeau ``shared`` des
    collections + ``share_facts`` / ``share_entities``), d'où ``registry``."""
    raw = config.get("shares")
    legacy_keys = any(config.get(k) for k in ("share_with", "share_facts", "share_entities"))
    # ``shares`` vide (valeur par défaut) + ancien format présent : l'ancien format fait foi.
    if isinstance(raw, dict) and (raw or not legacy_keys):
        out: dict[str, list[str]] = {}
        for agent, items in raw.items():
            name = str(agent).strip()
            if not name or not isinstance(items, list):
                continue
            kept = sorted({str(i) for i in items if valid_item(str(i))})
            if kept:
                out[name] = kept
        return out
    legacy = [_COLL + n for n in _legacy_names(registry or {})]
    if config.get("share_facts"):
        legacy.append(FACTS)
    if config.get("share_entities"):
        legacy.append(ENTITIES)
    return {a: sorted(legacy) for a in share_with(config)} if legacy else {}


def valid_item(item: str) -> bool:
    return item in (FACTS, ENTITIES) or (item.startswith(_COLL) and len(item) > len(_COLL))


def collections_in(items: list[str], registry: dict[str, Any]) -> list[str]:
    """Collections d'une liste d'items qui existent encore et ne sont pas privées."""
    names = {i[len(_COLL):] for i in items if i.startswith(_COLL)}
    return sorted(n for n in names
                  if isinstance(registry.get(n), dict) and not registry[n].get("private"))


def incoming(home: Path) -> list[dict[str, Any]]:
    """Ce que les autres agents partagent avec celui de ``home`` :
    ``[{"agent", "home", "collections": [noms], "facts": bool, "entities": bool}]``."""
    me = profile_name(home)
    out = []
    for name, other in profiles(exclude=home).items():
        data_dir = other / "whoosh-memory"
        registry = _read_json(data_dir / "collections" / "registry.json")
        items = shares_of(_read_json(data_dir / "config.json"), registry).get(me, [])
        if not items:
            continue
        names = collections_in(items, registry)
        has_db = (data_dir / "facts.db").is_file()
        facts_on = has_db and FACTS in items
        entities_on = has_db and ENTITIES in items
        if names or facts_on or entities_on:
            out.append({"agent": name, "home": other, "collections": names,
                        "facts": facts_on, "entities": entities_on})
    return out


def rename_everywhere(old: str, new: str) -> list[str]:
    """Remplace l'agent ``old`` par ``new`` dans le partage de chaque agent (``shares``, converti
    depuis l'ancien format au passage). Renvoie les agents dont la configuration a changé."""
    if not old or not new or old == new:
        return []
    changed = []
    mod = _profiles_mod()
    homes: dict[str, Path] = {}
    if mod is not None:
        for name in mod.list_profile_names():
            homes[name] = Path(mod.get_profile_dir(name)).expanduser()
    for name, home in homes.items():
        data_dir = home / "whoosh-memory"
        path = data_dir / "config.json"
        data = _read_json(path)
        current = shares_of(data, _read_json(data_dir / "collections" / "registry.json"))
        if old not in current:
            continue
        items = current.pop(old)
        current[new] = sorted(set(current.get(new, [])) | set(items))
        data["shares"] = current
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(path)
        changed.append(name)
    return changed


class SharedCollections:
    """Collections partagées avec un agent, en lecture seule, rafraîchies toutes les 30 s."""

    def __init__(self, home: Path) -> None:
        self.home = Path(home)
        self.me = profile_name(home)
        self._at = 0.0
        self._sources: list[dict[str, Any]] = []
        self._colls: dict[str, Any] = {}

    def sources(self) -> list[dict[str, Any]]:
        if time.monotonic() - self._at > _CACHE_SECONDS:
            self._sources = incoming(self.home)
            self._at = time.monotonic()
        return self._sources

    def names(self) -> list[str]:
        """Noms qualifiés ``agent/collection``."""
        return [f"{s['agent']}/{n}" for s in self.sources() for n in s["collections"]]

    def resolve(self, qualified: str) -> Optional[tuple[dict[str, Any], str, Any]]:
        """``(source, collection, Collections)`` pour un nom qualifié encore partagé."""
        agent, _, name = qualified.partition("/")
        for src in self.sources():
            if src["agent"] == agent and name in src["collections"]:
                return src, name, self._collections(src)
        return None

    def fact_stores(self) -> list[tuple[dict[str, Any], Any]]:
        """``[(source, FactStore en lecture seule)]`` des agents qui partagent leurs faits."""
        from .facts import FactStore

        return [(src, self._store("facts", src, FactStore)) for src in self.sources()
                if src.get("facts")]

    def entity_stores(self) -> list[tuple[dict[str, Any], Any]]:
        """``[(source, EntityStore en lecture seule)]`` des agents qui partagent leurs entités."""
        from .entities import EntityStore

        return [(src, self._store("entities", src, EntityStore)) for src in self.sources()
                if src.get("entities")]

    def _store(self, kind: str, src: dict[str, Any], cls: Any) -> Any:
        key = f"{kind}:{src['home']}"
        if key not in self._colls:
            self._colls[key] = cls(Path(src["home"]) / "whoosh-memory" / "facts.db", readonly=True)
        return self._colls[key]

    def _collections(self, src: dict[str, Any]) -> Any:
        key = str(src["home"])
        if key not in self._colls:
            from .collections import Collections

            self._colls[key] = Collections(Path(src["home"]) / "whoosh-memory" / "collections",
                                           allowed_roots=[])
        return self._colls[key]

    def invalidate(self) -> None:
        self._at = 0.0


__all__ = ["ENTITIES", "FACTS", "SharedCollections", "collections_in", "incoming", "profile_name",
           "profiles", "rename_everywhere", "share_with", "shares_of", "valid_item"]
