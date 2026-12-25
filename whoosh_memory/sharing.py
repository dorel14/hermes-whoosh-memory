"""Partage de collections entre agents (profils Hermes), étape 6.

Le partage se décide chez le propriétaire, en deux réglages, depuis son tableau de bord :

- ``share_with`` (config.json) : les agents (noms de profils Hermes) avec qui il partage ;
- ``shared`` (registre des collections) : les collections partagées.

Un agent B voit une collection de A, en lecture seule, sous le nom ``A/collection``, si A liste
B dans ``share_with`` et a marqué la collection ``shared``. Une collection privée n'est jamais
partagée. Rien n'est copié : B lit l'index de A. Le rappel automatique de B ne les utilise pas ;
seuls les outils de recherche le font, et chaque accès est écrit dans le journal de A
(:mod:`access_log`).

Faits et entités (au choix du propriétaire) : ``share_facts`` et ``share_entities`` (config.json,
désactivés par défaut) ouvrent ses faits et ses entités, en lecture seule, aux mêmes agents. B les
lit dans la base de A, ouverte en lecture seule, filtrés par ses propres règles de visibilité
(conversation, auteur) ; chaque accès est écrit dans le journal de A.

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


def share_with(config: dict[str, Any]) -> list[str]:
    raw = config.get("share_with") or []
    if isinstance(raw, str):
        raw = raw.replace(";", ",").split(",")
    return sorted({str(x).strip() for x in raw if str(x).strip()})


def shares_facts(config: dict[str, Any]) -> bool:
    return bool(config.get("share_facts"))


def shares_entities(config: dict[str, Any]) -> bool:
    return bool(config.get("share_entities"))


def shared_names(registry: dict[str, Any]) -> list[str]:
    """Collections partageables d'un registre : marquées ``shared`` et pas privées."""
    return sorted(n for n, e in registry.items()
                  if isinstance(e, dict) and e.get("shared") and not e.get("private"))


def incoming(home: Path) -> list[dict[str, Any]]:
    """Ce que les autres agents partagent avec celui de ``home`` :
    ``[{"agent", "home", "collections": [noms], "facts": bool, "entities": bool}]``."""
    me = profile_name(home)
    out = []
    for name, other in profiles(exclude=home).items():
        data_dir = other / "whoosh-memory"
        config = _read_json(data_dir / "config.json")
        if me not in share_with(config):
            continue
        names = shared_names(_read_json(data_dir / "collections" / "registry.json"))
        has_db = (data_dir / "facts.db").is_file()
        facts_on = has_db and shares_facts(config)
        entities_on = has_db and shares_entities(config)
        if names or facts_on or entities_on:
            out.append({"agent": name, "home": other, "collections": names,
                        "facts": facts_on, "entities": entities_on})
    return out


def rename_everywhere(old: str, new: str) -> list[str]:
    """Remplace ``old`` par ``new`` dans le ``share_with`` de chaque agent. Renvoie les agents
    dont la configuration a changé."""
    if not old or not new or old == new:
        return []
    changed = []
    mod = _profiles_mod()
    homes: dict[str, Path] = {}
    if mod is not None:
        for name in mod.list_profile_names():
            homes[name] = Path(mod.get_profile_dir(name)).expanduser()
    for name, home in homes.items():
        path = home / "whoosh-memory" / "config.json"
        data = _read_json(path)
        current = share_with(data)
        if old not in current:
            continue
        data["share_with"] = sorted({new if n == old else n for n in current})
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


__all__ = ["SharedCollections", "incoming", "profile_name", "profiles", "rename_everywhere",
           "share_with", "shared_names", "shares_entities", "shares_facts"]
