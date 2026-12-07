"""Fournisseur de mémoire ``whoosh-memory`` pour Hermes Agent.

Implémente ``agent.memory_provider.MemoryProvider`` au-dessus d'un index
whoosh-ng local (repli BM25 pur Python si whoosh-ng est absent).

Contrat respecté (voir docs/HERMES_CONTRACT.md) :

- tous les chemins dérivent du ``hermes_home`` reçu par ``initialize()`` ;
  rien n'est gardé au niveau du module ou de la classe (isolation des profils) ;
- ``sync_turn()`` ne bloque pas : les écritures passent par une file traitée
  par un unique thread créé avec ``spawn_context_thread`` ;
- aucune écriture automatique quand ``agent_context`` n'est pas ``primary``
  (cron, sous-agent, flush) ;
- ``handle_tool_call()`` renvoie toujours une chaîne JSON, erreurs comprises.
"""

from __future__ import annotations

import hashlib
import json
import logging
import queue
import re
import threading
import time
import uuid
from dataclasses import asdict
from pathlib import Path
from typing import Any, Callable, Optional

from agent.memory_provider import (
    MemoryProvider,
    RecallStatus,
    is_trivial_prompt,
    spawn_context_thread,
)

from . import code_tools, vision
from .collections import CollectionError, Collections
from .config import load_config
from .photo_jobs import make_describer
from .progress import Progress
from .search import _meta_matches, whoosh_search
from .skills_index import SkillsIndex, default_disabled_skills, default_skills_dirs
from .tools import whoosh_add, whoosh_forget, whoosh_open, whoosh_stats
from .veille_index import VeilleIndex

logger = logging.getLogger(__name__)

__all__ = ["WhooshMemoryProvider", "register", "PROVIDER_NAME"]

PROVIDER_NAME = "whoosh-memory"

#: Délai maximal d'attente du thread d'écriture (flush / arrêt), en secondes.
_FLUSH_TIMEOUT = 10.0

#: Intervalle minimal entre deux vérifications de fraîcheur de l'index des skills.
_SKILLS_CHECK_INTERVAL = 5.0


BUNDLED_SKILLS = {
    "memoire": "Retrouver le passé des conversations et mémoriser une information durable.",
    "collections": "Créer, alimenter et interroger des index dédiés à des dossiers de fichiers.",
    "photos": "Indexer des photos décrites par un modèle de vision et les retrouver par critères.",
    "veille": "Enregistrer et retrouver des sources de veille (souvent depuis une tâche cron).",
    "recherche-skills": "Trouver le bon skill et la bonne section via l'index des skills.",
    "diagnostic": "Vérifier l'état de whoosh-memory et configurer ou dépanner le modèle de vision.",
    "code-mode": "Regrouper appels MCP et recherches dans un script codemode pour économiser.",
}


def register(ctx) -> None:
    """Point d'entrée appelé par Hermes : enregistre une NOUVELLE instance, et la tâche
    auxiliaire du backend vision ``hermes`` (si cette version de Hermes la prend en charge)."""
    ctx.register_memory_provider(WhooshMemoryProvider())
    try:
        vision.register_aux_task(ctx)
    except Exception as exc:  # une version de Hermes sans tâches auxiliaires de plugin
        logger.debug("whoosh-memory: tâche auxiliaire vision non enregistrée: %s", exc)
    codemode_on = False
    try:  # outils sans état pour le plugin codemode, seulement s'il est activé
        code_tools.register(ctx)
        codemode_on = code_tools.codemode_active()
    except Exception as exc:
        logger.debug("whoosh-memory: outils codemode non enregistrés: %s", exc)
    for name, description in BUNDLED_SKILLS.items():
        if name == "code-mode" and not codemode_on:
            continue  # sans codemode, ce skill ne servirait à rien
        skill_md = Path(__file__).parent / "skills" / name / "SKILL.md"
        try:  # résolu comme « whoosh-memory:<nom> » par skill_view
            ctx.register_skill(name, skill_md, description=description)
        except Exception as exc:
            logger.debug("whoosh-memory: skill %r non enregistré: %s", name, exc)


_CODEMODE_SYNCED: set[str] = set()

_COMPACT_DESCRIPTIONS = {
    "whoosh_search": (
        "Cherche dans la mémoire locale (conversations, notes). Skill whoosh-memory:memoire."
    ),
    "whoosh_open": "Lit un document de la mémoire par id ou path, page par page.",
    "whoosh_add": "Mémorise une note.",
    "whoosh_forget": "Supprime un document par id (ou tous ceux d'un path).",
    "whoosh_skill_search": "Cherche le skill et la section utiles, puis skill_view.",
    "whoosh_reindex": "Réindexe les skills (full=true : tout).",
    "whoosh_vision_test": "Teste le modèle de vision sur une image locale.",
    "whoosh_vision_mcp_list": "Serveurs MCP de Hermes ; avec server, leurs outils et paramètres.",
    "whoosh_collections": (
        "Collections (index dédiés) : list, create, update, index, drop (confirm = nom). "
        "Skills whoosh-memory:collections et whoosh-memory:photos."
    ),
    "whoosh_collection_add": "Dépose un contenu dans une collection (même path : remplace).",
    "whoosh_collection_search": (
        "Cherche dans les collections ; where filtre les champs des photos (query facultatif)."
    ),
    "whoosh_veille_add": (
        "Enregistre une source de veille (une URL = une fiche). Skill whoosh-memory:veille."
    ),
    "whoosh_veille_search": "Cherche dans la veille (récentes favorisées).",
    "whoosh_stats": "État et taille de la mémoire locale.",
}
_KEEP_PARAM_DESCRIPTIONS = {"where", "photo_schema", "since", "until"}


def _compact_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """Même outil, texte réduit : description courte, descriptions de paramètres retirées sauf
    celles qui fixent un format."""
    out = dict(schema)
    out["description"] = _COMPACT_DESCRIPTIONS.get(schema["name"], schema["description"])
    params = dict(schema.get("parameters") or {})
    props = {}
    for key, spec in (params.get("properties") or {}).items():
        spec = dict(spec)
        if key not in _KEEP_PARAM_DESCRIPTIONS:
            spec.pop("description", None)
        props[key] = spec
    params["properties"] = props
    out["parameters"] = params
    return out


def _memory_doc_id(target: str, content: str) -> str:
    """Identifiant stable d'une entrée MEMORY.md / USER.md (dérivé du contenu)."""
    digest = hashlib.sha256(content.strip().encode("utf-8")).hexdigest()[:20]
    return f"memory:{target}:{digest}"


class WhooshMemoryProvider(MemoryProvider):
    """Mémoire locale hybride (BM25 + vecteurs optionnels) sur whoosh-ng."""

    def __init__(self) -> None:
        self._hermes_home: Optional[Path] = None
        self._data_dir: Optional[Path] = None
        self._index_dir: Optional[Path] = None
        self._config: dict[str, Any] = {}
        self._session_id = ""
        self._writes_enabled = False
        self._initialized = False
        self._last_recall_count: Optional[int] = None
        # Un seul verrou pour toutes les opérations d'index (lecture et écriture) :
        # whoosh n'autorise qu'un writer à la fois.
        self._index_lock = threading.Lock()
        # Index dédié aux skills : verrou séparé, scans incrémentaux.
        self._skills: Optional[SkillsIndex] = None
        self._skills_lock = threading.Lock()
        self._skills_checked_at = 0.0
        # Index dédié à la veille : alimenté par un agent (souvent un cron du même profil).
        self._veille: Optional[VeilleIndex] = None
        self._veille_lock = threading.Lock()
        self._platform = ""
        # Collections : index nommés créés à la demande (admin ou agent autorisé).
        self._collections: Optional[Collections] = None
        self._collections_lock = threading.Lock()
        self._photo_jobs: dict[str, threading.Thread] = {}
        self._photo_jobs_lock = threading.Lock()
        self._agent_context = "primary"
        self._user_id = ""
        self._turn_author_id = ""
        self._turn_author_name = ""
        # Conversation (gateway) : fixe pour une instance, l'auteur change à chaque tour.
        self._chat: dict[str, str] = {}
        self._scope = ""
        self._queue: "queue.Queue[Optional[Callable[[], None]]]" = queue.Queue()
        self._worker: Optional[threading.Thread] = None

    # -- identité / disponibilité --------------------------------------------

    @property
    def name(self) -> str:
        return PROVIDER_NAME

    def is_available(self) -> bool:
        """Toujours disponible : whoosh-ng si présent, sinon BM25 pur. Aucun réseau."""
        return True

    # -- cycle de vie ---------------------------------------------------------

    def initialize(self, session_id: str, **kwargs) -> None:
        hermes_home = kwargs.get("hermes_home")
        if not hermes_home:
            raise ValueError("whoosh-memory: initialize() requiert hermes_home")
        self._hermes_home = Path(hermes_home)
        self._data_dir = self._hermes_home / PROVIDER_NAME
        self._index_dir = self._data_dir / "index"
        self._index_dir.mkdir(parents=True, exist_ok=True)
        self._config = load_config(self._data_dir / "config.json")
        self._session_id = session_id or ""
        agent_context = kwargs.get("agent_context") or "primary"
        self._platform = str(kwargs.get("platform") or "")
        self._agent_context = str(agent_context)
        self._user_id = str(kwargs.get("user_id") or "")
        self._chat = {
            key: str(kwargs.get(key) or "")
            for key in ("chat_id", "chat_name", "chat_type", "thread_id", "user_name")
        }
        self._scope = str(kwargs.get("gateway_session_key") or "") or ":".join(
            part
            for part in (self._platform or "local", self._chat["chat_id"] or self._session_id,
                         self._chat["thread_id"])
            if part
        )
        self._writes_enabled = agent_context == "primary"
        if self._writes_enabled:
            self._worker = spawn_context_thread(self._drain, name="whoosh-memory-writer")
            self._worker.start()
        if self._config.get("skills_index", True):
            try:
                self._skills = SkillsIndex(
                    self._data_dir / "skills",
                    default_skills_dirs(self._hermes_home),
                    disabled=default_disabled_skills,
                    max_file_kb=int(self._config.get("skills_max_file_kb", 256)),
                )
            except Exception as exc:  # whoosh-ng absent : l'index des skills est désactivé
                logger.warning("whoosh-memory: index des skills indisponible: %s", exc)
                self._skills = None
            if self._skills is not None:
                self._submit(self._refresh_skills, lock=self._skills_lock)
        roots = [self._hermes_home, *[
            Path(r).expanduser() for r in _csv(self._config.get("collections_allowed_roots"))
        ]]
        try:
            self._collections = Collections(
                self._data_dir / "collections",
                allowed_roots=roots,
                max_file_mb=float(self._config.get("collections_max_file_mb", 20)),
                max_files=int(self._config.get("collections_max_files", 20000)),
            )
        except Exception as exc:
            logger.warning("whoosh-memory: collections indisponibles: %s", exc)
            self._collections = None
        if self._config.get("veille_index", True):
            try:
                self._veille = VeilleIndex(
                    self._data_dir / "veille",
                    half_life_days=float(self._config.get("veille_half_life_days", 30)),
                )
            except Exception as exc:
                logger.warning("whoosh-memory: index de veille indisponible: %s", exc)
                self._veille = None
            max_age = float(self._config.get("veille_max_age_days", 180) or 0)
            if self._veille is not None and max_age > 0:
                veille = self._veille
                self._submit(lambda: veille.purge(max_age), lock=self._veille_lock)
        self._initialized = True
        if self._writes_enabled:
            self._sync_codemode()
        logger.info(
            "whoosh-memory: initialisé (context=%s, index=%s)", agent_context, self._index_dir
        )

    def shutdown(self) -> None:
        if self._worker is not None:
            self._queue.put(None)  # sentinelle d'arrêt
            self._worker.join(timeout=_FLUSH_TIMEOUT)
            self._worker = None
        self._initialized = False

    def on_session_end(self, messages: list[dict[str, Any]]) -> None:
        self._flush()

    def on_session_switch(
        self,
        new_session_id: str,
        *,
        parent_session_id: str = "",
        reset: bool = False,
        rewound: bool = False,
        **kwargs,
    ) -> None:
        if reset:
            self._flush()
        self._session_id = new_session_id or ""

    def on_turn_start(self, turn_number: int, message: str, **kwargs) -> None:
        """Retient l'auteur du tour (sessions partagées : il change d'un tour à l'autre)."""
        self._turn_author_id = str(kwargs.get("author_id") or "")
        self._turn_author_name = str(kwargs.get("author_name") or "")

    # -- métadonnées et confidentialité -----------------------------------------

    def _is_shared_chat(self) -> bool:
        """Groupe, canal ou fil : plusieurs personnes lisent les réponses."""
        chat_type = self._chat.get("chat_type", "").lower()
        return chat_type not in ("", "dm", "private", "direct") or bool(self._chat.get("thread_id"))

    def _meta(self, *, author_id: str = "", author_name: str = "", scope: str = "") -> dict:
        author_id = author_id or self._turn_author_id or self._user_id
        author_name = author_name or self._turn_author_name or self._chat.get("user_name", "")
        return {
            "platform": self._platform,
            "session_id": self._session_id,
            "chat_id": self._chat.get("chat_id", ""),
            "chat_type": self._chat.get("chat_type", ""),
            "thread_id": self._chat.get("thread_id", ""),
            "chat_name": self._chat.get("chat_name", ""),
            "scope": scope or self._scope,
            "author_id": author_id,
            "author_name": author_name,
            "author_key": author_name.strip().lower(),
            "user_id": self._user_id,
            "created_at": int(time.time()),
        }

    def _visibility(self) -> Optional[dict]:
        """Filtre des souvenirs visibles dans ce contexte (``None`` : tout).

        - conversation partagée (groupe, canal, fil) : uniquement ce qui a été dit **ici** —
          même pour un admin, puisque tout le groupe lit la réponse ;
        - conversation privée ou locale : un admin voit tout ; un autre utilisateur ne voit
          que ses propres échanges et ce qui a été dit dans cette conversation.
        ``recall_scope = all`` désactive ces règles (comportement d'avant la v0.9).
        """
        if str(self._config.get("recall_scope", "auto")).lower() == "all":
            return None
        if self._is_shared_chat():
            return {"eq": {"scope": self._scope}}
        if self._is_admin():
            return None
        ids = {self._turn_author_id, self._user_id} - {""}
        return {"any": [("scope", self._scope), *[(f, i) for i in ids
                                                   for f in ("author_id", "user_id")]]}

    def _visible(self, meta: dict) -> bool:
        rule = self._visibility()
        return rule is None or _meta_matches(meta or {}, rule)

    # -- droits ------------------------------------------------------------------

    def _is_admin(self) -> bool:
        """Utilisateur admin : session locale (CLI, TUI, desktop) ou identifiant listé."""
        if self._platform in _csv(self._config.get("admin_platforms", "cli,tui,desktop")):
            return True
        admins = set(_csv(self._config.get("admin_user_ids")))
        ids = {self._turn_author_id, self._user_id} - {""}
        return bool(admins & ids)

    def _can_manage_collections(self) -> bool:
        """Admin, ou agent autorisé (contexte listé, ex. cron) : il a reçu ces outils exprès."""
        contexts = _csv(self._config.get("collections_manager_contexts", "cron,subagent"))
        return self._is_admin() or self._agent_context in contexts

    def _visible_collections(self) -> list[str]:
        if self._collections is None:
            return []
        manager = self._can_manage_collections()
        out = []
        for name in self._collections.names():
            try:
                if manager or not self._collections.get(name).get("private"):
                    out.append(name)
            except CollectionError:
                continue
        return out

    # -- file d'écriture (thread unique) ---------------------------------------

    def _drain(self) -> None:
        while True:
            item = self._queue.get()
            try:
                if item is None:
                    return
                job, lock = item
                if lock is None:
                    job()
                else:
                    with lock:
                        job()
            except Exception as exc:  # une écriture ratée ne doit jamais tuer le thread
                logger.warning("whoosh-memory: écriture échouée: %s", exc)
            finally:
                self._queue.task_done()

    def _submit(self, job: Callable[[], None], *, lock: Any = "memory") -> None:
        """Met une écriture en file ; ``lock`` : verrou à tenir (défaut : index mémoire)."""
        if self._writes_enabled and self._worker is not None:
            self._queue.put((job, self._index_lock if lock == "memory" else lock))

    def _flush(self) -> None:
        """Attend (avec délai max) que les écritures en file soient appliquées."""
        if self._worker is None:
            return
        done = threading.Event()
        self._queue.put((done.set, None))
        done.wait(timeout=_FLUSH_TIMEOUT)

    # -- index des skills -------------------------------------------------------

    def _refresh_skills(self, *, full: bool = False) -> dict[str, int]:
        """Scan incrémental (appelant : tient ``_skills_lock``)."""
        assert self._skills is not None
        stats = self._skills.scan(
            full=full, progress=Progress(self._data_dir, "skills", "Index des skills")
        )
        self._skills_checked_at = time.monotonic()
        if stats.get("indexed") or stats.get("removed"):
            logger.info("whoosh-memory: skills réindexés %s", stats)
        return stats

    def _ensure_skills_fresh(self) -> None:
        """Avant une recherche : rescan rapide (au plus toutes les 5 s), en contexte primary."""
        if not self._writes_enabled or self._skills is None:
            return
        if time.monotonic() - self._skills_checked_at < _SKILLS_CHECK_INTERVAL:
            return
        try:
            self._refresh_skills()
        except Exception as exc:  # index verrouillé par un autre process : on garde l'existant
            logger.debug("whoosh-memory: rafraîchissement des skills ignoré: %s", exc)

    # -- prompt / rappel --------------------------------------------------------

    def system_prompt_block(self) -> str:
        block = (
            "Une mémoire locale whoosh-memory indexe les conversations passées et les "
            "entrées de mémoire. Utilise whoosh_search pour y retrouver une information "
            "ancienne, puis whoosh_open pour lire un résultat en entier."
        )
        names = self._visible_collections()
        if names and self._collections is not None:
            lines = []
            for name in names[:12]:
                try:
                    entry = self._collections.get(name)
                    line = f"- {name} : {entry['description'][:160]}"
                    if entry.get("kind") == "photos":
                        champs = ", ".join(f["name"] for f in entry.get("fields") or [])
                        line += f" (photos ; filtres where : {champs})"
                    lines.append(line)
                except CollectionError:
                    continue
            block += (
                "\nCollections dédiées (cherche-y avec whoosh_collection_search) :\n"
                + "\n".join(lines)
            )
        return block

    def prefetch(self, query: str, *, session_id: str = "") -> str:
        self._last_recall_count = None
        if not self._initialized or is_trivial_prompt(query):
            return ""
        top_k = int(self._config.get("prefetch_top_k", 3))
        max_chars = int(self._config.get("prefetch_max_chars", 3000))
        blocks: list[str] = []
        count = 0
        try:
            with self._index_lock:
                hits = whoosh_search(
                    str(self._index_dir), query, top_k=top_k, filters=self._visibility()
                )
        except Exception as exc:  # le rappel ne doit jamais bloquer un tour
            logger.debug("whoosh-memory: prefetch échoué: %s", exc)
            hits = []
        lines = ["Contexte retrouvé dans la mémoire locale (whoosh-memory) :"]
        used = len(lines[0])
        for hit in hits:
            label = _hit_label(hit.meta)
            snippet = _TAG_RE.sub("", hit.snippet or "").strip()
            line = f"- [{hit.doc_id}]{label} {hit.title}: {snippet}"
            if used + len(line) > max_chars:
                break
            lines.append(line)
            used += len(line)
            count += 1
        if len(lines) > 1:
            blocks.append("\n".join(lines))
        veille_block, veille_count = self._prefetch_veille(query)
        if veille_block:
            blocks.append(veille_block)
            count += veille_count
        coll_block, coll_count = self._prefetch_collections(query)
        if coll_block:
            blocks.append(coll_block)
            count += coll_count
        if not count:
            return ""
        self._last_recall_count = count
        return "\n\n".join(blocks)

    def _prefetch_collections(self, query: str) -> tuple[str, int]:
        """Extraits des collections marquées ``recall`` (bloc à part, budget séparé)."""
        if self._collections is None:
            return "", 0
        try:
            names = [
                n for n in self._visible_collections()
                if self._collections.get(n).get("recall")
                and self._collections.get(n).get("kind") != "photos"
            ]
            if not names:
                return "", 0
            with self._collections_lock:
                hits = self._collections.search(
                    query, names=names, limit=int(self._config.get("collections_prefetch_top_k", 2))
                )
        except Exception as exc:
            logger.debug("whoosh-memory: prefetch collections échoué: %s", exc)
            return "", 0
        budget = int(self._config.get("collections_prefetch_max_chars", 1500))
        lines = ["Extraits de collections (whoosh-memory) :"]
        used = len(lines[0])
        for hit in hits:
            line = f"- [{hit['collection']}] {hit['title']} : {hit['snippet'][:400]}"
            if used + len(line) > budget:
                break
            lines.append(line)
            used += len(line)
        n = len(lines) - 1
        return ("\n".join(lines), n) if n else ("", 0)

    def _prefetch_veille(self, query: str) -> tuple[str, int]:
        """Fiches de veille récentes et pertinentes (option, budget de caractères séparé)."""
        if self._veille is None or not self._config.get("veille_prefetch", False):
            return "", 0
        try:
            with self._veille_lock:
                items = self._veille.search(
                    query,
                    since_days=float(self._config.get("veille_prefetch_days", 30)) or None,
                    limit=int(self._config.get("veille_prefetch_top_k", 2)),
                )
        except Exception as exc:
            logger.debug("whoosh-memory: prefetch veille échoué: %s", exc)
            return "", 0
        budget = int(self._config.get("veille_prefetch_max_chars", 1200))
        lines = ["Veille récente (whoosh-memory) :"]
        used = len(lines[0])
        for item in items:
            date = item.get("published_at") or item.get("last_seen")
            line = f"- {item['title']} ({item['source']}, {date}) : {item['summary'][:300]}"
            if used + len(line) > budget:
                break
            lines.append(line)
            used += len(line)
        n = len(lines) - 1
        return ("\n".join(lines), n) if n else ("", 0)

    def recall_status(self) -> Optional[RecallStatus]:
        if not self._last_recall_count:
            return None
        return RecallStatus(provider_label=PROVIDER_NAME, count=self._last_recall_count)

    # -- écritures automatiques -------------------------------------------------

    def sync_turn(
        self,
        user_content: str,
        assistant_content: str,
        *,
        session_id: str = "",
        messages: Optional[list[dict[str, Any]]] = None,
        turn_author: Optional[dict[str, Any]] = None,
    ) -> None:
        if not self._config.get("index_sessions", True):
            return
        text = f"Utilisateur : {user_content or ''}\nAssistant : {assistant_content or ''}"
        if not (user_content or assistant_content):
            return
        sid = session_id or self._session_id
        doc_id = f"turn:{sid}:{uuid.uuid4().hex[:12]}"
        index_dir = str(self._index_dir)
        author = turn_author or {}
        meta = self._meta(
            author_id=str(author.get("id") or ""), author_name=str(author.get("name") or "")
        )
        meta["session_id"] = sid
        where = meta["chat_name"] or meta["platform"] or "conversation"
        title = f"{where} — {meta['author_name']}" if meta["author_name"] else where
        self._submit(
            lambda: whoosh_add(
                index_dir,
                id=doc_id,
                path=f"session:{sid}",
                title=title,
                content=text,
                type="session_turn",
                meta=meta,
            )
        )

    def on_memory_write(
        self,
        action: str,
        target: str,
        content: str,
        metadata: Optional[dict[str, Any]] = None,
    ) -> None:
        """Reflète une écriture de la mémoire intégrée (add | replace | remove)."""
        previous = (metadata or {}).get("previous_content") or ""
        index_dir = str(self._index_dir)
        path = f"memory:{target}"
        title = "Profil utilisateur" if target == "user" else "Mémoire"
        # La mémoire intégrée (MEMORY.md / USER.md) est celle du profil : portée « global ».
        meta = self._meta(scope="global")

        def job() -> None:
            if action in ("replace", "remove"):
                old = previous or (content if action == "remove" else "")
                if old:
                    whoosh_forget(index_dir, id=_memory_doc_id(target, old))
            if action in ("add", "replace") and content:
                whoosh_add(
                    index_dir,
                    id=_memory_doc_id(target, content),
                    path=path,
                    title=title,
                    content=content,
                    type="memory",
                    meta=meta,
                )

        self._submit(job)

    # -- outils -------------------------------------------------------------------

    def get_tool_schemas(self) -> list[dict[str, Any]]:
        """Outils exposés ; profil ``compact`` (défaut) : descriptions courtes, détails dans les
        skills fournis, outils de diagnostic et d'écriture de veille seulement là où ils servent."""
        schemas = self._full_tool_schemas()
        profile = str(self._config.get("tools_profile", "compact")).lower()
        if profile == "full":
            return schemas
        hidden = set()
        # Avant initialize(), Hermes construit la table de routage (add_provider) : tout déclarer,
        # puis ne montrer au modèle (après initialize) que les outils utiles à ce contexte.
        if not self._initialized:
            return [_compact_schema(schema) for schema in schemas]
        if not self._diagnostic_tools_visible():
            hidden |= {"whoosh_vision_test", "whoosh_vision_mcp_list", "whoosh_reindex"}
        if not self._veille_writer_visible():
            hidden.add("whoosh_veille_add")
        out = []
        for schema in schemas:
            if schema["name"] in hidden:
                continue
            out.append(_compact_schema(schema))
        return out

    def _sync_codemode(self) -> None:
        """codemode activé : ajoute nos outils à son ``extra_tools`` (une fois par profil et par
        processus) ; absent : mode normal, rien à faire (le statut l'explique)."""
        key = str(self._hermes_home)
        if key in _CODEMODE_SYNCED:
            return
        _CODEMODE_SYNCED.add(key)
        code_tools.write_runtime(self._hermes_home)
        if str(self._config.get("codemode_integration", "auto")).lower() != "auto":
            return
        try:
            result = code_tools.connect_codemode(
                code_tools.codemode_status(home=self._hermes_home, in_process=True)
            )
        except Exception as exc:
            logger.debug("whoosh-memory: intégration codemode échouée: %s", exc)
            return
        if result.get("changed"):
            logger.info("whoosh-memory: codemode détecté, outils %s ajoutés (prochain appel "
                        "codemode)", ", ".join(result["added"]))
        elif not result.get("enabled"):
            logger.info("whoosh-memory: codemode absent, mode normal. %s", result.get("hint", ""))

    def _diagnostic_tools_visible(self) -> bool:
        mode = str(self._config.get("diagnostic_tools", "auto")).lower()
        if mode in ("always", "on", "true"):
            return True
        if mode in ("never", "off", "false"):
            return False
        admin_platforms = _csv(self._config.get("admin_platforms", "cli,tui,desktop"))
        return self._platform in admin_platforms or self._agent_context == "subagent"

    def _veille_writer_visible(self) -> bool:
        if not self._config.get("veille_index", True):
            return False
        contexts = _csv(self._config.get("collections_manager_contexts", "cron,subagent"))
        admin_platforms = _csv(self._config.get("admin_platforms", "cli,tui,desktop"))
        return self._agent_context in contexts or self._platform in admin_platforms

    def _full_tool_schemas(self) -> list[dict[str, Any]]:
        return [
            {
                "name": "whoosh_search",
                "description": (
                    "Recherche plein texte (BM25) dans la mémoire locale whoosh-memory "
                    "(conversations, mémoire, notes), filtrable par plateforme, auteur et date."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {"type": "string", "description": "Texte recherché."},
                        "limit": {
                            "type": "integer",
                            "description": "Nombre de résultats (1 à 20, défaut 5).",
                            "minimum": 1,
                            "maximum": 20,
                        },
                        "platform": {
                            "type": "string",
                            "description": "telegram, discord, cli… (plateforme d'origine).",
                        },
                        "author": {"type": "string", "description": "Identifiant ou nom."},
                        "since": {"type": "string", "description": "Date AAAA-MM-JJ."},
                        "until": {"type": "string", "description": "Date AAAA-MM-JJ (incluse)."},
                        "this_chat": {
                            "type": "boolean",
                            "description": "Seulement cette conversation.",
                        },
                    },
                    "required": ["query"],
                    "additionalProperties": False,
                },
            },
            {
                "name": "whoosh_open",
                "description": "Lit un document de la mémoire par id (ou path), page par page.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "id": {"type": "string", "description": "id renvoyé par whoosh_search."},
                        "path": {"type": "string", "description": "path du document."},
                        "offset": {"type": "integer", "minimum": 0, "description": "Défaut 0."},
                        "max_chars": {
                            "type": "integer",
                            "minimum": 1,
                            "maximum": 20000,
                            "description": "Défaut 4000.",
                        },
                    },
                    "additionalProperties": False,
                },
            },
            {
                "name": "whoosh_add",
                "description": "Enregistre explicitement une note dans la mémoire locale.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "title": {"type": "string", "description": "Titre court."},
                        "content": {"type": "string", "description": "Texte à mémoriser."},
                    },
                    "required": ["content"],
                    "additionalProperties": False,
                },
            },
            {
                "name": "whoosh_forget",
                "description": "Supprime un document par id (ou tous ceux d'un path).",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "id": {"type": "string"},
                        "path": {"type": "string"},
                    },
                    "additionalProperties": False,
                },
            },
            {
                "name": "whoosh_skill_search",
                "description": (
                    "Cherche dans le contenu des skills installés (procédures, commandes, "
                    "exemples, fichiers annexes) et renvoie le skill et la section pertinents. "
                    "Ensuite, charge le skill avec skill_view."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {"type": "string", "description": "Ce que tu cherches."},
                        "limit": {"type": "integer", "minimum": 1, "maximum": 10},
                        "category": {
                            "type": "string",
                            "description": "Catégorie (dossier parent), ex. devops.",
                        },
                    },
                    "required": ["query"],
                    "additionalProperties": False,
                },
            },
            {
                "name": "whoosh_reindex",
                "description": "Réindexe un index dédié (skills). full=true reconstruit tout.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "target": {"type": "string", "enum": ["skills"]},
                        "full": {"type": "boolean"},
                    },
                    "required": ["target"],
                    "additionalProperties": False,
                },
            },
            {
                "name": "whoosh_vision_test",
                "description": (
                    "Teste le backend vision configuré sur une image locale et renvoie sa "
                    "description (légende, tags, texte visible). Sert à valider la configuration."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "path": {"type": "string", "description": "Chemin absolu de l'image."},
                    },
                    "required": ["path"],
                    "additionalProperties": False,
                },
            },
            {
                "name": "whoosh_vision_mcp_list",
                "description": (
                    "Liste les serveurs MCP déclarés dans Hermes (utilisables ou non par le "
                    "backend vision) ; avec server, liste aussi les outils de ce serveur et leurs "
                    "paramètres, pour remplir vision_mcp_tool et vision_mcp_image_arg."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {"server": {"type": "string"}},
                    "additionalProperties": False,
                },
            },
            {
                "name": "whoosh_collections",
                "description": (
                    "Gère les collections (index dédiés à un contenu précis). action=list : "
                    "collections et état ; create / update : définir nom, description, dossiers "
                    "sources, filtres ; index : (ré)indexer les sources ; drop : supprimer "
                    "(confirm = nom). Collection de photos : donner photo_schema (champs à "
                    "remplir par le modèle de vision) ; index décrit les images par lots. "
                    "Voir le skill whoosh-memory:collections."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "action": {
                            "type": "string",
                            "enum": ["list", "create", "update", "index", "drop"],
                        },
                        "name": {"type": "string"},
                        "description": {"type": "string"},
                        "paths": {"type": "array", "items": {"type": "string"}},
                        "add_paths": {"type": "array", "items": {"type": "string"}},
                        "remove_paths": {"type": "array", "items": {"type": "string"}},
                        "extensions": {"type": "array", "items": {"type": "string"}},
                        "exclude": {"type": "array", "items": {"type": "string"}},
                        "recall": {"type": "boolean"},
                        "private": {"type": "boolean"},
                        "full": {"type": "boolean"},
                        "photo_schema": {
                            "type": "object",
                            "description": (
                                "Champs d'une collection de photos : fiche d'exemple "
                                "({\"niveau\": \"soft / suggestif / nsfw\", \"mots_cles\": [], "
                                "\"description_courte\": \"...\"}) ou forme explicite "
                                "{nom: {type: text|choice|keywords|number, values, description}}."
                            ),
                        },
                        "prompt": {
                            "type": "string",
                            "description": (
                                "Photos : consigne propre à la collection (contexte, style). "
                                "{champs} est remplacé par la liste des champs."
                            ),
                        },
                        "prompt_mode": {
                            "type": "string",
                            "enum": ["complete", "replace"],
                            "description": (
                                "complete : consigne + consignes des champs (défaut) ; replace : "
                                "consigne seule (petit modèle en texte libre)."
                            ),
                        },
                        "limit": {
                            "type": "integer",
                            "minimum": 0,
                            "description": "index (photos) : nombre maximal d'images à décrire.",
                        },
                        "confirm": {"type": "string"},
                    },
                    "required": ["action"],
                    "additionalProperties": False,
                },
            },
            {
                "name": "whoosh_collection_add",
                "description": (
                    "Dépose dans une collection un contenu que tu as produit (synthèse, procédure, "
                    "compte rendu). Même path = remplacement."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "collection": {"type": "string"},
                        "title": {"type": "string"},
                        "content": {"type": "string"},
                        "tags": {"type": "array", "items": {"type": "string"}},
                        "path": {"type": "string", "description": "Clé stable optionnelle."},
                    },
                    "required": ["collection", "title", "content"],
                    "additionalProperties": False,
                },
            },
            {
                "name": "whoosh_collection_search",
                "description": (
                    "Cherche dans une ou plusieurs collections (toutes celles accessibles si "
                    "collections est omis). Renvoie fichier ou note, extrait et score ; pour une "
                    "collection de photos, chemin et valeurs des champs. where filtre les champs "
                    "des photos (query alors facultatif)."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {"type": "string"},
                        "collections": {"type": "array", "items": {"type": "string"}},
                        "tags": {"type": "array", "items": {"type": "string"}},
                        "where": {
                            "type": "object",
                            "description": (
                                "Photos : {champ: valeur}. choice : valeur exacte ou liste (l'une "
                                "d'elles) ; keywords : mot ou liste (tous) ; number : nombre ou "
                                "{min, max} ; text : mots cherchés dans ce champ."
                            ),
                        },
                        "fields": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "Photos : champs à renvoyer (tous par défaut).",
                        },
                        "limit": {"type": "integer", "minimum": 1, "maximum": 20},
                    },
                    "required": [],
                    "additionalProperties": False,
                },
            },
            {
                "name": "whoosh_veille_add",
                "description": (
                    "Enregistre une source de veille (article, annonce, tendance) dans l'index de "
                    "veille. Une URL = une fiche : la renvoyer met la fiche à jour et augmente son "
                    "compteur. Résume avec tes propres mots, sans recopier l'article."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "url": {"type": "string"},
                        "title": {"type": "string"},
                        "summary": {"type": "string", "description": "2 à 5 phrases."},
                        "key_points": {"type": "array", "items": {"type": "string"}},
                        "topics": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "Thèmes courts, ex. ia, erp, raspberry.",
                        },
                        "published_at": {
                            "type": "string",
                            "description": "Date de publication AAAA-MM-JJ si connue.",
                        },
                        "lang": {"type": "string"},
                    },
                    "required": ["url", "title", "summary"],
                    "additionalProperties": False,
                },
            },
            {
                "name": "whoosh_veille_search",
                "description": (
                    "Cherche dans la veille enregistrée (les sources récentes sont favorisées). "
                    "Sans query : les fiches les plus récentes, filtrables par thème et par date."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {"type": "string"},
                        "topics": {"type": "array", "items": {"type": "string"}},
                        "since_days": {"type": "integer", "minimum": 1},
                        "limit": {"type": "integer", "minimum": 1, "maximum": 20},
                    },
                    "additionalProperties": False,
                },
            },
            {
                "name": "whoosh_stats",
                "description": "Statistiques de la mémoire locale (nombre de documents par type).",
                "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
            },
        ]

    def handle_tool_call(self, tool_name: str, args: dict[str, Any], **kwargs) -> str:
        try:
            result = self._dispatch(tool_name, args or {})
        except Exception as exc:
            logger.warning("whoosh-memory: outil %s en échec: %s", tool_name, exc)
            result = {"error": f"{type(exc).__name__}: {exc}"}
        return json.dumps(result, ensure_ascii=False, default=str)

    def _dispatch(self, tool_name: str, args: dict[str, Any]) -> Any:
        if not self._initialized:
            return {"error": "whoosh-memory n'est pas initialisé"}
        index_dir = str(self._index_dir)

        if tool_name == "whoosh_search":
            query = str(args.get("query") or "").strip()
            if not query:
                return {"error": "query est obligatoire"}
            limit = min(max(int(args.get("limit", 5)), 1), 20)
            filters = self._search_filters(args)
            with self._index_lock:
                hits = whoosh_search(index_dir, query, top_k=limit, filters=filters)
            return {"results": [_hit_dict(h) for h in hits]}

        if tool_name == "whoosh_open":
            if not (args.get("id") or args.get("path")):
                return {"error": "id ou path est obligatoire"}
            with self._index_lock:
                doc = whoosh_open(
                    index_dir,
                    id=args.get("id"),
                    path=args.get("path"),
                    offset=int(args.get("offset", 0)),
                    max_chars=min(int(args.get("max_chars", 4000)), 20000),
                )
            if doc is None or not self._visible(doc.get("meta") or {}):
                return {"error": "document introuvable"}
            return doc

        if tool_name == "whoosh_add":
            content = str(args.get("content") or "").strip()
            if not content:
                return {"error": "content est obligatoire"}
            doc_id = f"explicit:{uuid.uuid4().hex[:16]}"
            self._flush()
            with self._index_lock:
                whoosh_add(
                    index_dir,
                    id=doc_id,
                    path=doc_id,
                    title=str(args.get("title") or "Note"),
                    content=content,
                    type="explicit",
                    meta=self._meta(),
                )
            return {"ok": True, "id": doc_id}

        if tool_name == "whoosh_forget":
            if not (args.get("id") or args.get("path")):
                return {"error": "id ou path est obligatoire"}
            if args.get("path") and (self._visibility() is not None or not self._is_admin()):
                return {"error": "suppression par path réservée à un admin, hors groupe"}
            self._flush()
            with self._index_lock:
                if args.get("id"):
                    doc = whoosh_open(index_dir, id=args.get("id"), max_chars=1)
                    if doc is None or not self._visible(doc.get("meta") or {}):
                        return {"error": "document introuvable"}
                removed = whoosh_forget(index_dir, id=args.get("id"), path=args.get("path"))
            return {"removed": removed}

        if tool_name == "whoosh_skill_search":
            if self._skills is None:
                return {"error": "index des skills désactivé ou indisponible"}
            query = str(args.get("query") or "").strip()
            if not query:
                return {"error": "query est obligatoire"}
            limit = min(max(int(args.get("limit", 5)), 1), 10)
            with self._skills_lock:
                self._ensure_skills_fresh()
                results = self._skills.search(query, limit=limit, category=args.get("category"))
            hint = "Charge le skill choisi avec skill_view(name)." if results else ""
            return {"results": results, "hint": hint}

        if tool_name == "whoosh_reindex":
            if args.get("target") != "skills":
                return {"error": "target doit valoir 'skills'"}
            if self._skills is None:
                return {"error": "index des skills désactivé ou indisponible"}
            if not self._writes_enabled:
                return {"error": "réindexation impossible hors d'une session principale"}
            with self._skills_lock:
                return self._refresh_skills(full=bool(args.get("full", False)))

        if tool_name in ("whoosh_collections", "whoosh_collection_add", "whoosh_collection_search"):
            if self._collections is None:
                return {"error": "collections indisponibles"}
            try:
                return self._collections_tool(tool_name, args)
            except CollectionError as exc:
                return {"error": str(exc)}

        if tool_name == "whoosh_veille_add":
            if self._veille is None:
                return {"error": "index de veille désactivé ou indisponible"}
            with self._veille_lock:
                return self._veille.add(
                    url=str(args.get("url") or ""),
                    title=str(args.get("title") or ""),
                    summary=str(args.get("summary") or ""),
                    key_points=args.get("key_points") or [],
                    topics=args.get("topics") or [],
                    published_at=args.get("published_at"),
                    collected_by=self._platform or "inconnu",
                    lang=str(args.get("lang") or ""),
                )

        if tool_name == "whoosh_veille_search":
            if self._veille is None:
                return {"error": "index de veille désactivé ou indisponible"}
            limit = min(max(int(args.get("limit", 5)), 1), 20)
            since = args.get("since_days")
            with self._veille_lock:
                items = self._veille.search(
                    str(args.get("query") or ""),
                    topics=args.get("topics") or [],
                    since_days=float(since) if since else None,
                    limit=limit,
                )
            return {"results": items}

        if tool_name == "whoosh_vision_mcp_list":
            return self._vision_mcp_list(str(args.get("server") or "").strip())

        if tool_name == "whoosh_vision_test":
            return self._vision_test(str(args.get("path") or ""))

        if tool_name == "whoosh_stats":
            with self._index_lock:
                stats = whoosh_stats(index_dir)
            if self._skills is not None:
                with self._skills_lock:
                    stats["skills_index"] = self._skills.stats()
            if self._veille is not None:
                with self._veille_lock:
                    stats["veille_index"] = self._veille.stats()
            try:
                cm = code_tools.codemode_status(home=self._hermes_home, in_process=True)
                stats["codemode"] = {k: cm[k] for k in
                                     ("enabled", "restart_required", "missing", "hint") if k in cm}
            except Exception:
                pass
            return stats

        return {"error": f"outil inconnu : {tool_name}"}

    def _search_filters(self, args: dict[str, Any]) -> Optional[dict]:
        """Filtres demandés par l'agent, combinés aux règles de visibilité."""
        from .veille_index import parse_date

        rule = dict(self._visibility() or {})
        eq = dict(rule.get("eq") or {})
        if args.get("platform"):
            eq["platform"] = str(args["platform"]).strip().lower()
        if args.get("this_chat"):
            eq["scope"] = self._scope
        author = str(args.get("author") or "").strip()
        if author:
            eq["author_key" if not author.isdigit() else "author_id"] = (
                author.lower() if not author.isdigit() else author
            )
        if eq:
            rule["eq"] = eq
        since = parse_date(args.get("since"))
        until = parse_date(args.get("until"))
        if since is not None:
            rule["since"] = int(since)
        if until is not None:
            rule["until"] = int(until) + 86399  # date incluse
        rule = {k: v for k, v in rule.items() if v is not None}
        return rule or None

    # -- collections -------------------------------------------------------------

    def _collections_tool(self, tool_name: str, args: dict[str, Any]) -> Any:
        assert self._collections is not None
        colls = self._collections
        denied = {
            "error": "réservé à un admin ou à un agent autorisé "
            "(réglages admin_user_ids, admin_platforms, collections_manager_contexts)"
        }

        if tool_name == "whoosh_collection_search":
            visible = self._visible_collections()
            wanted = [str(n) for n in (args.get("collections") or [])]
            unknown = [n for n in wanted if n not in visible]
            if unknown:
                return {"error": f"collection inconnue ou inaccessible : {', '.join(unknown)}"}
            limit = min(max(int(args.get("limit", 5)), 1), 20)
            where = args.get("where") or {}
            if not isinstance(where, dict):
                return {"error": "where doit être un objet {champ: valeur}"}
            if not str(args.get("query") or "").strip() and not where:
                return {"error": "query ou where est obligatoire"}
            with self._collections_lock:
                results = colls.search(
                    str(args.get("query") or ""),
                    names=wanted or visible,
                    tags=args.get("tags") or [],
                    limit=limit,
                    where=where,
                    explicit=bool(wanted),
                    return_fields=args.get("fields") or None,
                )
            return {"results": results}

        if tool_name == "whoosh_collection_add":
            if not self._can_manage_collections():
                return denied
            with self._collections_lock:
                return colls.add(
                    str(args.get("collection") or ""),
                    title=str(args.get("title") or ""),
                    content=str(args.get("content") or ""),
                    tags=args.get("tags") or [],
                    path=str(args.get("path") or ""),
                    added_by=self._turn_author_id or self._platform,
                )

        action = str(args.get("action") or "")
        name = str(args.get("name") or "").strip().lower()
        if action == "list":
            with self._collections_lock:
                return {"collections": [colls.summary(n) for n in self._visible_collections()]}
        if action == "drop":
            if not self._is_admin():
                return {"error": "suppression réservée à un admin"}
            if str(args.get("confirm") or "") != name:
                return {"error": "confirmation requise : confirm doit être égal au nom"}
            with self._collections_lock:
                return colls.drop(name)
        if not self._can_manage_collections():
            return denied
        if action == "create":
            with self._collections_lock:
                created = colls.create(
                    name,
                    description=str(args.get("description") or ""),
                    paths=args.get("paths") or [],
                    extensions=args.get("extensions"),
                    exclude=args.get("exclude"),
                    recall=bool(args.get("recall", False)),
                    private=bool(args.get("private", False)),
                    created_by=self._turn_author_id or self._platform,
                    photo_schema=args.get("photo_schema"),
                    prompt=str(args.get("prompt") or ""),
                    prompt_mode=str(args.get("prompt_mode") or "complete"),
                )
            if created["sources"]:
                created["scan"] = self._scan_collection(
                    name, full=False, limit=args.get("limit")
                )
            return created
        if action == "update":
            with self._collections_lock:
                return colls.update(
                    name,
                    description=args.get("description"),
                    add_paths=args.get("add_paths") or [],
                    remove_paths=args.get("remove_paths") or [],
                    extensions=args.get("extensions"),
                    exclude=args.get("exclude"),
                    recall=args.get("recall"),
                    private=args.get("private"),
                    photo_schema=args.get("photo_schema"),
                    prompt=args.get("prompt"),
                    prompt_mode=args.get("prompt_mode"),
                )
        if action == "index":
            colls.get(name)  # erreur claire si inconnue
            return self._scan_collection(
                name, full=bool(args.get("full", False)), limit=args.get("limit")
            )
        return {"error": f"action inconnue : {action!r}"}

    def _scan_collection(self, name: str, *, full: bool, limit: Any = None) -> dict[str, Any]:
        """Session principale : scan en arrière-plan ; cron / sous-agent : scan immédiat."""
        assert self._collections is not None
        colls = self._collections
        if colls.get(name).get("kind") == "photos":
            return self._scan_photos(name, full=full, limit=limit)
        progress = self._collection_progress(name)
        if self._writes_enabled and self._worker is not None:
            self._submit(
                lambda: colls.scan(name, full=full, progress=progress), lock=self._collections_lock
            )
            return {"queued": True, "hint": "suivre l'avancement avec action=list (last_scan)"}
        with self._collections_lock:
            return colls.scan(name, full=full, progress=progress)

    def _collection_progress(self, name: str) -> Progress:
        return Progress(self._data_dir, f"collection-{name}", f"Collection {name}")

    def _scan_photos(self, name: str, *, full: bool, limit: Any) -> dict[str, Any]:
        """Description des photos : thread dédié en session principale (hors file d'écriture,
        car un lot peut durer longtemps), immédiat en cron / sous-agent."""
        assert self._collections is not None
        colls = self._collections
        default = int(self._config.get("photos_batch_size", 200))
        batch = default if limit is None else max(0, int(limit))
        describe, notes = make_describer(self._config, self._hermes_home, colls.get(name))

        def run() -> dict[str, Any]:
            try:
                return colls.scan(
                    name, full=full, describe=describe, limit=batch,
                    progress=self._collection_progress(name),
                )
            except Exception as exc:
                logger.warning("whoosh-memory: scan photos %s échoué: %s", name, exc)
                return {"error": str(exc)}

        if not (self._writes_enabled and self._worker is not None):
            out = run()
            return {**out, "notes": notes} if notes else out
        with self._photo_jobs_lock:
            running = self._photo_jobs.get(name)
            if running is not None and running.is_alive():
                return {"running": True, "hint": "un lot est déjà en cours (action=list)"}
            job = spawn_context_thread(run, name=f"whoosh-memory-photos-{name}")
            self._photo_jobs[name] = job
            job.start()
        out: dict[str, Any] = {
            "queued": True, "limit": batch,
            "hint": "suivre l'avancement avec action=list (last_scan : described, pending)",
        }
        if notes:
            out["notes"] = notes
        return out

    # -- vision --------------------------------------------------------------------

    def _vision_test(self, path: str) -> dict[str, Any]:
        if not path:
            return {"error": "path est obligatoire"}
        try:
            backend = vision.build_backend(self._config, self._hermes_home)
            if backend is None:
                return {"error": "aucun backend vision configuré (vision_backend = none)"}
            image_path = Path(path).expanduser()
            if image_path.is_file() and image_path.stat().st_size > 25 * 1024 * 1024:
                return {"error": "image trop lourde (> 25 Mo)"}
            image, mime = vision.load_image(image_path)
            start = time.perf_counter()
            if backend.name == "mcp":
                result = backend.describe(image, mime, path=str(image_path.resolve()))
            else:
                result = backend.describe(image, mime)
            elapsed = round((time.perf_counter() - start) * 1000)
        except vision.VisionError as exc:
            return {"error": str(exc), "backend": self._config.get("vision_backend", "none")}
        return {"ok": True, "elapsed_ms": elapsed, **result.to_dict()}

    def _vision_mcp_list(self, server: str) -> dict[str, Any]:
        out: dict[str, Any] = {"servers": vision.hermes_mcp.describe_servers(self._hermes_home)}
        if not server:
            return out
        try:
            config = {**self._config, "vision_backend": "mcp", "vision_mcp_server": server}
            backend = vision.build_backend(config, self._hermes_home)
            out["tools"] = backend.list_tools()
        except vision.VisionError as exc:
            out["error"] = str(exc)
        return out

    # -- configuration -------------------------------------------------------------

    def get_config_schema(self) -> list[dict[str, Any]]:
        return [
            {
                "key": "index_sessions",
                "description": "Indexer chaque tour de conversation.",
                "type": "boolean",
                "default": True,
            },
            {
                "key": "prefetch_top_k",
                "description": "Nombre de souvenirs injectés avant chaque tour.",
                "type": "integer",
                "default": 3,
                "minimum": 0,
                "maximum": 10,
            },
            {
                "key": "prefetch_max_chars",
                "description": "Budget de caractères du contexte injecté.",
                "type": "integer",
                "default": 3000,
                "minimum": 200,
                "maximum": 20000,
            },
            {
                "key": "tools_profile",
                "description": "compact : descriptions courtes et outils selon le contexte "
                "(≈ 45 % de tokens en moins à chaque tour) ; full : tout, descriptions longues.",
                "type": "string",
                "choices": ["compact", "full"],
                "default": "compact",
            },
            {
                "key": "diagnostic_tools",
                "description": "Outils de diagnostic (test vision, liste MCP, réindexation) : "
                "auto = sessions locales seulement ; always ; never.",
                "type": "string",
                "choices": ["auto", "always", "never"],
                "default": "auto",
            },
            {
                "key": "codemode_integration",
                "description": "auto : si le plugin codemode est activé, les outils de recherche "
                "whoosh-memory lui sont ajoutés (extra_tools) ; off : ne rien toucher.",
                "type": "string",
                "choices": ["auto", "off"],
                "default": "auto",
            },
            {
                "key": "skills_index",
                "description": "Indexer le contenu des skills (outil whoosh_skill_search).",
                "type": "boolean",
                "default": True,
            },
            {
                "key": "skills_max_file_kb",
                "description": "Taille maximale d'un fichier annexe de skill indexé (Ko).",
                "type": "integer",
                "default": 256,
                "minimum": 8,
                "maximum": 4096,
            },
            {
                "key": "recall_scope",
                "description": (
                    "auto : en groupe, seuls les souvenirs de ce groupe ; en privé, un "
                    "non-admin ne voit que les siens. all : aucune restriction."
                ),
                "choices": ["auto", "all"],
                "default": "auto",
            },
            {
                "key": "admin_user_ids",
                "description": "ID des utilisateurs admin (ex. ID Telegram), séparés par , ",
                "default": "",
            },
            {
                "key": "admin_platforms",
                "description": "Plateformes considérées comme admin (sessions locales).",
                "default": "cli,tui,desktop",
            },
            {
                "key": "collections_manager_contexts",
                "description": "Contextes d'agent qui gèrent les collections (hors suppression).",
                "default": "cron,subagent",
            },
            {
                "key": "collections_allowed_roots",
                "description": "Dossiers indexables en plus de HERMES_HOME, séparés par , ",
                "placeholder": "/mnt/documents,/srv/partage",
                "default": "",
            },
            {
                "key": "collections_max_file_mb",
                "type": "integer",
                "default": 20,
                "minimum": 1,
                "maximum": 500,
            },
            {
                "key": "collections_max_files",
                "type": "integer",
                "default": 20000,
                "minimum": 10,
                "maximum": 1000000,
            },
            {
                "key": "collections_prefetch_max_chars",
                "description": "Budget du rappel des collections marquées recall.",
                "type": "integer",
                "default": 1500,
                "minimum": 200,
                "maximum": 10000,
            },
            {
                "key": "photos_batch_size",
                "description": "Collections de photos : images décrites au plus par passage.",
                "type": "integer",
                "default": 200,
                "minimum": 1,
                "maximum": 100000,
            },
            {
                "key": "veille_index",
                "description": "Index de veille (outils whoosh_veille_add / whoosh_veille_search).",
                "type": "boolean",
                "default": True,
            },
            {
                "key": "veille_half_life_days",
                "description": "Demi-vie de la fraîcheur d'une fiche (jours, 0 : aucune).",
                "type": "integer",
                "default": 30,
                "minimum": 0,
                "maximum": 3650,
            },
            {
                "key": "veille_max_age_days",
                "description": "Purger les fiches non revues depuis N jours (0 : jamais).",
                "type": "integer",
                "default": 180,
                "minimum": 0,
                "maximum": 3650,
            },
            {
                "key": "veille_prefetch",
                "description": "Injecter la veille récente et pertinente avant chaque tour.",
                "type": "boolean",
                "default": False,
            },
            {
                "key": "veille_prefetch_top_k",
                "description": "Nombre de fiches de veille rappelées (si veille_prefetch).",
                "type": "integer",
                "default": 2,
                "minimum": 1,
                "maximum": 10,
            },
            {
                "key": "veille_prefetch_days",
                "description": "Ne rappeler que la veille des N derniers jours.",
                "type": "integer",
                "default": 30,
                "minimum": 1,
                "maximum": 3650,
            },
            {
                "key": "veille_prefetch_max_chars",
                "description": "Budget de caractères de la veille rappelée (si veille_prefetch).",
                "type": "integer",
                "default": 1200,
                "minimum": 200,
                "maximum": 10000,
            },
            *vision.config_schema(self._hermes_home),
        ]

    def save_config(self, values: dict[str, Any], hermes_home: str) -> None:
        path = Path(hermes_home) / PROVIDER_NAME / "config.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            current = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(current, dict):
                current = {}
        except (OSError, ValueError):
            current = {}
        # Les secrets vont dans le .env du profil (géré par Hermes), jamais dans config.json.
        secret_keys = {f["key"] for f in self.get_config_schema() if f.get("secret")}
        values = {k: v for k, v in (values or {}).items() if k not in secret_keys}
        current.update(values)
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(current, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(path)
        if self._hermes_home is not None and Path(hermes_home) == self._hermes_home:
            self._config.update(values or {})


def _csv(value: Any) -> list[str]:
    """``"a, b,c"`` ou liste → ``["a", "b", "c"]``."""
    if value is None:
        return []
    if isinstance(value, (list, tuple, set)):
        return [str(v).strip() for v in value if str(v).strip()]
    return [v.strip() for v in str(value).split(",") if v.strip()]


_TAG_RE = re.compile(r"<[^>]+>")


def _iso_date(ts: Any) -> str:
    try:
        return time.strftime("%Y-%m-%d", time.gmtime(int(ts)))
    except (TypeError, ValueError):
        return ""


def _hit_label(meta: dict) -> str:
    """`` (2026-11-28 · telegram · Marie)`` à partir des métadonnées d'un résultat."""
    parts = [
        _iso_date(meta.get("created_at")) if meta.get("created_at") else "",
        meta.get("chat_name") or meta.get("platform") or "",
        meta.get("author_name") or "",
    ]
    parts = [p for p in parts if p]
    return f" ({' · '.join(parts)})" if parts else ""


def _hit_dict(hit: Any) -> dict:
    data = asdict(hit)
    meta = data.pop("meta", {}) or {}
    data["snippet"] = _TAG_RE.sub("", data.get("snippet") or "")
    data.update(
        {
            "date": _iso_date(meta.get("created_at")) if meta.get("created_at") else "",
            "platform": meta.get("platform", ""),
            "chat": meta.get("chat_name", ""),
            "author": meta.get("author_name") or meta.get("author_id", ""),
        }
    )
    return data
