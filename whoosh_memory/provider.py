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
import math
import queue
import re
import threading
import time
import uuid
from dataclasses import asdict
from pathlib import Path
from typing import Any, Callable, Iterable, Optional

from agent.memory_provider import (
    MemoryProvider,
    RecallStatus,
    is_trivial_prompt,
    spawn_context_thread,
)

from . import (
    access_log,
    actions,
    builtin_memory,
    code_tools,
    coll_summaries,
    consolidation,
    entities,
    expiry,
    facts,
    media,
    notes,
    profile,
    reflect,
    rerank,
    setting_options,
    sharing,
    vision,
)
from .collections import CollectionError, Collections
from .config import load_config
from .feedback import PIN_BOOST, FeedbackStore
from .photo_jobs import make_describer
from .progress import Progress
from .search import _Index, _meta_matches, whoosh_search
from .skills_index import (
    ProjectSkills,
    SkillsIndex,
    active_project,
    current_workspace,
    default_disabled_skills,
    default_skills_dirs,
    search_with_project,
)
from .tools import whoosh_add, whoosh_forget, whoosh_open, whoosh_stats
from .usage import ELIGIBLE_PREFIXES, UsageStore, decay_factor, idle_days, overview
from .vectors import (
    VectorState,
    default_similarity,
    vectorize_batch,
    whoosh_ng_supports_hybrid,
)

logger = logging.getLogger(__name__)

_EMBEDDINGS: dict[tuple, Any] = {}
_EMBEDDINGS_LOCK = threading.Lock()


def _shared_embeddings(config: dict, hermes_home: Path, *, build: bool) -> Any:
    """Un seul modèle d'embeddings chargé par processus et par réglage (agent principal et
    sous-agents le partagent). ``build=False`` : seulement s'il est déjà chargé."""
    from .embeddings import EmbeddingConfig, Embeddings

    cfg = EmbeddingConfig.from_config(config, Path(hermes_home))
    key = (cfg.provider, cfg.model, cfg.dim, str(cfg.cache_dir))
    with _EMBEDDINGS_LOCK:
        if key in _EMBEDDINGS or not build:
            return _EMBEDDINGS.get(key)
    try:
        emb = Embeddings(cfg)
    except Exception as exc:  # fournisseur inconnu, modèle introuvable…
        logger.warning("whoosh-memory: embeddings indisponibles : %s", exc)
        return None
    with _EMBEDDINGS_LOCK:
        return _EMBEDDINGS.setdefault(key, emb)

__all__ = ["WhooshMemoryProvider", "register", "PROVIDER_NAME"]

PROVIDER_NAME = "whoosh-memory"

#: Délai maximal d'attente du thread d'écriture (flush / arrêt), en secondes.
_FLUSH_TIMEOUT = 10.0

#: Intervalle minimal entre deux vérifications de fraîcheur de l'index des skills.
_SKILLS_CHECK_INTERVAL = 5.0


BUNDLED_SKILLS = {
    "memoire": "Recall past conversations and remember durable information (memory).",
    "collections": "Create, fill and query dedicated indexes of file folders (collections).",
    "photos": "Index photos described by a vision model and find them by criteria.",
    "veille": "Save and find research sources (veille), often from a cron job.",
    "recherche-skills": "Find the right skill and section through the skills index.",
    "faits": "Facts, their history, related entities and answers built from several memories.",
    "recap": "Daily or weekly brief from memory: decisions, changes, open items; cron setup.",
    "diagnostic": "Check whoosh-memory's state and set up or troubleshoot the vision model.",
    "code-mode": "Batch MCP calls and searches in one codemode script to save tokens.",
}


def register(ctx) -> None:
    """Point d'entrée appelé par Hermes : enregistre une NOUVELLE instance, et la tâche
    auxiliaire du backend vision ``hermes`` (si cette version de Hermes la prend en charge)."""
    ctx.register_memory_provider(WhooshMemoryProvider())
    try:
        vision.register_aux_task(ctx)
    except Exception as exc:  # une version de Hermes sans tâches auxiliaires de plugin
        logger.debug("whoosh-memory: tâche auxiliaire vision non enregistrée: %s", exc)
    try:
        facts.register_aux_task(ctx)
        reflect.register_aux_task(ctx)
        coll_summaries.register_aux_task(ctx)
    except Exception as exc:
        logger.debug("whoosh-memory: tâches auxiliaires non enregistrées: %s", exc)
    try:  # notes en cours de travail : ajoutées au résultat d'un outil (si activées)
        ctx.register_hook("transform_tool_result", notes.transform_tool_result)
    except Exception as exc:  # une version de Hermes sans hooks pour les plugins de mémoire
        logger.debug("whoosh-memory: hook des notes non enregistré: %s", exc)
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

#: Réglages déplacés dans l'onglet Whoosh Memory du dashboard (id, titre, préfixes de clés).
TAB_SECTIONS: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("vision", "Modèle de vision (photos)", ("vision_", "photos_")),
    ("collections", "Collections", ("collections_",)),
    ("chat", "Affichage dans le chat", ("recall_indicator",)),
)


# Onglets Réglages et Vision de la page : chaque réglage dans un groupe (ordre d'affichage).
# ``(id, titre, description, clés)`` ; une clé absente de toutes les listes va dans « content ».
SETTING_GROUPS: tuple[tuple[str, str, str, tuple[str, ...]], ...] = (
    ("recall", "Rappel automatique", "Ce qui est injecté avant chaque tour.", (
        "prefetch_top_k", "prefetch_max_chars", "prefetch_min_coverage", "prefetch_min_similarity",
        "recall_mode", "recall_weights", "recall_dates", "recall_indicator", "user_profile",
        "user_profile_max_chars", "query_rewrite", "query_rewrite_min_chars", "prefetch_bot_turns",
        "prefetch_current_session", "pre_compress_hints")),
    ("search", "Recherche", "Mots, sens, synonymes et classement.", (
        "embedding_provider", "embedding_model", "query_expansion", "query_variations",
        "rerank_model", "rerank_candidates", "rerank_in_recall", "recency_boost",
        "recency_half_life_days", "memory_archive_weight")),
    ("facts", "Faits et entités",
     "Extraction en fin de conversation par le modèle auxiliaire de Hermes.", (
         "facts_extraction", "entities_extraction", "facts_consolidation",
         "consolidation_min_new_facts", "reflect_tool")),
    ("content", "Contenu indexé", "Ce qui entre dans la mémoire.", (
        "index_sessions", "builtin_memory_sync", "memory_archive", "index_actions",
        "index_delegations", "work_notes", "work_notes_per_turn", "media_memory",
        "media_video_tool", "memory_retention_days", "usage_decay", "usage_decay_days",
        "usage_archive_days", "usage_archive_mode", "skills_index", "skills_max_file_kb",
        "skills_project_dirs")),
    ("collections", "Collections", "Limites et options des collections.", (
        "collection_summaries", "collection_summaries_per_run", "collections_allowed_roots",
        "collections_manager_contexts", "collections_max_file_mb", "collections_max_files",
        "collections_prefetch_max_chars", "templates_shared")),
    ("privacy", "Confidentialité et accès", "Qui voit quoi.", (
        "recall_scope", "admin_user_ids", "admin_platforms", "redact_secrets", "access_log")),
    ("tools", "Outils et intégrations", "Ce que l'agent reçoit.", (
        "tools_profile", "diagnostic_tools", "codemode_integration")),
)

VISION_GROUPS: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("provider", "Fournisseur", (
        "vision_backend", "vision_mcp_server", "vision_mcp_url", "vision_mcp_transport",
        "vision_openai_base_url", "vision_openai_model", "vision_openai_json_mode",
        "vision_timeout")),
    ("auth", "Authentification", (
        "vision_auth", "vision_auth_header", "vision_auth_username", "vision_token")),
    ("mcp", "Outil MCP", (
        "vision_mcp_tool", "vision_mcp_image_arg", "vision_mcp_image_mode", "vision_mcp_prompt_arg",
        "vision_mcp_schema_arg", "vision_mcp_prompt", "vision_mcp_extra_args",
        "vision_mcp_path_map", "vision_mcp_url_base")),
    ("photos", "Photos et vidéos", ("photos_",)),
)


def _is_tab_key(key: str) -> bool:
    return any(key.startswith(prefixes) for _id, _title, prefixes in TAB_SECTIONS)

_COMPACT_DESCRIPTIONS = {
    "whoosh_search": (
        "Search local memory (conversations, notes). Skill whoosh-memory:memoire."
    ),
    "whoosh_recall": "One merged search over memory, research and recall collections.",
    "whoosh_facts": "Facts learned from conversations: list, history of one, or retract.",
    "whoosh_entities": "People, projects, places named in conversations and how they relate.",
    "whoosh_reflect": "Answer from several memories at once (what changed, decisions, timeline).",
    "whoosh_media_keep": "Keep a photo, GIF or video the user sent, described and searchable.",
    "whoosh_feedback": "Rate a recalled memory: helpful, unhelpful or outdated.",
    "whoosh_open": "Read a memory document by id or path, page by page.",
    "whoosh_add": "Remember a note.",
    "whoosh_forget": "Delete a document by id (or all documents of a path).",
    "whoosh_skill_search": "Find the useful skill and section, then skill_view.",
    "whoosh_reindex": "Reindex skills (full=true: everything).",
    "whoosh_vision_test": "Test the vision model on a local image.",
    "whoosh_vision_mcp_list": "Hermes MCP servers; with server, its tools and parameters.",
    "whoosh_collections": (
        "Collections (files, photos, veille research or records): types, templates, list, create "
        "(template=…), update, index, drop (confirm = name), save_template, delete_template. "
        "Skills whoosh-memory:collections and whoosh-memory:photos."
    ),
    "whoosh_collection_add": (
        "Put a note or a record into a collection (fields: the collection's schema; same path: "
        "replaces)."
    ),
    "whoosh_collection_search": (
        "Search collections; where filters schema fields (query optional)."
    ),
    "whoosh_veille_add": (
        "Save a research source (one URL = one entry). Skill whoosh-memory:veille."
    ),
    "whoosh_veille_search": "Search saved research (recent sources first).",
    "whoosh_stats": "State and size of local memory.",
}
_KEEP_PARAM_DESCRIPTIONS = {"where", "photo_schema", "schema", "since", "until", "settings"}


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


_memory_doc_id = builtin_memory.entry_id  # compatibilité (tests, code existant)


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
        self._last_memory_expansion: list[dict[str, Any]] = []
        self._feedback = FeedbackStore(Path("/nonexistent/feedback.json"))  # avant initialize
        self._usage = UsageStore(Path("/nonexistent/usage.json"))  # avant initialize
        self._notes: Optional[notes.WorkNotes] = None
        # Un seul verrou pour toutes les opérations d'index (lecture et écriture) :
        # whoosh n'autorise qu'un writer à la fois.
        self._index_lock = threading.Lock()
        # Index dédié aux skills : verrou séparé, scans incrémentaux.
        self._skills: Optional[SkillsIndex] = None
        self._skills_lock = threading.Lock()
        self._skills_checked_at = 0.0
        self._platform = ""
        self._cwd = ""
        self._project_skills: Optional[ProjectSkills] = None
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
        self._embeddings: Any = None  # embeddings.Embeddings, chargé dans le thread d'écriture
        self._vectors: Optional[VectorState] = None
        self._vec_scheduled = False
        self._lang_cache: Optional[str] = None
        self._facts: Optional[facts.FactStore] = None
        self._entities: Optional[entities.EntityStore] = None
        self._shared: Optional[sharing.SharedCollections] = None
        self._last_why: dict[str, dict[str, Any]] = {}
        self._reflect_llm: Any = None  # tests : remplace le modèle auxiliaire
        self._pending_media: list[Path] = []
        self._rewrites: dict[str, str] = {}
        self._last_rewrite = ""  # médias du dernier message (whoosh_media_keep)
        self._media_describer: Any = None  # tests : remplace le modèle de vision
        self._summaries_llm: Any = None  # tests : remplace le modèle auxiliaire
        self._summary_cache: dict[str, tuple[float, dict[str, Any]]] = {}
        self._profile = ""
        self._facts_llm: Any = None  # tests : remplace le modèle auxiliaire
        self._consolidation_llm: Any = None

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
        self._feedback = FeedbackStore(self._data_dir / "feedback.json")
        self._usage = UsageStore(self._data_dir / "usage.json")
        self._index_dir = self._data_dir / "index"
        self._index_dir.mkdir(parents=True, exist_ok=True)
        self._config = load_config(self._data_dir / "config.json")
        self._session_id = session_id or ""
        agent_context = kwargs.get("agent_context") or "primary"
        self._platform = str(kwargs.get("platform") or "")
        self._cwd = str(kwargs.get("cwd") or "")  # espace de travail donné par Hermes (facultatif)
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
        self._vectors = VectorState(self._data_dir / "vectors.json")
        self._expiry = expiry.ExpiryStore(self._data_dir / "expiry.json")
        if self._writes_enabled:
            self._worker = spawn_context_thread(self._drain, name="whoosh-memory-writer")
            self._worker.start()
            if self._embeddings_wanted():
                # Chargement du modèle (parfois long) puis rattrapage, hors du tour.
                self._submit(self._load_embeddings, lock=None)
            self._submit(self._purge_expired)
            self._submit(self.apply_forgetting)
            days = int(self._config.get("memory_retention_days", 0) or 0)
            if days > 0:
                from .governance import purge_older_turns

                self._submit(lambda: purge_older_turns(
                    self._data_dir, days, keep=self._feedback.pinned()))
            if self._config.get("facts_extraction", False):
                try:
                    self._facts = facts.FactStore(self._data_dir / "facts.db")
                except Exception as exc:
                    logger.warning("whoosh-memory: base des faits indisponible : %s", exc)
                if self._facts is not None and self._config.get("entities_extraction", False):
                    try:
                        self._entities = entities.EntityStore(self._data_dir / "facts.db")
                    except Exception as exc:
                        logger.warning("whoosh-memory: entités indisponibles : %s", exc)
                if self._facts is not None:  # conversations restées en attente, puis ménage
                    self._submit(self._facts_catch_up, lock=None)
                    self._submit(self._maybe_consolidate, lock=None)
        elif self._embeddings_wanted():
            self._embeddings = _shared_embeddings(self._config, self._hermes_home, build=False)
        if self._config.get("skills_index", True):
            try:
                self._skills = SkillsIndex(
                    self._data_dir / "skills",
                    default_skills_dirs(self._hermes_home),
                    disabled=default_disabled_skills,
                    max_file_kb=int(self._config.get("skills_max_file_kb", 256)),
                )
            except Exception as exc:  # whoosh-ng absent : l'index des skills est désactivé
                from .deps import is_missing_whoosh, missing_message

                logger.warning("whoosh-memory: index des skills indisponible: %s",
                               missing_message() if is_missing_whoosh(exc) else exc)
                self._skills = None
            if self._skills is not None:
                self._submit(self._refresh_skills, lock=self._skills_lock)
                if self._config.get("skills_project_dirs", True):
                    self._project_skills = ProjectSkills(
                        self._data_dir / "skills-projects", self._hermes_home / "skills",
                        disabled=default_disabled_skills, interval=_SKILLS_CHECK_INTERVAL,
                        max_file_kb=int(self._config.get("skills_max_file_kb", 256)),
                    )
        roots = [self._hermes_home, *[
            Path(r).expanduser() for r in _csv(self._config.get("collections_allowed_roots"))
        ]]
        try:
            self._collections = Collections(
                self._data_dir / "collections",
                allowed_roots=roots,
                max_file_mb=float(self._config.get("collections_max_file_mb", 20)),
                max_files=int(self._config.get("collections_max_files", 20000)),
                redact_secrets=bool(self._config.get("redact_secrets", True)),
            )
        except Exception as exc:
            logger.warning("whoosh-memory: collections indisponibles: %s", exc)
            self._collections = None
        try:
            self._shared = sharing.SharedCollections(self._hermes_home)
            self._profile = self._shared.me
        except Exception as exc:
            logger.debug("whoosh-memory: partage indisponible : %s", exc)
        if self._collections is not None and self._writes_enabled:
            self._adopt_legacy_veille()
            self._schedule_summaries()  # documents restés sans résumé (réglage actif seulement)
        if self._config.get("work_notes", False):
            self._start_notes()
            colls = self._collections
            for name in colls.veille_names():  # purge des fiches trop anciennes
                self._submit(lambda n=name: colls.scan(n), lock=self._collections_lock)
        self._initialized = True
        if self._writes_enabled:
            self._sync_codemode()
            if self._config.get("builtin_memory_sync", True):
                self._submit(self._sync_builtin_memory)
        logger.info(
            "whoosh-memory: initialisé (context=%s, index=%s)", agent_context, self._index_dir
        )

    def shutdown(self) -> None:
        if self._notes is not None:
            notes.detach(self._notes.session_id)
            self._notes = None
        if self._worker is not None:
            self._queue.put(None)  # sentinelle d'arrêt
            self._worker.join(timeout=_FLUSH_TIMEOUT)
            self._worker = None
        self._initialized = False

    def on_session_end(self, messages: list[dict[str, Any]]) -> None:
        self._flush()
        if self._facts is not None and self._session_id:
            sid = self._session_id
            self._submit(lambda: self._extract_facts(sid), lock=None)

    def on_pre_compress(self, messages: list[dict[str, Any]]) -> str:
        """Avant que Hermes compresse la conversation : les faits durables et notes déjà connus
        qui concernent la partie compressée, pour que le résumé les garde. Sans appel au modèle ;
        l'extraction des faits de la session est lancée en arrière-plan."""
        if not self._initialized or not self._config.get("pre_compress_hints", True):
            return ""
        if self._facts is not None and self._session_id:
            sid = self._session_id
            self._submit(lambda: self._extract_facts(sid), lock=None)
        said = [str(m.get("content") or "") for m in messages or []
                if isinstance(m, dict) and m.get("role") == "user"
                and isinstance(m.get("content"), str)]
        query = " ".join(said[-4:])[-1500:].strip()
        if not query or is_trivial_prompt(query):
            return ""
        try:  # visibilité de la conversation, sans ses propres tours (déjà dans le texte)
            hits = self._memory_hits(query, self._session_id, 12, prefetch=False)
        except Exception as exc:
            logger.debug("whoosh-memory: on_pre_compress : %s", exc)
            return ""
        keep = [h for h in hits if h.doc_id.split(":", 1)[0] in _DURABLE_PREFIXES][:6]
        if not keep:
            return ""
        plain = [re.sub(r"<[^>]+>", "", str(h.snippet or h.title or "")) for h in keep]
        lines = [f"- {' '.join(t.split())[:240]}" for t in plain]
        return ("Durable memory related to this part of the conversation (keep what still "
                "matters in the summary):\n" + "\n".join(lines))

    def on_delegation(self, task: str, result: str, *, child_session_id: str = "",
                      **kwargs) -> None:
        """Un sous-agent a fini : sa tâche et son résultat deviennent un souvenir de la
        conversation (type ``delegation``), retrouvable plus tard."""
        if not self._initialized or not self._writes_enabled or not (task or result):
            return
        if not self._config.get("index_delegations", True):
            return
        meta = self._meta()
        meta["session_id"] = self._session_id
        if child_session_id:
            meta["child_session_id"] = str(child_session_id)
        doc_id = f"delegation:{self._session_id}:{uuid.uuid4().hex[:12]}"
        text = f"Tâche confiée à un sous-agent : {task or ''}\nRésultat : {(result or '')[:6000]}"
        index_dir = str(self._index_dir)
        title = f"Sous-agent — {' '.join(str(task or '').split())[:80]}"
        self._submit(lambda: whoosh_add(index_dir, id=doc_id, path=f"session:{self._session_id}",
                                        title=title, content=text, type="delegation",
                                        meta=meta))
        self._schedule_vectors()

    def on_profile_renamed(self, old_name: str, new_name: str, hermes_home: str) -> None:
        """Un agent renommé : son ancien nom est remplacé dans les partages des autres agents
        (``shares``), pour que ce qu'ils partageaient avec lui le reste."""
        try:
            changed = sharing.rename_everywhere(old_name, new_name)
        except Exception as exc:
            logger.warning("whoosh-memory: renommage %s → %s non reporté : %s",
                           old_name, new_name, exc)
            return
        if changed:
            logger.info("whoosh-memory: partages mis à jour chez %s", ", ".join(changed))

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
        if self._facts is not None and self._session_id and self._session_id != new_session_id:
            old = self._session_id
            self._submit(lambda: self._extract_facts(old), lock=None)
        self._session_id = new_session_id or ""
        if self._notes is not None:
            notes.detach(self._notes.session_id)
            self._start_notes()

    def on_turn_start(self, turn_number: int, message: str, **kwargs) -> None:
        """Retient l'auteur du tour (sessions partagées : il change d'un tour à l'autre)."""
        self._turn_author_id = str(kwargs.get("author_id") or "")
        self._turn_author_name = str(kwargs.get("author_name") or "")
        if self._notes is not None and not is_trivial_prompt(message or ""):
            self._notes.on_request(message or "")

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
        contexts = _csv(self._config.get("collections_manager_contexts", "cron"))
        return self._is_admin() or self._agent_context in contexts

    def _visible_collections(self) -> list[str]:
        if self._collections is None:
            return []
        manager = self._can_manage_collections()
        out = []
        try:
            names = self._collections.names()
        except CollectionError as exc:  # registre illisible : signalé, jamais écrasé
            logger.warning("whoosh-memory: %s", exc)
            return []
        for name in names:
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
        """Met une écriture en file ; ``lock`` : verrou à tenir (défaut : index mémoire).
        Une écriture dans l'index mémoire programme le calcul des vecteurs manquants."""
        if self._writes_enabled and self._worker is not None:
            self._queue.put((job, self._index_lock if lock == "memory" else lock))
            if lock == "memory" and job is not self._vectorize_step:
                self._schedule_vectors()

    # -- vecteurs (phase D) ------------------------------------------------------

    def _embeddings_wanted(self) -> bool:
        return str(self._config.get("embedding_provider", "none")).strip().lower() not in (
            "", "none", "off", "false")

    def _load_embeddings(self) -> None:
        self._embeddings = _shared_embeddings(self._config, self._hermes_home, build=True)
        if self._embeddings is None or not self._embeddings.available:
            if self._vectors is not None:
                self._vectors.update(error="aucun fournisseur d'embeddings disponible "
                                           "(paquet manquant ou modèle introuvable)")
            return
        self._schedule_vectors()

    def _schedule_vectors(self) -> None:
        emb = self._embeddings
        if emb is None or not getattr(emb, "available", False) or self._vec_scheduled:
            return
        self._vec_scheduled = True
        self._queue.put((self._vectorize_step, self._index_lock))

    def _vectorize_step(self) -> None:
        """Un lot de vecteurs ; se remet en file tant qu'il en reste (les autres écritures
        passent entre deux lots)."""
        self._vec_scheduled = False
        emb, state = self._embeddings, self._vectors
        if emb is None or state is None or not getattr(emb, "available", False):
            return
        index = _Index(self._index_dir, dimension=int(self._config.get("embedding_dim", 384)))
        try:
            more = vectorize_batch(index, emb, state)
        finally:
            index.finish()
        if more:
            self._schedule_vectors()

    # -- faits extraits (étape 2) -------------------------------------------------

    def _extract_facts(self, session_id: str) -> Optional[dict[str, Any]]:
        """Faits d'une conversation (thread d'écriture, hors tour). L'appel au modèle se fait
        sans verrou ; seules les écritures dans l'index le prennent."""
        store = self._facts
        if store is None or not session_id:
            return None
        done = store.processed(session_id)
        with self._index_lock:
            index = _Index(self._index_dir)
            docs = index.list_docs([f"session:{session_id}"])
            turns = [d for d in docs if d.get("type") in ("session_turn", "action")]
            index.finish()
        if done and done.get("turns", 0) >= len(turns) and not done.get("error"):
            return None  # rien de nouveau depuis le dernier passage
        redact = None
        if self._config.get("redact_secrets", True):
            from .secrets_mask import mask_secrets

            def redact(text: str) -> str:
                return mask_secrets(text)[0]
        result = facts.extract_session(
            store, session_id, turns, llm=self._facts_llm, redact=redact,
            min_turns=int(self._config.get("facts_min_turns", 2) or 2), graph=self._entities)
        if result["error"]:
            return result
        with self._index_lock:
            for old in result["retired"]:
                whoosh_forget(str(self._index_dir), id=old)
            for fact in result["facts"]:
                doc = facts.fact_document(fact)
                whoosh_add(str(self._index_dir), id=doc["id"], path=doc["path"],
                           title=doc["title"], content=doc["content"], type="fact",
                           meta=doc["meta"])
            self._index_entities(refreshed=result.get("entities", []))
        self._schedule_vectors()
        if result.get("added") or result.get("replaced"):
            try:  # assez de faits nouveaux : consolidation sans attendre le délai
                self._maybe_consolidate()
            except Exception as exc:
                logger.debug("whoosh-memory: consolidation reportée : %s", exc)
        return result

    def _facts_catch_up(self, limit: int = 5) -> None:
        """Au démarrage : les conversations terminées dont les faits n'ont pas été extraits
        (processus arrêté avant la fin de l'extraction), les plus récentes d'abord."""
        store = self._facts
        if store is None:
            return
        with self._index_lock:
            index = _Index(self._index_dir)
            sessions = index.session_ids()
            index.finish()
        pending = [sid for sid, _last in sorted(sessions.items(), key=lambda kv: -kv[1])
                   if sid != self._session_id and not store.processed(sid)]
        for sid in pending[:limit]:
            result = self._extract_facts(sid)
            if result and result.get("error"):
                break  # modèle indisponible : inutile d'insister

    def _incoming_kinds(self) -> set[str]:
        """``{"facts", "entities"}`` selon ce que d'autres agents partagent avec celui-ci."""
        if self._shared is None:
            return set()
        try:
            sources = self._shared.sources()
        except Exception:
            return set()
        return {k for k in ("facts", "entities") if any(s.get(k) for s in sources)}

    def _shared_stores(self, kind: str) -> list[tuple[dict[str, Any], Any]]:
        """Bases de faits (``kind="facts"``) ou d'entités d'autres agents qui les partagent avec
        celui-ci, en lecture seule. Une base illisible est ignorée."""
        if self._shared is None:
            return []
        try:
            return (self._shared.fact_stores() if kind == "facts"
                    else self._shared.entity_stores())
        except Exception as exc:
            logger.debug("whoosh-memory: partage de %s illisible : %s", kind, exc)
            return []

    def _log_shared(self, tool: str, src: dict[str, Any], what: str, count: int,
                    query: str = "") -> None:
        self._log_access(tool, target=what, direction="in", query=query, count=count,
                         data_dir=Path(src["home"]) / PROVIDER_NAME)

    def _facts_tool(self, args: dict[str, Any]) -> dict[str, Any]:
        store = self._facts
        shared = self._shared_stores("facts")
        if store is None and not shared:
            return {"error": "faits désactivés (réglage facts_extraction)"}
        action = str(args.get("action") or "list")
        fact_id = str(args.get("id") or "")
        if "/" in fact_id:  # fait d'un autre agent : « agent/id », en lecture seule
            if action == "retract":
                return {"error": "fait partagé par un autre agent : lecture seule"}
            agent, _, fact_id = fact_id.partition("/")
            shared = [(src, st) for src, st in shared if src["agent"] == agent]
            if not shared:
                return {"error": "fait introuvable"}
            store = None
        stores: list[tuple[Optional[dict[str, Any]], Any]] = (
            ([(None, store)] if store is not None else []) + list(shared))

        def public(fact: dict[str, Any]) -> dict[str, Any]:
            keys = ("id", "text", "kind", "subject", "attribute", "certainty", "status",
                    "valid_from", "valid_to", "sources", "superseded_by", "review")
            out = {k: fact.get(k) for k in keys if fact.get(k) not in (None, "", [])}
            if fact.get("recorded_at"):  # date d'enregistrement (récapitulatifs, « depuis quand »)
                out["recorded"] = time.strftime("%Y-%m-%d", time.gmtime(int(fact["recorded_at"])))
            out["sources"] = out.get("sources", [])[:5]
            return out

        def tagged(src: Optional[dict[str, Any]], fact: dict[str, Any]) -> dict[str, Any]:
            out = public(fact)
            if src is not None:  # partagé : id qualifié, agent d'origine
                out["id"], out["agent"] = f"{src['agent']}/{fact['id']}", src["agent"]
            return out

        def gather(read: Any) -> list[dict[str, Any]]:
            """Faits visibles de chaque base (la sienne, puis celles partagées), accès partagés
            écrits dans le journal du propriétaire."""
            out: list[dict[str, Any]] = []
            for src, st in stores:
                try:
                    rows = [f for f in read(st) if self._visible(f["meta"])]
                except Exception as exc:  # base partagée illisible (verrou, absente)
                    logger.debug("whoosh-memory: faits illisibles : %s", exc)
                    continue
                if src is not None:
                    self._log_shared("whoosh_facts", src, "facts", len(rows),
                                     query=str(args.get("query") or ""))
                out.extend(tagged(src, f) for f in rows)
            return out

        subject, attribute = str(args.get("subject") or ""), str(args.get("attribute") or "")
        if action in ("history", "at") and fact_id and not subject:
            for _src, st in stores:  # l'id d'un fait donne son sujet et son attribut
                known = st.get(fact_id)
                if known is not None and self._visible(known["meta"]):
                    subject, attribute = known["subject"], attribute or known["attribute"]
                    break
        if action == "at":
            day = str(args.get("date") or "")[:10]
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day) or not subject:
                return {"error": "date (AAAA-MM-JJ) et subject (ou id) sont obligatoires"}
            return {"date": day, "facts": gather(lambda st: facts.values_at(
                st, subject, day, attribute=attribute or None))}
        if action == "history":
            if not subject or not attribute:
                return {"error": "subject et attribute (ou id) sont obligatoires"}
            return {"facts": gather(lambda st: st.history(subject, attribute))}
        if action == "retract":
            fact = store.get(fact_id) if store is not None else None
            if fact is None or not self._visible(fact["meta"]):
                return {"error": "fait introuvable"}
            store.retract(fact["id"])
            self._flush()
            self._sync_fact_docs(removed=[fact["id"]])
            return {"ok": True, "id": fact["id"]}
        words = [w for w in str(args.get("query") or "").lower().split() if w]
        rows = gather(lambda st: [f for f in st.active() if all(
            w in (f["text"] + " " + f["subject"] + " " + f["attribute"]).lower() for w in words)])
        return {"facts": rows[:50], "count": len(rows)}

    def _entities_tool(self, args: dict[str, Any]) -> dict[str, Any]:
        own = self._entities
        shared = self._shared_stores("entities")
        if own is None and not shared:
            return {"error": "entités désactivées (réglage entities_extraction)"}
        action = str(args.get("action") or "list")
        # Chaque entité garde sa base (``_store``) et, si elle est partagée, son agent
        # (``_src``) ; son id devient alors « agent/id ».
        visible: list[dict[str, Any]] = []
        for src, st in ([(None, own)] if own is not None else []) + list(shared):
            try:
                rows = [e for e in st.all() if self._visible(e["meta"])]
            except Exception as exc:  # base partagée illisible
                logger.debug("whoosh-memory: entités illisibles : %s", exc)
                continue
            for e in rows:
                e["_store"], e["_src"], e["_id"] = st, src, e["id"]
                if src is not None:
                    e["id"] = f"{src['agent']}/{e['id']}"
            visible.extend(rows)
            if src is not None and action in ("list", "show", "path"):
                self._log_shared("whoosh_entities", src, "entities", len(rows),
                                 query=str(args.get("query") or args.get("name") or ""))

        def public(ent: dict[str, Any]) -> dict[str, Any]:
            out = {k: ent[k] for k in ("id", "name", "type")}
            if ent["aliases"]:
                out["aliases"] = ent["aliases"]
            if ent.get("_src") is not None:
                out["agent"] = ent["_src"]["agent"]
            return out

        if action == "show":
            wanted = str(args.get("id") or "")
            name = str(args.get("name") or "").strip().lower()
            match = [e for e in visible if e["id"] == wanted or (name and (
                e["norm"] == " ".join(name.split())
                or name in (a.lower() for a in e["aliases"])))]
            if not match:
                return {"error": "entité introuvable"}
            ent = match[0]
            names = {ent["norm"], *(a.lower() for a in ent["aliases"])}
            src = ent["_src"]
            if src is None:
                fact_store, prefix = self._facts, ""
            else:  # faits de l'agent d'origine, s'il les partage aussi
                fact_store = next((st for s2, st in self._shared_stores("facts")
                                   if s2["agent"] == src["agent"]), None)
                prefix = f"{src['agent']}/"
            try:
                pool = fact_store.active() if fact_store is not None else []
            except Exception:
                pool = []
            related = [f for f in pool
                       if self._visible(f["meta"]) and (f["subject"] in names or any(
                           n in f["subject"] for n in names if len(n) >= 3))]
            original = {**ent, "id": ent["_id"]}
            return {**public(ent),
                    "relations": entities.describe(ent["_store"], original, limit=30),
                    "facts": [{"id": prefix + f["id"], "text": f["text"]} for f in related[:20]],
                    "sources": ent["sources"][:5]}
        if action == "path":
            def find(value: str) -> Optional[dict[str, Any]]:
                low = " ".join(value.lower().split())
                return next((e for e in visible if e["id"] == value or e["norm"] == low
                             or low in (a.lower() for a in e["aliases"])), None)

            a = find(str(args.get("name") or args.get("id") or ""))
            b = find(str(args.get("to") or ""))
            if a is None or b is None:
                return {"error": "entité introuvable (name et to)"}
            if a["_store"] is not b["_store"]:
                return {"error": "les deux entités viennent de mémoires différentes (agents)"}
            steps = entities.path_between(a["_store"], a["_id"], b["_id"], self._visible)
            if steps is None:
                return {"from": a["name"], "to": b["name"], "path": [],
                        "note": "aucun lien connu en 3 relations ou moins"}
            return {"from": a["name"], "to": b["name"], "path": steps}
        if action == "delete":
            ent = next((e for e in visible if e["id"] == str(args.get("id") or "")), None)
            if ent is None:
                return {"error": "entité introuvable"}
            if ent["_src"] is not None or own is None:
                return {"error": "entité partagée par un autre agent : lecture seule"}
            store = own
            neighbours = {r["src"] for r in store.relations_of(ent["id"])} | {
                r["dst"] for r in store.relations_of(ent["id"])}
            store.delete(ent["id"])
            self._flush()
            with self._index_lock:
                self._index_entities(removed=[ent["id"]],
                                     refreshed=sorted(neighbours - {ent["id"]}))
            return {"ok": True, "id": ent["id"]}
        words = [w for w in str(args.get("query") or "").lower().split() if w]
        kind = str(args.get("type") or "")
        rows = [e for e in visible if (not kind or e["type"] == kind) and all(
            w in (e["norm"] + " " + " ".join(e["aliases"]).lower()) for w in words)]
        return {"entities": [public(e) for e in rows[:50]], "count": len(rows)}

    def _sync_fact_docs(self, *, removed: Iterable[str] = (), refreshed: Iterable[str] = (),
                        summaries: Iterable[str] = ()) -> None:
        """Reporte dans l'index les changements de la base des faits (appelant : sans verrou)."""
        store = self._facts
        if store is None:
            return
        gone = [*removed, *store.pop_dropped_summaries()]
        by_id = {s["id"]: s for s in store.summaries()}
        with self._index_lock:
            for doc_id in gone:
                whoosh_forget(str(self._index_dir), id=doc_id)
            for fact_id in refreshed:
                fact = store.get(fact_id)
                if fact and fact["status"] == "active":
                    doc = facts.fact_document(fact)
                    whoosh_add(str(self._index_dir), id=doc["id"], path=doc["path"],
                               title=doc["title"], content=doc["content"], type="fact",
                               meta=doc["meta"])
            for summary_id in summaries:
                if summary_id in by_id:
                    doc = consolidation.summary_document(by_id[summary_id])
                    whoosh_add(str(self._index_dir), id=doc["id"], path=doc["path"],
                               title=doc["title"], content=doc["content"], type="summary",
                               meta=doc["meta"])
        self._schedule_vectors()

    def _maybe_consolidate(self, *, force: bool = False) -> Optional[dict[str, Any]]:
        """Ménage des faits (doublons, périmés, contradictions, résumés), au plus une fois par
        ``consolidation_interval_hours`` ; le passage par le modèle seulement si
        ``facts_consolidation`` est actif."""
        store = self._facts
        if store is None:
            return None
        interval = float(self._config.get("consolidation_interval_hours", 24) or 0)
        min_new = int(self._config.get("consolidation_min_new_facts", 30) or 0)
        if not force and not consolidation.due(store, interval, min_new=min_new):
            return None
        report = consolidation.consolidate(
            store, llm=self._consolidation_llm,
            use_llm=bool(self._config.get("facts_consolidation", False)))
        removed = [old for old, _new in report.get("deduped", [])]
        removed += [old for old, _new in report.get("merged", [])]
        removed += [old for old, _new in report.get("superseded", [])]
        flagged = [f["id"] for f in store.active(limit=5000) if f.get("review")]
        self._sync_fact_docs(removed=removed, refreshed=flagged,
                             summaries=report.get("summaries", []))
        return report

    def _index_entities(self, *, removed: Iterable[str] = (),
                        refreshed: Iterable[str] = ()) -> None:
        """Documents d'entités dans l'index (appelant : verrou de l'index pris)."""
        store = self._entities
        if store is None:
            return
        for ent_id in removed:
            whoosh_forget(str(self._index_dir), id=ent_id)
        for ent_id in refreshed:
            ent = store.get(ent_id)
            if ent is not None:
                doc = entities.entity_document(store, ent)
                whoosh_add(str(self._index_dir), id=doc["id"], path=doc["path"],
                           title=doc["title"], content=doc["content"], type="entity",
                           meta=doc["meta"])

    def _forget_facts_of(self, turn_ids: Iterable[str]) -> list[str]:
        """Un tour oublié : les faits qui n'avaient que lui (et d'autres tours oubliés) pour
        source sont retirés, et leur document aussi ; de même pour relations et entités."""
        if self._facts is None:
            return []
        retracted: list[str] = []
        for turn_id in turn_ids:
            retracted.extend(self._facts.drop_source(turn_id))
            if self._entities is not None:
                gone, touched = self._entities.drop_source(turn_id)
                self._index_entities(removed=gone, refreshed=touched)
        for fact_id in [*retracted, *self._facts.pop_dropped_summaries()]:
            whoosh_forget(str(self._index_dir), id=fact_id)
        return retracted

    def _hybrid_kwargs(self) -> dict[str, Any]:
        """Paramètres de :func:`whoosh_search` : hybride si tous les vecteurs du modèle courant
        sont prêts, BM25 sinon."""
        emb, state = self._embeddings, self._vectors
        if (emb is None or state is None or not getattr(emb, "available", False)
                or not state.ready_for(emb.key) or not whoosh_ng_supports_hybrid()
                or str(self._config.get("hybrid_enabled", "auto")).lower()
                in ("false", "off", "0", "no")):
            return {}
        method = str(self._config.get("hybrid_method", "rrf")).lower()
        try:
            alpha = min(max(float(self._config.get("hybrid_weight_bm25", 0.65)), 0.0), 1.0)
        except (TypeError, ValueError):
            alpha = 0.65
        return {"mode": "hybrid", "embeddings": emb, "alpha": alpha,
                "method": method if method in ("rrf", "weighted") else "rrf"}

    def _search_kwargs(self) -> dict[str, Any]:
        """Hybride si prêt, et formes anglaises des mots selon la langue."""
        return {**self._hybrid_kwargs(), "variations": self._query_variations()}

    def _query_variations(self) -> bool:
        """Formes anglaises des mots (pluriel, conjugaison) : ``query_variations`` = auto (langue
        de Hermes en anglais), on ou off. Mesuré : gain net en anglais, perte en français."""
        value = str(self._config.get("query_variations", "auto")).strip().lower()
        if value in ("on", "true", "1", "yes"):
            return True
        if value in ("off", "false", "0", "no"):
            return False
        if self._lang_cache is None:
            try:
                from .i18n import hermes_language

                self._lang_cache = hermes_language(self._hermes_home)
            except Exception:
                self._lang_cache = "en"
        return self._lang_cache == "en"

    def _min_similarity(self) -> float:
        try:
            value = float(self._config.get("prefetch_min_similarity", 0) or 0)
        except (TypeError, ValueError):
            value = 0.0
        if value > 0:
            return value
        return default_similarity(str(self._config.get("embedding_model", "")))

    def vectors_status(self) -> dict[str, Any]:
        """État des vecteurs pour le tableau de bord."""
        state = self._vectors.snapshot() if self._vectors is not None else {}
        emb = self._embeddings
        state.update({
            "enabled": self._embeddings_wanted(),
            "provider": getattr(emb, "provider_name", None) if emb is not None else None,
            "model": str(self._config.get("embedding_model", "")),
            "active": bool(self._hybrid_kwargs()),
        })
        return state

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

    def _project_skills_index(self) -> tuple[Optional[Path], Optional[SkillsIndex]]:
        """Skills du projet approuvé de cette conversation (comme Hermes : dépôt git qui contient
        le dossier de travail, listé dans ``skills.trusted_project_dirs``). Appelant : tient
        ``_skills_lock``."""
        if self._project_skills is None:
            return None, None
        try:
            root = active_project(self._hermes_home, current_workspace(self._cwd or None))
            if root is None:
                return None, None
            return root, self._project_skills.index_for(root, refresh=self._writes_enabled)
        except Exception as exc:  # le projet ne doit jamais casser la recherche du profil
            logger.debug("whoosh-memory: skills du projet ignorés: %s", exc)
            return None, None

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
            "A local whoosh-memory store indexes past conversations and memory entries. "
            "Use whoosh_search to find older information, then whoosh_open to read a result "
            "in full."
        )
        if self._notes is not None:
            block += (
                " While you work, a tool result may end with \"[whoosh note #N]\": a past "
                "memory that may matter now, quoted with its id. When one appears, add one line "
                "to your reply: \"note #N: used\" (it changed what you did), \"known\", "
                "\"clear\" (right, nothing to change) or \"outdated\" (wrong or stale)."
            )
        names = self._visible_collections()
        if names and self._collections is not None:
            lines = []
            for name in names[:12]:
                try:
                    entry = self._collections.get(name)
                    line = f"- {name}: {entry['description'][:160]}"
                    fields = ", ".join(f["name"] for f in entry.get("fields") or []
                                       if f.get("type") != "embedding")
                    kind = entry.get("kind")
                    if kind == "photos":
                        line += f" (photos; where filters: {fields})"
                    elif kind == "veille":
                        line += " (research: whoosh_veille_search / whoosh_veille_add"
                        line += f"; fields: {fields})" if fields else ")"
                    elif kind == "records":
                        line += (" (records: add with whoosh_collection_add"
                                 + (f"; fields: {fields})" if fields else ")"))
                    elif fields:
                        line += f" (where filters: {fields})"
                    lines.append(line)
                except CollectionError:
                    continue
            block += (
                "\nDedicated collections (search them with whoosh_collection_search):\n"
                + "\n".join(lines)
            )
        return block

    def prefetch(self, query: str, *, session_id: str = "") -> str:
        if self._media_mode() != "off" and self._initialized:
            try:
                self._pending_media = media.received(query, self._hermes_home)
            except Exception:
                self._pending_media = []
        block = self._prefetch_block(self._recall_query(query), session_id=session_id)
        if block and self._last_recall_count:
            self._log_access("recall", query=query, count=self._last_recall_count)
        if self._notes is not None:
            self._notes.note_recalled(block)
            pending = self._notes.take_ready().strip()  # notes du tour précédent pas encore lues
            if pending:
                block = f"{block}\n\n{pending}" if block else pending
        return block

    def _user_profile(self) -> dict[str, Any]:
        """Profil de la personne qui écrit (conversation privée, faits actifs), ou vide."""
        if (self._facts is None or not self._config.get("user_profile", True)
                or self._is_shared_chat()):
            return {"text": "", "ids": []}
        try:
            return profile.build(self._facts, self._meta(),
                                 max_chars=int(self._config.get("user_profile_max_chars", 500)))
        except Exception as exc:
            logger.debug("whoosh-memory: profil indisponible : %s", exc)
            return {"text": "", "ids": []}

    def _prefetch_block(self, query: str, *, session_id: str = "") -> str:
        self._last_recall_count = None
        if not self._initialized or is_trivial_prompt(query):
            return ""
        card = self._user_profile()
        if self._recall_mode() == "unified":
            recalled = self.recall(query, session_id=session_id)
            lines = [c for c in recalled["lines"] if c["id"] not in card["ids"]]
            if not lines and not card["text"]:
                return ""
            self._last_recall_count = len(lines) + (1 if card["text"] else 0)
            self._usage.note_recalled(c["id"] for c in lines)
            block = recalled["block"]
            if len(lines) != len(recalled["lines"]):
                block = "\n".join([RECALL_HEADER_UNIFIED, *[c["text"] for c in lines]]) \
                    if lines else ""
            return "\n\n".join(b for b in (card["text"], block) if b)
        top_k = int(self._config.get("prefetch_top_k", 3))
        max_chars = int(self._config.get("prefetch_max_chars", 3000))
        blocks: list[str] = []
        count = 0
        recalled_ids: list[str] = []
        hits = self._memory_hits(query, session_id, top_k * 3)
        lines = [RECALL_HEADER]
        used = len(lines[0])
        for hit in hits:
            if hit.doc_id in card["ids"]:
                continue  # déjà dans le profil
            if count >= top_k:
                break
            line = self._recall_line(hit)
            if not line:
                continue
            if used + len(line) > max_chars:
                break
            lines.append(line)
            used += len(line)
            count += 1
            recalled_ids.append(hit.doc_id)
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
        if card["text"]:
            blocks.insert(0, card["text"])
            count += 1
        if not count:
            return ""
        self._usage.note_recalled(recalled_ids)
        self._last_recall_count = count
        return "\n\n".join(blocks)

    # -- notes en cours de travail (façon Hindsight Thoughts) ----------------------

    # -- oubli par non-usage (option usage_decay) ---------------------------------------

    def _note_verdict(self, doc_id: str, verdict: str) -> None:
        """Verdict d'une note de travail : poids de confiance, et usage si le souvenir a servi."""
        self._feedback.record(doc_id, verdict, "note")
        if verdict in ("used", "helpful"):
            self._usage.note_used(doc_id)

    def _hidden_ids(self) -> set[str]:
        """Souvenirs hors recherche : notes expirées et souvenirs archivés."""
        gone = self._expiry.expired() if getattr(self, "_expiry", None) is not None else set()
        return gone | self._usage.archived()

    def _usage_factor(self, hit: Any, now: float) -> Optional[float]:
        """Facteur de non-usage d'un souvenir (``None`` : option éteinte ou souvenir protégé)."""
        if not self._config.get("usage_decay", False):
            return None
        if hit.doc_id.split(":", 1)[0] not in ELIGIBLE_PREFIXES:
            return None
        if self._feedback.weight_of(hit.doc_id)[1]:  # épinglé
            return None
        idle = idle_days(hit.doc_id, (hit.meta or {}).get("created_at"), self._usage, now)
        if idle is None:
            return None
        decay = float(self._config.get("usage_decay_days", 90) or 90)
        archive = float(self._config.get("usage_archive_days", 180) or 180)
        factor = decay_factor(idle, decay, max(archive, decay + 1))
        return factor if factor < 1.0 else None

    def forgetting_candidates(self) -> dict[str, Any]:
        """Souvenirs proposés à l'archivage et souvenirs déjà archivés (page Mémoire)."""
        return overview(
            self._data_dir, self._usage,
            archive_days=float(self._config.get("usage_archive_days", 180) or 180),
            enabled=bool(self._config.get("usage_decay", False)),
            protected=self._feedback.pinned())

    def apply_forgetting(self) -> int:
        """Mode ``auto`` : archive les candidats (appelé au démarrage, hors du tour)."""
        if not (self._config.get("usage_decay", False)
                and self._config.get("usage_archive_mode", "propose") == "auto"):
            return 0
        ids = [c["id"] for c in self.forgetting_candidates()["candidates"]]
        return self._usage.archive(ids) if ids else 0

    def _start_notes(self) -> None:
        sid = self._session_id or "default"
        self._notes = notes.WorkNotes(
            session_id=sid,
            search=self._notes_search,
            feedback=self._note_verdict,
            log_path=self._data_dir / "notes.jsonl",
            max_per_turn=int(self._config.get("work_notes_per_turn", 2)),
        )
        notes.attach(sid, self._notes)

    def _notes_search(self, query: str) -> list[dict[str, Any]]:
        """Candidats d'une note : le rappel unifié (filtres de visibilité, collections privées,
        synonymes ; sans la conversation en cours)."""
        recalled = self.recall(query, session_id=self._session_id, limit=8)
        return recalled["lines"]

    def _memory_hits(self, query: str, session_id: str, limit: int, *,
                     prefetch: bool = True) -> list[Any]:
        """Souvenirs pour le rappel : visibilité, sans la conversation en cours ni les messages
        d'autres agents (sauf réglages contraires), archives pondérées."""
        archive_weight = float(self._config.get("memory_archive_weight", 0.5))
        # La conversation en cours est déjà dans le contexte de l'agent : la réinjecter la lui fait
        # relire comme une information nouvelle (répétitions). Exclue sauf réglage contraire.
        current = f"session:{session_id or self._session_id}"
        skip_current = not self._config.get("prefetch_current_session", False)
        exp = self._memory_expansion(self._expansion_mode(), allow_prf=not prefetch)
        filters = self._visibility()
        period = self._query_period(query) if prefetch else None
        min_coverage = float(self._config.get("prefetch_min_coverage", 0.3) or 0) \
            if prefetch else 0.0
        hybrid = self._hybrid_kwargs()
        extra = {**hybrid, "variations": self._query_variations()}
        try:
            with self._index_lock:
                hits = []
                if period is not None:  # « la semaine dernière » : d'abord dans la période
                    hits = whoosh_search(
                        str(self._index_dir), query, top_k=limit,
                        filters={**(filters or {}), "since": period[0], "until": period[1]},
                        expansion=exp, coverage=min_coverage > 0, **extra,
                    )
                if not hits:
                    hits = whoosh_search(
                        str(self._index_dir), query, top_k=limit,
                        filters=filters, expansion=exp, coverage=min_coverage > 0, **extra,
                    )
        except Exception as exc:  # le rappel ne doit jamais bloquer un tour
            logger.debug("whoosh-memory: prefetch échoué: %s", exc)
            hits = []
        if min_coverage > 0:
            # Un seul mot commun (« sud », « nuit ») ne fait pas un souvenir pertinent ; en
            # hybride, un souvenir proche par le sens passe aussi (similarité des vecteurs).
            min_sim = self._min_similarity() if hybrid else None
            hits = [h for h in hits if h.coverage is None or h.coverage >= min_coverage
                    or (min_sim is not None and h.vector_score is not None
                        and h.vector_score >= min_sim)]
        if prefetch and self._facts is not None:
            # Un fait trouvé résume ses tours sources : pas besoin de les injecter aussi.
            covered: set[str] = set()
            for h in hits:
                if h.doc_id.startswith("fact:"):
                    found = self._facts.get(h.doc_id)
                    covered.update(found["sources"] if found else ())
            if covered:
                hits = [h for h in hits if h.doc_id not in covered]
        if skip_current:
            hits = [h for h in hits if h.path != current]
        if prefetch:  # actions réussies : cherchables à la demande, pas rappelées d'office
            hits = [h for h in hits if not h.doc_id.startswith("action:")
                    or str(h.title or "").startswith("Échec")]
        if not self._config.get("prefetch_bot_turns", False):
            # Messages d'autres agents (groupes) : pas des souvenirs de l'utilisateur ; l'agent
            # les confondait avec les siens (skills, consignes). Cherchables à la demande.
            hits = [h for h in hits if not (h.meta or {}).get("author_is_bot")]
        self._last_memory_expansion = list(exp.added) if exp is not None else []
        hits = self._adjust(hits, archive_weight)
        if not prefetch or self._config.get("rerank_in_recall", False):
            hits, notes = self._rerank(query, hits)
            for doc_id, note in notes.items():
                self._last_why.setdefault(doc_id, {})["rerank"] = note
        return hits

    def _rerank(self, query: str, hits: list[Any]) -> tuple[list[Any], dict[str, float]]:
        """Reclassement par cross-encoder (réglage ``rerank_model``), sinon inchangé."""
        model = str(self._config.get("rerank_model") or "").strip()
        if not model or len(hits) < 2:
            return hits, {}

        def text_of(hit: Any) -> str:
            try:
                with self._index_lock:
                    doc = whoosh_open(str(self._index_dir), id=hit.doc_id,
                                      max_chars=rerank.MAX_CHARS)
            except Exception:
                doc = None
            content = (doc or {}).get("content") or hit.snippet or ""
            return f"{hit.title or ''}. {content}"

        return rerank.rerank(query, hits, text_of, model=model,
                             candidates=int(self._config.get("rerank_candidates", 20) or 20))

    def _adjust(self, hits: list[Any], archive_weight: float) -> list[Any]:
        """Reclasse les souvenirs : score × archive × confiance (retours, épinglage) × récence ×
        importance (fait confirmé dans plusieurs conversations). Garde la raison de chaque
        souvenir (« pourquoi ce souvenir ») dans ``self._last_why``."""
        boost = max(0.0, float(self._config.get("recency_boost", 0.2) or 0))
        half_life = max(1.0, float(self._config.get("recency_half_life_days", 30) or 30))
        archived = builtin_memory.archive_path("")
        now = time.time()
        why: dict[str, dict[str, Any]] = {}
        scored = []
        gone = self._hidden_ids()
        for hit in hits:
            if hit.doc_id in gone:
                continue  # note expirée : supprimée au prochain démarrage
            base = float(getattr(hit, "score", 0.0) or 0.0)
            reason: dict[str, Any] = {"source": getattr(hit, "source", "bm25")}
            if getattr(hit, "coverage", None) is not None:
                reason["coverage"] = round(float(hit.coverage), 2)
            if getattr(hit, "vector_score", None) is not None:
                reason["similarity"] = round(float(hit.vector_score), 3)
            factor = 1.0
            if str(getattr(hit, "path", "")).startswith(archived) and archive_weight < 1:
                factor *= archive_weight
                reason["archive"] = archive_weight
            trust, pinned = self._feedback.weight_of(hit.doc_id)
            if trust != 1.0:
                reason["trust"] = round(trust, 2)
            factor *= trust * (PIN_BOOST if pinned else 1.0)
            if pinned:
                reason["pinned"] = True
            idle_factor = self._usage_factor(hit, now)
            if idle_factor is not None:
                factor *= idle_factor
                reason["unused"] = round(idle_factor, 2)
            created = (hit.meta or {}).get("created_at")
            if boost and created:
                try:
                    age = max(0.0, (now - float(created)) / 86400)
                    bonus = 1 + boost * math.exp(-math.log(2) * age / half_life)
                except (TypeError, ValueError):
                    bonus = 1.0
                factor *= bonus
                reason["age_days"] = round(age, 1) if bonus != 1.0 else None
                reason["recency"] = round(bonus, 3)
            if hit.doc_id.startswith("fact:") and self._facts is not None:
                fact = self._facts.get(hit.doc_id)
                seen = len(fact["sources"]) if fact else 0
                if seen > 2:
                    extra = 1 + 0.05 * min(seen - 2, 4)
                    factor *= extra
                    reason["confirmed_in"] = seen
                    reason["importance"] = round(extra, 2)
            reason["factor"] = round(factor, 3)
            why[hit.doc_id] = {k: v for k, v in reason.items() if v is not None}
            scored.append((base * factor, hit))
        scored.sort(key=lambda pair: pair[0], reverse=True)
        self._last_why = why
        return [hit for _score, hit in scored]

    def _query_period(self, query: str) -> Optional[tuple[int, int]]:
        """Période nommée dans la requête (« hier », « la semaine dernière »), si activé."""
        if not self._config.get("recall_dates", True):
            return None
        from .relative_dates import period_from_query

        return period_from_query(query)

    # -- rappel unifié (SPEC v0.17, phase C) ---------------------------------------

    def _recall_mode(self) -> str:
        mode = str(self._config.get("recall_mode", "blocks")).strip().lower()
        return mode if mode in ("blocks", "unified") else "blocks"

    def _recall_weights(self) -> dict[str, float]:
        """``recall_weights`` : ``{source: poids}`` ou texte ``memory: 2, veille: 1``. Clés :
        ``memory``, ``veille`` (toutes les collections de veille), ``collections`` (les autres)
        ou le nom d'une collection."""
        raw = self._config.get("recall_weights")
        weights: dict[str, float] = {"memory": 2.0, "veille": 1.0, "collections": 1.0}
        if isinstance(raw, str):
            pairs = [part.partition(":") for part in raw.replace("\n", ",").split(",")]
            raw = {k.strip(): v.strip() for k, _, v in pairs if k.strip()}
        if isinstance(raw, dict):
            for key, value in raw.items():
                try:
                    weights[str(key).strip().lower()] = max(0.0, float(value))
                except (TypeError, ValueError):
                    continue
        return weights

    def _recall_sources(self, query: str, session_id: str, wanted: Optional[set[str]],
                        *, prefetch: bool) -> list[dict[str, Any]]:
        """Candidats de chaque source, déjà filtrés (visibilité, collections privées) et classés
        dans leur source : ``[{source, kind, items: [{line, id, score}]}]``."""
        sources: list[dict[str, Any]] = []
        mode = "off" if self._expansion_mode() == "off" else (
            "synonyms" if prefetch else self._expansion_mode())

        def keep(name: str, kind: str) -> bool:
            return wanted is None or name in wanted or kind in wanted

        if keep("memory", "memory"):
            top_k = int(self._config.get("prefetch_top_k", 3))
            items = []
            for hit in self._memory_hits(query, session_id, top_k * 3, prefetch=prefetch):
                line = self._recall_line(hit)
                if line:
                    items.append({"line": line, "id": hit.doc_id, "score": float(hit.score)})
                if len(items) >= top_k * 2:
                    break
            sources.append({"source": "memory", "kind": "memory", "items": items})
        if self._collections is None:
            return sources
        from .collections import veille_settings

        try:
            with self._collections_lock:
                for name in self._veille_collections():
                    settings = veille_settings(None, self._collections.get(name).get("settings"))
                    if prefetch and not settings["prefetch"]:
                        continue
                    if not keep(name, "veille"):
                        continue
                    found = self._collections.veille(name).search(
                        query,
                        since_days=(float(settings["prefetch_days"]) or None) if prefetch
                        else None,
                        limit=int(settings["prefetch_top_k"]),
                        expansion=self._collections._expansion(
                            self._collections.get(name), mode),
                    )
                    sources.append({"source": name, "kind": "veille", "items": [{
                        "line": f"- [research: {name}] {i['title']} ({i['source']}, "
                                f"{i.get('published_at') or i.get('last_seen')}): "
                                f"{i['summary'][:300]}",
                        "id": i.get("url") or i.get("id"), "score": float(i.get("score") or 0),
                    } for i in found]})
                for name in self._visible_collections():
                    entry = self._collections.get(name)
                    if entry.get("kind", "files") != "files" or not entry.get("recall"):
                        continue
                    if not keep(name, "collections"):
                        continue
                    found = self._collections.search(
                        query, names=[name],
                        limit=int(self._config.get("collections_prefetch_top_k", 2)),
                        expansion_mode=mode,
                    )
                    sources.append({"source": name, "kind": "collection", "items": [{
                        "line": f"- [{name}] {h['title']}: {h['snippet'][:400]}",
                        "id": h.get("path"), "score": float(h.get("score") or 0),
                    } for h in found]})
        except Exception as exc:
            logger.debug("whoosh-memory: rappel unifié (collections) échoué: %s", exc)
        return sources

    def recall(
        self,
        query: str,
        *,
        session_id: str = "",
        sources: Optional[Iterable[str]] = None,
        limit: Optional[int] = None,
        prefetch: bool = True,
    ) -> dict[str, Any]:
        """Rappel unifié : chaque source est cherchée avec ses propres filtres, puis les résultats
        sont fusionnés par RRF pondéré (formule de ``MultiIndexSearcher`` de whoosh-ng :
        ``poids / (rrf_k + rang + 1)``, ``rrf_k`` = 60) et rangés dans **un seul bloc** au
        budget ``prefetch_max_chars``. Aucun résultat écarté par un filtre de visibilité n'entre
        dans la fusion : la fusion ne voit que ce que chaque source a déjà filtré.

        Renvoie ``{block, count, lines: [{source, kind, rank_in_source, weight, score, raw_score,
        id, text}]}``.
        """
        wanted = {str(s).strip().lower() for s in sources} if sources else None
        weights = self._recall_weights()
        rrf_k = 60
        candidates: list[dict[str, Any]] = []
        for src in self._recall_sources(query, session_id, wanted, prefetch=prefetch):
            if src["kind"] == "memory":
                weight = weights.get("memory", 2.0)
            else:
                default = weights.get("veille" if src["kind"] == "veille" else "collections", 1.0)
                weight = weights.get(src["source"], default)
            if weight <= 0:
                continue
            for rank, item in enumerate(src["items"]):
                candidates.append({
                    "source": src["source"], "kind": src["kind"], "rank_in_source": rank + 1,
                    "weight": weight, "score": weight / (rrf_k + rank + 1),
                    "raw_score": round(item["score"], 4), "id": item["id"], "text": item["line"],
                    "why": self._last_why.get(item["id"]) if src["kind"] == "memory" else None,
                })
        candidates.sort(key=lambda c: (-c["score"], c["source"], c["rank_in_source"]))
        max_chars = int(self._config.get("prefetch_max_chars", 3000))
        if limit is None:
            limit = int(self._config.get("prefetch_top_k", 3)) + 4
        header = RECALL_HEADER_UNIFIED
        used = len(header)
        kept: list[dict[str, Any]] = []
        for cand in candidates:
            if len(kept) >= limit:
                break
            line = cand["text"] if cand["kind"] != "memory" else "- [memory] " + cand["text"][2:]
            if used + len(line) + 1 > max_chars:
                continue  # trop long pour le budget : une ligne plus courte peut encore entrer
            cand["text"] = line
            cand["score"] = round(cand["score"], 5)
            kept.append(cand)
            used += len(line) + 1
        block = "\n".join([header, *[c["text"] for c in kept]]) if kept else ""
        return {"block": block, "count": len(kept), "lines": kept}

    def _recall_line(self, hit: Any) -> str:
        """Une ligne du bloc de rappel. Un ancien échange devient une note datée de ce que
        l'utilisateur a dit (pas de dialogue « Utilisateur : / Assistant : » que le modèle
        prendrait pour la conversation, pas de réponse de l'assistant) ; ``""`` si le message de
        l'utilisateur est trop court pour servir."""
        label = _hit_label(hit.meta)
        if hit.doc_id.startswith("action:"):  # court : son début (échecs d'abord), pas un extrait
            try:
                with self._index_lock:
                    doc = whoosh_open(str(self._index_dir), id=hit.doc_id, max_chars=500)
                text = " ".join(str(doc.get("content") or "").split()) if doc else ""
            except Exception:
                text = ""
            if text:
                return f"- [{hit.doc_id}]{label} {hit.title}: {text[:400]}"
        if not str(hit.path or "").startswith("session:") or not hit.doc_id.startswith("turn:"):
            snippet = _TAG_RE.sub("", hit.snippet or "").strip()
            return f"- [{hit.doc_id}]{label} {hit.title}: {snippet}"
        try:
            with self._index_lock:
                doc = whoosh_open(str(self._index_dir), id=hit.doc_id, max_chars=4000)
        except Exception:
            doc = None
        said = _user_part((doc or {}).get("content") or hit.snippet or "")
        if len(said) < 12:
            return ""
        if len(said) > 300:
            said = said[:300].rsplit(" ", 1)[0] + "…"
        if hit.meta.get("author_is_bot"):
            who = f"another agent ({hit.meta.get('author_name') or 'bot'}), not the user,"
        else:
            who = hit.meta.get("author_name") or "the user"
        return f"- Earlier{label}, {who} said: «{said}» [{hit.doc_id}]"

    def _prefetch_collections(self, query: str) -> tuple[str, int]:
        """Extraits des collections marquées ``recall`` (bloc à part, budget séparé)."""
        if self._collections is None:
            return "", 0
        try:
            names = [
                n for n in self._visible_collections()
                if self._collections.get(n).get("recall")
                and self._collections.get(n).get("kind", "files") == "files"
            ]
            if not names:
                return "", 0
            with self._collections_lock:
                mode = "off" if self._expansion_mode() == "off" else "synonyms"  # jamais de PRF
                hits = self._collections.search(
                    query, names=names,
                    limit=int(self._config.get("collections_prefetch_top_k", 2)),
                    expansion_mode=mode,
                )
        except Exception as exc:
            logger.debug("whoosh-memory: prefetch collections échoué: %s", exc)
            return "", 0
        budget = int(self._config.get("collections_prefetch_max_chars", 1500))
        lines = ["Collection excerpts (whoosh-memory):"]
        used = len(lines[0])
        for hit in hits:
            short = self._summaries_of(hit["collection"]).get(hit.get("path") or "", {})
            text = short.get("summary") or hit["snippet"][:400]
            line = f"- [{hit['collection']}] {hit['title']}: {text}"
            if used + len(line) > budget:
                break
            lines.append(line)
            used += len(line)
        n = len(lines) - 1
        return ("\n".join(lines), n) if n else ("", 0)

    def _adopt_legacy_veille(self) -> None:
        """Avant 0.12, la veille était un index à part (``<données>/veille``, réglages veille_* de
        la configuration mémoire) : il devient la collection ``veille``, réglages repris."""
        assert self._collections is not None and self._data_dir is not None
        legacy = self._data_dir / "veille"
        try:
            from whoosh.index import exists_in

            if not exists_in(str(legacy)) or "veille" in self._collections.names():
                return
            old = self._config
            settings = {
                "half_life_days": old.get("veille_half_life_days", 30),
                "max_age_days": old.get("veille_max_age_days", 180),
                "prefetch": bool(old.get("veille_prefetch", False)),
                "prefetch_top_k": old.get("veille_prefetch_top_k", 2),
                "prefetch_days": old.get("veille_prefetch_days", 30),
                "prefetch_max_chars": old.get("veille_prefetch_max_chars", 1200),
            }
            with self._collections_lock:
                self._collections.adopt_veille_index(
                    "veille", legacy, settings,
                    "Research: web sources (articles, announcements, trends) saved by the "
                    "agent.",
                )
            logger.info("whoosh-memory: ancien index de veille repris comme collection 'veille'")
        except Exception as exc:
            logger.warning("whoosh-memory: reprise de l'ancien index de veille échouée: %s", exc)

    def _veille_collections(self, wanted: Optional[list[str]] = None) -> list[str]:
        if self._collections is None:
            return []
        visible = self._visible_collections()
        names = self._collections.veille_names(visible)
        if wanted:
            unknown = [n for n in wanted if n not in names]
            if unknown:
                raise CollectionError(
                    f"collection de veille inconnue ou non visible : {', '.join(unknown)}"
                    + (f" (disponibles : {', '.join(names)})" if names else "")
                )
            return list(wanted)
        return names

    def _veille_target(self, wanted: str) -> str:
        """Collection qui reçoit une fiche : celle demandée, la seule existante, ou ``veille``
        créée à la volée pour un admin / agent autorisé (cron)."""
        assert self._collections is not None
        if wanted:
            return self._veille_collections([wanted])[0]
        names = self._veille_collections()
        if len(names) == 1:
            return names[0]
        if names:
            raise CollectionError("plusieurs collections de veille : préciser collection "
                                  f"({', '.join(names)})")
        if not self._can_manage_collections():
            raise CollectionError("aucune collection de veille : un admin doit en créer une "
                                  "(whoosh_collections action=create kind=veille)")
        self._collections.create(
            "veille", kind="veille", created_by=self._turn_author_id or self._platform,
            description="Research: web sources (articles, announcements, trends) saved by "
                        "the agent.",
        )
        return "veille"

    def _prefetch_veille(self, query: str) -> tuple[str, int]:
        """Fiches de veille récentes et pertinentes des collections de veille dont le rappel
        automatique est activé (réglage ``prefetch`` de la collection)."""
        if self._collections is None:
            return "", 0
        from .collections import veille_settings

        items: list[dict[str, Any]] = []
        budget = 0
        try:
            with self._collections_lock:
                for name in self._veille_collections():
                    settings = veille_settings(None, self._collections.get(name).get("settings"))
                    if not settings["prefetch"]:
                        continue
                    budget = max(budget, int(settings["prefetch_max_chars"]))
                    items += self._collections.veille(name).search(
                        query,
                        since_days=float(settings["prefetch_days"]) or None,
                        limit=int(settings["prefetch_top_k"]),
                    )
        except Exception as exc:
            logger.debug("whoosh-memory: prefetch veille échoué: %s", exc)
            return "", 0
        if not items:
            return "", 0
        items.sort(key=lambda i: float(i.get("score") or 0), reverse=True)
        lines = ["Recent research (whoosh-memory):"]
        used = len(lines[0])
        for item in items:
            date = item.get("published_at") or item.get("last_seen")
            line = f"- {item['title']} ({item['source']}, {date}): {item['summary'][:300]}"
            if used + len(line) > budget:
                break
            lines.append(line)
            used += len(line)
        n = len(lines) - 1
        return ("\n".join(lines), n) if n else ("", 0)

    def recall_status(self) -> Optional[RecallStatus]:
        # Hermes affiche cette ligne dans le chat ; le rappel lui-même n'en dépend pas.
        if not self._last_recall_count or not self._config.get("recall_indicator", False):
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
        if self._notes is not None and assistant_content:
            self._notes.read_verdicts(assistant_content)
        if not self._config.get("index_sessions", True):
            return
        if self._media_mode() == "auto" and self._writes_enabled:
            for found in media.received(user_content or "", self._hermes_home):
                meta = self._meta(author_id=str((turn_author or {}).get("id") or ""),
                                  author_name=str((turn_author or {}).get("name") or ""))
                meta["session_id"] = session_id or self._session_id
                self._submit(lambda p=found, m=meta: self._keep_media(p, m), lock=None)
        if self._config.get("index_actions", True) and messages:
            self._remember_actions(messages, user_content or "", session_id, turn_author)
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
        if author.get("is_bot"):  # message d'un autre agent (groupe), pas de l'utilisateur
            meta["author_is_bot"] = "1"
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

    def _purge_expired(self) -> int:
        """Supprime de l'index les notes expirées (thread d'écriture, verrou de l'index pris)."""
        gone = sorted(self._expiry.expired())
        for doc_id in gone:
            whoosh_forget(str(self._index_dir), id=doc_id)
            self._feedback.forget(doc_id)
            self._usage.forget(doc_id)
        self._expiry.forget(gone)
        return len(gone)

    def _recall_query(self, message: str) -> str:
        """Requête du rappel : le message, ou — réglage ``query_rewrite`` — pour un message long,
        la question de recherche écrite par le modèle auxiliaire de Hermes (tâche
        ``memory_query_rewrite``, helper commun aux fournisseurs de mémoire). En cas d'échec ou de
        réponse vide, le message tel quel."""
        if not self._config.get("query_rewrite", False) or is_trivial_prompt(message):
            return message
        if len(message or "") < int(self._config.get("query_rewrite_min_chars", 280) or 0):
            return message
        cached = self._rewrites.get(message)
        if cached is not None:
            return cached or message
        try:
            from plugins.memory.query_rewrite import rewrite_memory_query

            rewritten = str(rewrite_memory_query(message) or "").strip()
        except Exception as exc:  # Hermes sans ce helper, modèle absent…
            logger.debug("whoosh-memory: réécriture de la requête impossible : %s", exc)
            rewritten = ""
        if len(self._rewrites) > 64:
            self._rewrites.clear()
        self._rewrites[message] = rewritten
        self._last_rewrite = rewritten
        return rewritten or message

    def _media_mode(self) -> str:
        mode = str(self._config.get("media_memory", "off")).strip().lower()
        return mode if mode in ("off", "auto", "tool") else "off"

    def _keep_media(self, path: Path, meta: dict[str, Any], note: str = "") -> dict[str, Any]:
        """Copie durable, description par le modèle de vision, puis souvenir ``media`` avec la
        visibilité de la conversation (appelant : thread d'écriture, sans verrou)."""
        item = media.store_copy(path, self._data_dir,
                                max_video_mb=float(self._config.get("photos_video_max_mb", 9)))
        if item is None:
            return {"error": "fichier trop gros ou format non pris en charge"}
        from .photo_schema import normalize_schema

        fields = normalize_schema(self._config.get("media_schema") or media.DEFAULT_SCHEMA)
        describer = self._media_describer
        if describer is None:
            tool = str(self._config.get("media_video_tool") or "") if item["kind"] == "video" \
                else ""
            entry = {"media": "videos" if item["kind"] == "video" else "images",
                     "vision_tool": tool}
            if item["kind"] != "video" or tool:
                describer, _notes = make_describer(self._config, self._hermes_home, entry)
        values, model = {}, ""
        try:
            values, model = media.describe(describer, item, fields)
        except Exception as exc:  # modèle absent ou lent : le média est gardé, sans description
            logger.info("whoosh-memory: média %s non décrit : %s", item["id"], exc)
        doc = media.document(item, values, who=str(meta.get("author_name") or ""),
                             where=str(meta.get("chat_name") or meta.get("platform") or ""),
                             note=note, model=model)
        with self._index_lock:
            whoosh_add(str(self._index_dir), id=doc["id"], path=doc["path"], title=doc["title"],
                       content=doc["content"], type="media", meta=meta)
        self._schedule_vectors()
        return {"ok": True, "id": doc["id"], "kind": item["kind"], "described": bool(values)}

    def _remember_actions(self, messages: list[dict[str, Any]], user_content: str,
                          session_id: str, turn_author: Optional[dict[str, Any]]) -> None:
        """Résumé des appels d'outils du tour (sauf ceux du plugin) : un document « Actions », ou
        « Échec d'outil » quand un appel a échoué."""
        try:
            done = actions.turn_actions(messages, ignore=_OWN_TOOLS)
            doc = actions.summary(done, user_content)
        except Exception as exc:  # jamais bloquant
            logger.debug("whoosh-memory: actions du tour ignorées : %s", exc)
            return
        if doc is None:
            return
        if self._config.get("redact_secrets", True):  # arguments d'outils : jetons, clés…
            from .secrets_mask import mask_secrets

            doc = {k: mask_secrets(v)[0] for k, v in doc.items()}
        sid = session_id or self._session_id
        author = turn_author or {}
        meta = self._meta(author_id=str(author.get("id") or ""),
                          author_name=str(author.get("name") or ""))
        meta["session_id"] = sid
        doc_id = f"action:{sid}:{uuid.uuid4().hex[:12]}"
        index_dir = str(self._index_dir)
        self._submit(lambda: whoosh_add(index_dir, id=doc_id, path=f"session:{sid}",
                                        title=doc["title"], content=doc["content"],
                                        type="action", meta=meta))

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
        # La mémoire intégrée (MEMORY.md / USER.md) est celle du profil : portée « global ».
        meta = self._meta(scope="global")
        keep_archive = bool(self._config.get("memory_archive", True))

        def job() -> None:
            if action in ("replace", "remove"):
                old = previous or (content if action == "remove" else "")
                if old:
                    # Une entrée retirée de MEMORY.md / USER.md reste cherchable (archive) ;
                    # seul un oubli explicite (whoosh_forget) l'efface.
                    if keep_archive:
                        builtin_memory.archive_entry(index_dir, target, old)
                    else:
                        whoosh_forget(index_dir, id=_memory_doc_id(target, old))
            if action in ("add", "replace") and content:
                builtin_memory.add_entry(index_dir, target, content, meta)

        self._submit(job)

    def _sync_builtin_memory(self) -> dict[str, Any]:
        """Rattrape MEMORY.md / USER.md dans l'index (appelant : tient ``_index_lock``)."""
        result = builtin_memory.sync(
            self._hermes_home, self._index_dir, self._meta(scope="global"),
            archive=bool(self._config.get("memory_archive", True)),
        )
        if result["added"] or result["archived"] or result["removed"]:
            logger.info("whoosh-memory: MEMORY.md / USER.md synchronisés (%s)", result)
        return result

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
        if self._recall_mode() != "unified":
            hidden.add("whoosh_recall")  # même recherche que les outils séparés : inutile
        incoming = self._incoming_kinds()  # faits ou entités partagés par d'autres agents
        if (self._facts is None and not self._config.get("facts_extraction", False)
                and "facts" not in incoming):
            hidden.add("whoosh_facts")
        if not self._config.get("reflect_tool", False):
            hidden.add("whoosh_reflect")
        if self._media_mode() == "off":
            hidden.add("whoosh_media_keep")
        if self._entities is None and "entities" not in incoming and not (
                self._config.get("facts_extraction", False)
                and self._config.get("entities_extraction", False)):
            hidden.add("whoosh_entities")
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
        contexts = _csv(self._config.get("collections_manager_contexts", "cron"))
        admin_platforms = _csv(self._config.get("admin_platforms", "cli,tui,desktop"))
        return self._agent_context in contexts or self._platform in admin_platforms

    def _full_tool_schemas(self) -> list[dict[str, Any]]:
        return [
            {
                "name": "whoosh_search",
                "description": (
                    "Full-text search (BM25) in whoosh-memory's local store (conversations, "
                    "memory, notes), filterable by platform, author and date."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {"type": "string", "description": "Text to search for."},
                        "expand": {
                            "type": "string",
                            "enum": ["auto", "off"],
                            "description": "auto (default): also searches synonyms from the "
                            "dictionaries, listed in expanded_terms; off: exact words only.",
                        },
                        "limit": {
                            "type": "integer",
                            "description": "Number of results (1 to 20, default 5).",
                            "minimum": 1,
                            "maximum": 20,
                        },
                        "platform": {
                            "type": "string",
                            "description": "telegram, discord, cli… (source platform).",
                        },
                        "author": {"type": "string",
                                   "description": "Name, ID or user_<hash> as shown to you."},
                        "since": {"type": "string", "description": "Date YYYY-MM-DD."},
                        "until": {"type": "string", "description": "Date YYYY-MM-DD (inclusive)."},
                        "this_chat": {
                            "type": "boolean",
                            "description": "Only this conversation.",
                        },
                    },
                    "required": ["query"],
                    "additionalProperties": False,
                },
            },
            {
                "name": "whoosh_feedback",
                "description": (
                    "Say whether a recalled memory (by its id) helped: helpful, unhelpful or "
                    "outdated. Ranking learns from it; outdated memories sink. pin / unpin: "
                    "keep an important memory on top and out of the retention purge."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "id": {"type": "string", "description": "Memory id from a result."},
                        "verdict": {"type": "string",
                                    "enum": ["helpful", "unhelpful", "outdated", "pin",
                                             "unpin"]},
                        "note": {"type": "string", "description": "Why (optional)."},
                    },
                    "required": ["id", "verdict"],
                    "additionalProperties": False,
                },
            },
            {
                "name": "whoosh_recall",
                "description": (
                    "One search over memory, research and recall collections, merged and ranked "
                    "together (the same as the automatic recall). Each line says its source."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {"type": "string"},
                        "sources": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "memory, veille, collections or collection names "
                            "(all by default).",
                        },
                        "limit": {"type": "integer", "minimum": 1, "maximum": 20},
                        "explain": {
                            "type": "boolean",
                            "description": "Add rank in source, weight and scores.",
                        },
                    },
                    "required": ["query"],
                    "additionalProperties": False,
                },
            },
            {
                "name": "whoosh_facts",
                "description": (
                    "Facts learned from past conversations (preferences, decisions, "
                    "commitments), each with its source turns and dates. list: current facts; "
                    "history: every value an attribute had, newest first (e.g. what the user "
                    "used before); at: what was true on a given date; retract: mark a fact as "
                    "wrong. Facts shared by another agent have an agent/... id (read-only)."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "action": {"type": "string",
                                   "enum": ["list", "history", "at", "retract"]},
                        "subject": {"type": "string", "description": "history, at: e.g. user"},
                        "attribute": {"type": "string",
                                      "description": "history; at: optional (all if empty)"},
                        "id": {"type": "string",
                               "description": "retract: fact id; history, at: instead of "
                                              "subject and attribute"},
                        "date": {"type": "string", "description": "at: YYYY-MM-DD"},
                        "query": {"type": "string", "description": "list: filter words"},
                    },
                    "required": ["action"],
                    "additionalProperties": False,
                },
            },
            {
                "name": "whoosh_media_keep",
                "description": (
                    "Keep a photo, GIF or video the user just sent you: a lasting copy, described "
                    "by the vision model, searchable later with whoosh_search (\"the photo of the "
                    "beach Marie sent\"). Without path, keeps the media of the current message. "
                    "Visible only in this conversation."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "path": {"type": "string",
                                 "description": "Path of the received file, as in the message"},
                        "note": {"type": "string",
                                 "description": "What to remember about it (who, why)"},
                    },
                    "additionalProperties": False,
                },
            },
            {
                "name": "whoosh_reflect",
                "description": (
                    "Answer a question by combining several memories (past conversations, facts, "
                    "notes, collections) — e.g. what changed, what was decided, a timeline. "
                    "Uses one call to the auxiliary model; returns the answer, its confidence, "
                    "the memories used (ids) and what is missing. Prefer whoosh_search for a "
                    "single fact."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "question": {"type": "string"},
                        "sources": {"type": "array", "items": {"type": "string"},
                                    "description": "Optional: memory, veille or collection "
                                                   "names to search (default: all)"},
                    },
                    "required": ["question"],
                    "additionalProperties": False,
                },
            },
            {
                "name": "whoosh_entities",
                "description": (
                    "People, projects, organizations, places and tools named in past "
                    "conversations, and how they relate. list: known entities (filter by words "
                    "or type); show: one entity with its relations and facts; path: how two "
                    "entities are linked (name and to); delete: remove a wrong entity and its "
                    "relations. Entities shared by another agent have an agent/... id "
                    "(read-only)."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "action": {"type": "string",
                                   "enum": ["list", "show", "path", "delete"]},
                        "to": {"type": "string",
                               "description": "path: the other entity (name or alias)"},
                        "name": {"type": "string", "description": "show: name or alias"},
                        "id": {"type": "string", "description": "show/delete: entity id"},
                        "query": {"type": "string", "description": "list: filter words"},
                        "type": {"type": "string", "enum": list(entities.TYPES),
                                 "description": "list: filter"},
                    },
                    "required": ["action"],
                    "additionalProperties": False,
                },
            },
            {
                "name": "whoosh_open",
                "description": "Read a memory document by id (or path), page by page.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "id": {"type": "string", "description": "id returned by whoosh_search."},
                        "path": {"type": "string", "description": "Document path."},
                        "offset": {"type": "integer", "minimum": 0, "description": "Default 0."},
                        "max_chars": {
                            "type": "integer",
                            "minimum": 1,
                            "maximum": 20000,
                            "description": "Default 4000.",
                        },
                    },
                    "additionalProperties": False,
                },
            },
            {
                "name": "whoosh_add",
                "description": "Explicitly save a note in local memory.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "title": {"type": "string", "description": "Short title."},
                        "content": {"type": "string", "description": "Text to remember."},
                        "expires": {"type": "string",
                                    "description": "Optional: when the note stops being true "
                                                   "(YYYY-MM-DD, or 30d, 12h, 2w). It is then "
                                                   "no longer recalled, and deleted."},
                    },
                    "required": ["content"],
                    "additionalProperties": False,
                },
            },
            {
                "name": "whoosh_forget",
                "description": "Delete a document by id (or all documents of a path).",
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
                    "Search the content of this agent's enabled skills (procedures, commands, "
                    "examples, attached files) and return the relevant skill and section; "
                    "\"conditions\" lists the toolsets a skill needs. Then load the skill with "
                    "skill_view."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {"type": "string", "description": "What you are looking for."},
                        "limit": {"type": "integer", "minimum": 1, "maximum": 10},
                        "category": {
                            "type": "string",
                            "description": "Category (parent folder), e.g. devops.",
                        },
                    },
                    "required": ["query"],
                    "additionalProperties": False,
                },
            },
            {
                "name": "whoosh_reindex",
                "description": "Reindex a dedicated index (skills). full=true rebuilds everything.",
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
                    "Test the configured vision backend on a local image and return its "
                    "description (caption, tags, visible text). Used to check the setup."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "path": {"type": "string", "description": "Absolute path of the image."},
                    },
                    "required": ["path"],
                    "additionalProperties": False,
                },
            },
            {
                "name": "whoosh_vision_mcp_list",
                "description": (
                    "List the MCP servers declared in Hermes (usable or not by the vision "
                    "backend); with server, also list that server's tools and their parameters, "
                    "to fill vision_mcp_tool and vision_mcp_image_arg."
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
                    "Manage collections (indexes dedicated to specific content). action=types: "
                    "kinds, their base fields and default schema; templates: ready-made and "
                    "saved schema templates (kind filters), create with template=<id> to use "
                    "one; save_template: save the schema of collection name (or schema + kind) "
                    "as a template of this agent, with title; delete_template: remove a "
                    "saved template (admin); list: collections, state and "
                    "schema; create / update: set name, description, source folders, filters, "
                    "schema; index: (re)index the sources; drop: delete (confirm = name). Every "
                    "kind can have a schema of extra fields: photos (filled by the vision "
                    "model), files (filled from document metadata), veille (filled by "
                    "whoosh_veille_add) and records (entries you fill with "
                    "whoosh_collection_add). See skill whoosh-memory:collections."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "action": {
                            "type": "string",
                            "enum": ["types", "templates", "list", "check", "create", "update",
                                     "index", "drop", "save_template", "delete_template"],
                            "description": "check: what the index really holds for one "
                            "collection (value counts, empty fields, entries off the schema, "
                            "failed photo descriptions).",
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
                        "schema": {
                            "type": "object",
                            "description": (
                                "Extra fields, any kind: {\"fields\": [{name, type: text|choice|"
                                "keywords|number|date|embedding, values (choice), description, "
                                "required, source (embedding)}]} or an example entry. Start "
                                "from the kind's default_schema (action=types). update: adding "
                                "fields is fine; changing a field's type is refused."
                            ),
                        },
                        "template": {
                            "type": "string",
                            "description": "create: id of a template (action=templates) whose "
                            "schema is used when schema is omitted; save_template / "
                            "delete_template: template id (optional on save: from title).",
                        },
                        "title": {
                            "type": "string",
                            "description": "save_template: template title.",
                        },
                        "scope": {
                            "type": "string",
                            "enum": ["profile", "shared"],
                            "description": "save_template: profile (default, this agent "
                            "only) or shared (every agent; admin, when templates_shared is on).",
                        },
                        "photo_schema": {
                            "type": "object",
                            "description": (
                                "Fields of a photo collection: example entry "
                                "({\"level\": \"soft / suggestive / nsfw\", \"keywords\": [], "
                                "\"short_description\": \"...\"}) or explicit form "
                                "{name: {type: text|choice|keywords|number, values, description}}."
                            ),
                        },
                        "prompt": {
                            "type": "string",
                            "description": (
                                "Photos: the collection's own instructions (context, style). "
                                "{fields} is replaced by the list of fields."
                            ),
                        },
                        "kind": {
                            "type": "string",
                            "enum": ["files", "photos", "veille", "records"],
                            "description": "create: files (default), photos (with a schema), "
                            "veille (web research, filled by whoosh_veille_add) or records "
                            "(entries filled by whoosh_collection_add, no source folder).",
                        },
                        "settings": {
                            "type": "object",
                            "description": "Research (veille): half_life_days, max_age_days, "
                            "prefetch, prefetch_top_k, prefetch_days, prefetch_max_chars.",
                        },
                        "synonyms": {
                            "type": "object",
                            "description": "{word: [synonyms]} searched with a lower weight "
                            "(one-way; a key of several words applies when all are in the query).",
                        },
                        "query_bridge": {
                            "type": "string",
                            "enum": ["", "fr-en"],
                            "description": "fr-en: French queries also search the English "
                            "equivalents (photo captions written in English).",
                        },
                        "prompt_mode": {
                            "type": "string",
                            "enum": ["complete", "replace"],
                            "description": (
                                "complete: instructions + field instructions (default); replace: "
                                "instructions only (small model answering in free text)."
                            ),
                        },
                        "media": {
                            "type": "string",
                            "enum": ["images", "videos"],
                            "description": "photos: videos = animated GIFs and short videos "
                            "(MCP vision server only).",
                        },
                        "vision_tool": {
                            "type": "string",
                            "description": "photos: MCP tool for this collection ('' = setting).",
                        },
                        "limit": {
                            "type": "integer",
                            "minimum": 0,
                            "description": "index (photos): maximum number of images to describe.",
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
                    "Put content you produced (summary, procedure, report) into a files "
                    "collection, or an entry into a records collection. fields: values of the "
                    "collection's schema (see list), checked; an error lists the expected "
                    "fields. Same path = replacement."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "collection": {"type": "string"},
                        "title": {"type": "string"},
                        "content": {"type": "string"},
                        "tags": {"type": "array", "items": {"type": "string"}},
                        "path": {"type": "string", "description": "Optional stable key."},
                        "fields": {
                            "type": "object",
                            "description": "Schema values, e.g. {\"status\": \"done\", "
                            "\"date\": \"2026-12-13\"}.",
                        },
                    },
                    "required": ["collection"],
                    "additionalProperties": False,
                },
            },
            {
                "name": "whoosh_collection_search",
                "description": (
                    "Search one or more collections (all accessible ones if collections is "
                    "omitted). Returns file, note or record, excerpt and score, with the schema "
                    "field values; for a photo collection, path and field values. where filters "
                    "schema fields (query then optional). Collections shared by another agent "
                    "are named agent/collection (read-only)."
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
                                "{field: value} on schema fields. choice: exact value or list "
                                "(any of them); keywords: word or list (all of them); number: "
                                "number or {min, max}; date: YYYY-MM-DD, a prefix (2026-11) or "
                                "{min, max}; text: words searched in that field."
                            ),
                        },
                        "fields": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "Photos: fields to return (all by default).",
                        },
                        "expand": {
                            "type": "string",
                            "enum": ["auto", "off"],
                            "description": "auto (default): also searches synonyms from the "
                            "dictionaries, listed in expanded_terms; off: exact words only.",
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
                    "Save a research source (article, announcement, trend) in a research "
                    "(veille) collection. One URL = one entry: sending it again updates the entry "
                    "and increases its counter. Summarize in your own words, never copy the "
                    "article."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "url": {"type": "string"},
                        "title": {"type": "string"},
                        "summary": {"type": "string", "description": "2 to 5 sentences."},
                        "key_points": {"type": "array", "items": {"type": "string"}},
                        "topics": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "Short topics, e.g. ai, erp, raspberry.",
                        },
                        "published_at": {
                            "type": "string",
                            "description": "Publication date YYYY-MM-DD if known.",
                        },
                        "lang": {"type": "string"},
                        "collection": {
                            "type": "string",
                            "description": (
                                "Research collection (optional if there is only one)."
                            ),
                        },
                        "fields": {
                            "type": "object",
                            "description": "Values of the collection's extra fields, if it has "
                            "some (see whoosh_collections list).",
                        },
                    },
                    "required": ["url", "title", "summary"],
                    "additionalProperties": False,
                },
            },
            {
                "name": "whoosh_veille_search",
                "description": (
                    "Search saved research (recent sources rank higher). Without query: the "
                    "most recent entries, filterable by topic and date."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {"type": "string"},
                        "topics": {"type": "array", "items": {"type": "string"}},
                        "since_days": {"type": "integer", "minimum": 1},
                        "collections": {"type": "array", "items": {"type": "string"}},
                        "limit": {"type": "integer", "minimum": 1, "maximum": 20},
                    },
                    "additionalProperties": False,
                },
            },
            {
                "name": "whoosh_stats",
                "description": "Local memory statistics (number of documents per type).",
                "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
            },
        ]

    def handle_tool_call(self, tool_name: str, args: dict[str, Any], **kwargs) -> str:
        try:
            result = self._dispatch(tool_name, args or {})
        except Exception as exc:
            logger.warning("whoosh-memory: outil %s en échec: %s", tool_name, exc)
            result = {"error": f"{type(exc).__name__}: {exc}"}
        if self._initialized and tool_name in _LOGGED_TOOLS:
            args = args or {}
            target = args.get("collections") or args.get("collection") or args.get("name") or ""
            if isinstance(target, list):
                target = ", ".join(str(t) for t in target)
            self._log_access(
                tool_name, target=str(target or ""),
                query=str(args.get("query") or args.get("id") or args.get("path") or ""),
                count=access_log.summary_of(result),
                error=bool(isinstance(result, dict) and result.get("error")))
        return json.dumps(result, ensure_ascii=False, default=str)

    def _log_access(self, action: str, *, target: str = "", query: str = "",
                    count: Optional[int] = None, error: bool = False,
                    data_dir: Optional[Path] = None, direction: str = "") -> None:
        """Une ligne du journal des accès (réglage ``access_log``). ``data_dir`` : celui d'un
        autre agent, pour un accès à une de ses collections partagées."""
        if self._data_dir is None or not self._config.get("access_log", True):
            return
        redact = None
        if self._config.get("redact_secrets", True):
            from .secrets_mask import mask_secrets

            def redact(text: str) -> str:
                return mask_secrets(text)[0]
        access_log.write(data_dir or self._data_dir, {
            "agent": self._profile, "action": action, "target": target, "query": query,
            "count": count, "error": error or None, "direction": direction,
            "platform": self._platform, "chat": self._chat.get("chat_name") or
            self._chat.get("chat_id"), "user": self._turn_author_name or
            self._chat.get("user_name") or self._turn_author_id or self._user_id,
            "session": self._session_id}, redact=redact)

    def _dispatch(self, tool_name: str, args: dict[str, Any]) -> Any:
        if not self._initialized:
            return {"error": "whoosh-memory n'est pas initialisé"}
        index_dir = str(self._index_dir)

        if tool_name == "whoosh_search":
            query = str(args.get("query") or "").strip()
            if not query:
                return {"error": "query est obligatoire"}
            limit = min(max(int(args.get("limit", 5)), 1), 20)
            wanted = limit
            if self._config.get("rerank_model"):  # plus de candidats pour le reclassement
                limit = max(limit, int(self._config.get("rerank_candidates", 20) or 20))
            filters = self._search_filters(args)
            exp = self._memory_expansion(self._expansion_mode(args), allow_prf=True)
            period = None if (args.get("since") or args.get("until")) \
                else self._query_period(query)
            extra = self._search_kwargs()
            with self._index_lock:
                hits = []
                if period is not None:
                    hits = whoosh_search(
                        index_dir, query, top_k=limit, expansion=exp,
                        filters={**(filters or {}), "since": period[0], "until": period[1]},
                        **extra)
                    if not hits:
                        period = None
                if not hits:
                    hits = whoosh_search(index_dir, query, top_k=limit, filters=filters,
                                         expansion=exp, **extra)
            hits = self._feedback.apply(hits)
            gone = self._hidden_ids()
            hits = [h for h in hits if h.doc_id not in gone]
            hits, notes = self._rerank(query, hits)
            out: dict[str, Any] = {"results": [_hit_dict(h) for h in hits[:wanted]]}
            if notes:
                for item in out["results"]:
                    if item.get("doc_id") in notes:
                        item["rerank_score"] = notes[item["doc_id"]]
            if period is not None:
                out["period"] = {"since": _iso_date(period[0]), "until": _iso_date(period[1])}
            if exp is not None and exp.added:
                out["expanded_terms"] = exp.added
            return out

        if tool_name == "whoosh_feedback":
            doc_id = str(args.get("id") or "").strip()
            verdict = str(args.get("verdict") or "").strip().lower()
            if not doc_id:
                return {"error": "id est obligatoire"}
            if verdict in ("pin", "unpin"):
                entry = self._feedback.set_pinned(doc_id, verdict == "pin")
                return {"ok": True, "id": doc_id, "pinned": bool(entry.get("pinned"))}
            try:
                entry = self._feedback.record(doc_id, verdict, str(args.get("note") or ""))
            except ValueError as exc:
                return {"error": str(exc)}
            if verdict in ("used", "helpful"):
                self._usage.note_used(doc_id)
            return {"ok": True, "id": doc_id, "weight": entry["weight"]}

        if tool_name == "whoosh_facts":
            return self._facts_tool(args)

        if tool_name == "whoosh_entities":
            return self._entities_tool(args)

        if tool_name == "whoosh_media_keep":
            if self._media_mode() == "off":
                return {"error": "mémoire visuelle désactivée (réglage media_memory)"}
            wanted = str(args.get("path") or "").strip()
            paths = media.received(wanted, self._hermes_home) if wanted else \
                list(self._pending_media)
            if not paths:
                return {"error": "aucun média reçu dans ce message (ou fichier déjà supprimé "
                                 "du cache)"}
            meta = self._meta()
            meta["session_id"] = self._session_id
            kept = [self._keep_media(p, meta, note=str(args.get("note") or "")[:500])
                    for p in paths[:5]]
            return {"kept": kept}

        if tool_name == "whoosh_reflect":
            question = str(args.get("question") or "").strip()
            if not question:
                return {"error": "question requise"}
            recalled = self.recall(question, session_id=self._session_id,
                                   sources=args.get("sources") or None,
                                   limit=reflect.MAX_SOURCES, prefetch=False)
            return reflect.reflect(question, recalled["lines"], llm=self._reflect_llm)

        if tool_name == "whoosh_recall":
            query = str(args.get("query") or "").strip()
            if not query:
                return {"error": "query est obligatoire"}
            limit = min(max(int(args.get("limit", 8)), 1), 20)
            recalled = self.recall(query, sources=args.get("sources") or None, limit=limit,
                                   prefetch=False)
            keys = (("source", "id", "text", "rank_in_source", "weight", "score", "raw_score")
                    if args.get("explain") else ("source", "id", "text"))
            return {"results": [{k: line[k] for k in keys} for line in recalled["lines"]]}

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
            if doc.get("doc_id") or args.get("id"):
                self._usage.note_used(str(doc.get("doc_id") or args.get("id")))
            return doc

        if tool_name == "whoosh_add":
            content = str(args.get("content") or "").strip()
            if not content:
                return {"error": "content est obligatoire"}
            until = expiry.parse(args.get("expires")) if args.get("expires") else None
            if args.get("expires") and until is None:
                return {"error": "expires : date future AAAA-MM-JJ ou durée (30d, 12h, 2w)"}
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
            if until is not None:
                self._expiry.set(doc_id, until)
            self._schedule_vectors()
            out_add: dict[str, Any] = {"ok": True, "id": doc_id}
            if until is not None:
                out_add["expires"] = time.strftime("%Y-%m-%d %H:%M", time.gmtime(until)) + " UTC"
            return out_add

        if tool_name == "whoosh_forget":
            if not (args.get("id") or args.get("path")):
                return {"error": "id ou path est obligatoire"}
            if args.get("path") and (self._visibility() is not None or not self._is_admin()):
                return {"error": "suppression par path réservée à un admin, hors groupe"}
            self._flush()
            with self._index_lock:
                turn_ids: list[str] = []
                if args.get("id"):
                    doc = whoosh_open(index_dir, id=args.get("id"), max_chars=1)
                    if doc is None or not self._visible(doc.get("meta") or {}):
                        return {"error": "document introuvable"}
                    turn_ids = [str(args["id"])]
                elif self._facts is not None:
                    index = _Index(self._index_dir)
                    turn_ids = [d["id"] for d in index.list_docs([str(args["path"])])]
                    index.finish()
                removed = whoosh_forget(index_dir, id=args.get("id"), path=args.get("path"))
                if self._facts is not None and str(args.get("id", "")).startswith("fact:"):
                    self._facts.retract(str(args["id"]))
                    retracted = [str(args["id"])]
                else:
                    retracted = self._forget_facts_of(turn_ids)
            for doc_id in [*turn_ids, *retracted]:
                self._feedback.forget(doc_id)
                self._usage.forget(doc_id)
                media.remove_copy(doc_id, self._data_dir)
            self._expiry.forget([*turn_ids, *retracted])
            out: dict[str, Any] = {"removed": removed}
            if retracted:
                out["facts_retracted"] = retracted
            return out

        if tool_name == "whoosh_skill_search":
            if self._skills is None:
                return {"error": "index des skills désactivé ou indisponible"}
            query = str(args.get("query") or "").strip()
            if not query:
                return {"error": "query est obligatoire"}
            limit = min(max(int(args.get("limit", 5)), 1), 10)
            with self._skills_lock:
                self._ensure_skills_fresh()
                # Mêmes règles que la liste de skills de Hermes pour cet agent et ce canal :
                # désactivés (y compris pour ce canal), autre système, autres canaux.
                root, project = self._project_skills_index()
                results = search_with_project(
                    self._skills, project, query, limit=limit, project_root=root,
                    category=args.get("category"), platform=self._platform or None,
                )
            hint = "Charge le skill choisi avec skill_view(name)." if results else ""
            if root is not None and any(r.get("source") == "project" for r in results):
                hint += (" « source: project » : skill du dossier de travail de cette "
                         "conversation.")
            if any(r.get("conditions") for r in results):
                hint += (" « conditions » : outils dont le skill a besoin ; ignore-le si tu ne les "
                         "as pas.")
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
            if self._collections is None:
                return {"error": "collections indisponibles"}
            with self._collections_lock:
                try:
                    target = self._veille_target(str(args.get("collection") or "").strip())
                except CollectionError as exc:
                    return {"error": str(exc)}
                try:
                    result = self._collections.veille(target).add(
                        url=str(args.get("url") or ""),
                        title=str(args.get("title") or ""),
                        summary=str(args.get("summary") or ""),
                        key_points=args.get("key_points") or [],
                        topics=args.get("topics") or [],
                        published_at=args.get("published_at"),
                        collected_by=self._platform or "inconnu",
                        lang=str(args.get("lang") or ""),
                        fields=args.get("fields") or None,
                    )
                except ValueError as exc:  # SchemaError compris : message pour l'agent
                    return {"error": str(exc)}
            return {**result, "collection": target} if isinstance(result, dict) else result

        if tool_name == "whoosh_veille_search":
            if self._collections is None:
                return {"error": "collections indisponibles"}
            limit = min(max(int(args.get("limit", 5)), 1), 20)
            since = args.get("since_days")
            items: list[dict[str, Any]] = []
            with self._collections_lock:
                try:
                    wanted = [str(n) for n in args.get("collections") or []]
                    names = self._veille_collections(wanted)
                except CollectionError as exc:
                    return {"error": str(exc)}
                for name in names:
                    for item in self._collections.veille(name).search(
                        str(args.get("query") or ""),
                        topics=args.get("topics") or [],
                        since_days=float(since) if since else None,
                        limit=limit,
                    ):
                        items.append({"collection": name, **item})
            key = "score" if str(args.get("query") or "").strip() else "last_seen"
            items.sort(key=lambda i: str(i.get(key) or "") if key == "last_seen"
                       else float(i.get(key) or 0), reverse=True)
            return {"results": items[:limit], "collections": names}

        if tool_name == "whoosh_vision_mcp_list":
            return self._vision_mcp_list(str(args.get("server") or "").strip())

        if tool_name == "whoosh_vision_test":
            return self._vision_test(str(args.get("path") or ""))

        if tool_name == "whoosh_stats":
            with self._index_lock:
                stats = whoosh_stats(index_dir)
            from .deps import dependency_status

            deps = dependency_status()
            if not deps["ok"]:
                stats["dependencies"] = deps  # whoosh-ng absent : dire quoi faire
            if self._skills is not None:
                with self._skills_lock:
                    stats["skills_index"] = self._skills.stats()
            if self._collections is not None:
                with self._collections_lock:
                    stats["veille"] = {
                        n: self._collections.veille(n).stats()
                        for n in self._veille_collections()
                    }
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
            field, value = self._author_filter(author)
            eq[field] = value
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

    def _author_filter(self, author: str) -> tuple[str, str]:
        """Champ et valeur pour chercher un auteur : son identifiant, l'empreinte de Hermes
        (``user_<12 hexa>``, ce que voit le modèle avec ``privacy.redact_pii``) ou son nom.

        L'empreinte est retrouvée en hachant les identifiants présents dans l'index, comme Hermes
        (SHA-256, 12 premiers caractères) : rien à migrer, anciens souvenirs compris. Le filtre
        de visibilité reste appliqué par-dessus : une empreinte ne donne pas accès aux souvenirs
        d'un autre utilisateur."""
        ids = self._author_ids()
        if author in ids:
            return "author_id", author
        match = _HASHED_USER_RE.fullmatch(author.lower())
        if match:
            found = next((i for i in ids if author_hash(i) == match.group(1)), None)
            return "author_id", found or author  # empreinte inconnue : aucun résultat
        if author.isdigit():
            return "author_id", author
        return "author_key", author.lower()

    def _author_ids(self) -> set[str]:
        """Identifiants d'auteurs présents dans l'index mémoire (lexique du champ)."""
        try:
            index = _Index(self._index_dir)
            if index._whoosh is None:
                return set()
            with index._whoosh.searcher() as searcher:
                return {t.decode("utf-8", "replace") if isinstance(t, bytes) else str(t)
                        for t in searcher.lexicon("author_id")}
        except Exception as exc:  # champ absent (vieil index) ou index illisible
            logger.debug("whoosh-memory: lexique des auteurs illisible : %s", exc)
            return set()

    # -- collections -------------------------------------------------------------

    # -- expansion de requête (synonymes) --------------------------------------------

    def _expansion_mode(self, args: Optional[dict[str, Any]] = None) -> str:
        """Réglage ``query_expansion``, coupé par ``expand="off"`` dans l'appel d'un outil."""
        from .expansion import MODES

        if args and str(args.get("expand") or "auto").strip().lower() == "off":
            return "off"
        mode = str(self._config.get("query_expansion", "synonyms")).strip().lower()
        return mode if mode in MODES else "synonyms"

    def _memory_expansion(self, mode: str, *, allow_prf: bool) -> Any:
        """Synonymes de l'index mémoire : fournis et du profil (``synonyms.yaml``)."""
        from . import expansion

        if mode == "off" or not expansion.available():
            return None
        try:
            exp = expansion.Expansion(expansion.load_dictionary(self._hermes_home), mode=mode,
                                      allow_prf=allow_prf)
        except Exception as exc:
            logger.debug("whoosh-memory: synonymes indisponibles : %s", exc)
            return None
        return exp if exp.enabled else None

    def _collections_tool(self, tool_name: str, args: dict[str, Any]) -> Any:
        assert self._collections is not None
        colls = self._collections
        denied = {
            "error": "réservé à un admin ou à un agent autorisé "
            "(réglages admin_user_ids, admin_platforms, collections_manager_contexts)"
        }

        read_only = {"error": "collection partagée par un autre agent : lecture seule"}
        if tool_name == "whoosh_collection_search":
            visible = self._visible_collections()
            shared = self._shared.names() if self._shared is not None else []
            wanted = [str(n) for n in (args.get("collections") or [])]
            unknown = [n for n in wanted if n not in visible and n not in shared]
            if unknown:
                return {"error": f"collection inconnue ou inaccessible : {', '.join(unknown)}"}
            limit = min(max(int(args.get("limit", 5)), 1), 20)
            where = args.get("where") or {}
            if not isinstance(where, dict):
                return {"error": "where doit être un objet {champ: valeur}"}
            if not str(args.get("query") or "").strip() and not where:
                return {"error": "query ou where est obligatoire"}
            expanded: list[dict[str, Any]] = []
            local = [n for n in wanted if n in visible] if wanted else visible
            remote = [n for n in wanted if n in shared] if wanted else shared
            kwargs = dict(tags=args.get("tags") or [], limit=limit, where=where,
                          explicit=bool(wanted), return_fields=args.get("fields") or None,
                          expansion_mode=self._expansion_mode(args), expanded=expanded)
            results: list[dict[str, Any]] = []
            if local or not remote:
                with self._collections_lock:
                    results = colls.search(str(args.get("query") or ""), names=local, **kwargs)
            for qualified in remote:
                found = self._shared.resolve(qualified) if self._shared is not None else None
                if found is None:
                    continue
                src, name, other = found
                items = other.search(str(args.get("query") or ""), names=[name], **kwargs)
                for item in items:
                    item["collection"] = qualified
                    item["shared_from"] = src["agent"]
                results.extend(items)
                self._log_access("whoosh_collection_search", target=name, direction="in",
                                 query=str(args.get("query") or ""), count=len(items),
                                 data_dir=Path(src["home"]) / PROVIDER_NAME)
            if remote:
                results.sort(key=lambda r: -float(r.get("score") or 0.0))
                results = results[:limit]
            for item in results:
                if "/" not in str(item.get("collection") or ""):
                    short = self._summaries_of(str(item.get("collection") or "")).get(
                        str(item.get("path") or ""), {})
                    if short.get("summary"):
                        item["summary"] = short["summary"]
            out = {"results": results}
            if expanded:
                out["expanded_terms"] = expanded
            return out

        if tool_name == "whoosh_collection_add":
            if "/" in str(args.get("collection") or ""):
                return read_only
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
                    fields=args.get("fields") or None,
                )

        action = str(args.get("action") or "")
        name = str(args.get("name") or "").strip().lower()
        if action == "types":
            from . import collection_types, i18n

            return {"types": collection_types.types(i18n.hermes_language(self._hermes_home))}
        if action in ("templates", "save_template", "delete_template") or (
                action == "create" and args.get("template")):
            out = self._templates_action(action, name, args)
            if out is not None:
                return out
        if "/" in name:
            return read_only
        if action == "list":
            with self._collections_lock:
                listed = [colls.summary(n) for n in self._visible_collections()]
            for qualified in (self._shared.names() if self._shared is not None else []):
                found = self._shared.resolve(qualified) if self._shared is not None else None
                if found is None:
                    continue
                try:
                    summary = found[2].summary(found[1])
                except Exception:
                    continue
                listed.append({**summary, "name": qualified, "shared_from": found[0]["agent"],
                               "read_only": True, "sources": []})
            return {"collections": listed}
        if action == "check":
            if name not in self._visible_collections():
                return {"error": f"collection '{name}' inconnue ou privée"}
            with self._collections_lock:
                report = colls.preview(name, limit=5, problems_only=True)
            report["sample_problems"] = [
                {"path": i["path"], "problems": i["problems"], "values": i["values"]}
                for i in report.pop("items")]
            report["failures"] = report.get("failures", [])[:5]
            for key in ("offset", "limit", "matched"):
                report.pop(key, None)
            return report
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
                    kind=str(args.get("kind") or ""),
                    settings=args.get("settings"),
                    schema=args.get("schema"),
                    synonyms=args.get("synonyms"),
                    query_bridge=str(args.get("query_bridge") or ""),
                    media=str(args.get("media") or "images"),
                    vision_tool=str(args.get("vision_tool") or ""),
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
                    settings=args.get("settings"),
                    schema=args.get("schema"),
                    synonyms=args.get("synonyms"),
                    query_bridge=args.get("query_bridge"),
                    media=args.get("media"),
                    vision_tool=args.get("vision_tool"),
                )
        if action == "index":
            colls.get(name)  # erreur claire si inconnue
            return self._scan_collection(
                name, full=bool(args.get("full", False)), limit=args.get("limit")
            )
        return {"error": f"action inconnue : {action!r}"}

    def _templates_action(self, action: str, name: str,
                          args: dict[str, Any]) -> Optional[dict[str, Any]]:
        """Modèles de schéma ; ``create`` avec ``template`` : complète ``args`` et renvoie
        ``None`` pour continuer la création."""
        from . import i18n
        from .templates import TemplateError, Templates

        assert self._collections is not None
        lang = i18n.hermes_language(self._hermes_home)
        templates = Templates(self._hermes_home,
                              shared=bool(self._config.get("templates_shared", False)))
        try:
            if action == "templates":
                kind = str(args.get("kind") or "").strip().lower()
                return {"templates": templates.list(lang, kind)}
            if action == "create":
                tpl = templates.get(str(args["template"]), lang)
                kind = str(args.get("kind") or "").strip().lower()
                if kind and kind != tpl["kind"]:
                    return {"error": f"le modèle {tpl['id']} est pour le type {tpl['kind']}"}
                args["kind"] = tpl["kind"]
                if args.get("schema") is None and args.get("photo_schema") is None:
                    args["schema"] = tpl["schema"]
                if tpl.get("prompt") and not args.get("prompt"):
                    args["prompt"] = tpl["prompt"]
                return None
            if action == "save_template":
                if not self._can_manage_collections():
                    return {"error": "réservé à un admin ou à un agent autorisé"}
                scope = str(args.get("scope") or "profile").strip().lower()
                if scope == "shared" and not self._is_admin():
                    # Gérer les collections de ce profil ne permet pas d'en fournir aux autres.
                    return {"error": "modèle partagé : réservé à un admin"}
                schema, kind = args.get("schema"), str(args.get("kind") or "").strip().lower()
                prompt = str(args.get("prompt") or "")
                if name:
                    with self._collections_lock:
                        entry = self._collections.get(name)
                    schema = schema or {"fields": entry.get("fields") or []}
                    kind = kind or entry.get("kind", "files")
                    prompt = prompt or entry.get("prompt", "")
                return templates.save(
                    title=str(args.get("title") or ""), kind=kind, schema=schema,
                    description=str(args.get("description") or ""), prompt=prompt,
                    template_id=str(args.get("template") or ""),
                    created_by=self._turn_author_id or self._platform, scope=scope,
                )
            if not self._is_admin():
                return {"error": "suppression réservée à un admin"}
            return templates.delete(str(args.get("template") or ""))
        except TemplateError as exc:
            return {"error": str(exc)}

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
            self._schedule_summaries(name)
            return {"queued": True, "hint": "suivre l'avancement avec action=list (last_scan)"}
        with self._collections_lock:
            out = colls.scan(name, full=full, progress=progress)
        self._schedule_summaries(name)
        return out

    def _schedule_summaries(self, name: Optional[str] = None) -> None:
        """Résumés des documents (option ``collection_summaries``), en arrière-plan dans le
        thread d'écriture : jamais pendant un tour, jamais sans le réglage."""
        if (not self._config.get("collection_summaries", False) or self._collections is None
                or not self._writes_enabled or self._worker is None):
            return
        names = [name] if name else self._collections.names()
        per_run = int(self._config.get("collection_summaries_per_run", 20) or 20)

        def run() -> None:
            redact = None
            if self._config.get("redact_secrets", True):
                from .secrets_mask import mask_secrets

                def redact(text: str) -> str:
                    return mask_secrets(text)[0]
            for coll in names:
                try:
                    with self._collections_lock:
                        coll_summaries.refresh(self._collections, coll, limit=per_run,
                                               redact=redact, llm=self._summaries_llm)
                except Exception as exc:
                    logger.debug("whoosh-memory: résumés de %s reportés : %s", coll, exc)
                self._summary_cache.pop(coll, None)

        self._submit(run, lock=None)

    def _summaries_of(self, name: str) -> dict[str, dict[str, Any]]:
        """Résumés d'une collection, relus au plus toutes les 30 s."""
        if not self._config.get("collection_summaries", False) or self._collections is None:
            return {}
        cached = self._summary_cache.get(name)
        if cached and time.monotonic() - cached[0] < 30:
            return cached[1]
        data = coll_summaries.load(self._collections.base_dir, name)
        self._summary_cache[name] = (time.monotonic(), data)
        return data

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
        # Même confinement que les collections et la page : HERMES_HOME et
        # collections_allowed_roots, liens symboliques résolus.
        if self._collections is None:
            return {"error": "collections indisponibles : chemin non vérifiable"}
        try:
            path = self._collections.check_path(path)
        except CollectionError as exc:
            return {"error": str(exc)}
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
            # Un message d'erreur de connexion peut citer l'URL (jeton compris) : jamais au modèle.
            out["error"] = re.sub(r"[A-Za-z][A-Za-z0-9+.-]*://\S+", "<adresse>", str(exc))
        return out

    # -- configuration -------------------------------------------------------------

    def get_config_schema(self) -> list[dict[str, Any]]:
        """Aucun réglage dans la page Configuration › Mémoire de Hermes ni dans
        ``hermes memory setup`` (``[]``, permis par le contrat) : tous les réglages se règlent à
        un seul endroit, les onglets Réglages et Vision de la page Whoosh Memory
        (:meth:`grouped_settings_schema`). Même ``config.json``, écrit par :meth:`save_config`."""
        return []

    def tab_settings_schema(self, lang: str = "fr") -> list[dict[str, Any]]:
        """Sections de réglages de la page Whoosh Memory : ``[{id, title, fields}]``, libellés
        en ``lang`` (fr, sinon anglais)."""
        from . import i18n

        fields = i18n.localize_fields(
            [f for f in self._all_settings() if _is_tab_key(f["key"])], lang)
        sections = []
        for section_id, title, prefixes in TAB_SECTIONS:
            # Dans l'ordre des préfixes : le modèle de vision avant les réglages des photos.
            chosen = [f for prefix in prefixes for f in fields if f["key"].startswith(prefix)]
            if chosen:
                sections.append({"id": section_id, "title": i18n.tr(title, lang),
                                 "fields": chosen})
        return sections

    def grouped_settings_schema(self, lang: str = "fr") -> list[dict[str, Any]]:
        """Tous les réglages, rangés pour les onglets Réglages et Vision de la page :
        ``[{id, area, title, description, fields}]``, ``area`` valant ``settings`` ou
        ``vision``. Libellés en ``lang`` (fr, sinon anglais)."""
        from . import i18n

        fields = i18n.localize_fields(self._all_settings(), lang)
        by_key = {f["key"]: f for f in fields}
        placed: set[str] = set()
        out: list[dict[str, Any]] = []

        def take(keys: tuple[str, ...]) -> list[dict[str, Any]]:
            chosen = []
            for key in keys:
                matches = ([f for f in fields if f["key"].startswith(key)] if key.endswith("_")
                           else [by_key[key]] if key in by_key else [])
                for f in matches:
                    if f["key"] not in placed:
                        placed.add(f["key"])
                        chosen.append(f)
            return chosen

        for group_id, title, keys in VISION_GROUPS:
            out.append({"id": "vision-" + group_id, "area": "vision", "title": i18n.tr(title, lang),
                        "description": "", "fields": take(keys)})
        for group_id, title, text, keys in SETTING_GROUPS:
            out.append({"id": group_id, "area": "settings", "title": i18n.tr(title, lang),
                        "description": i18n.tr(text, lang), "fields": take(keys)})
        rest = [f for f in fields if f["key"] not in placed]
        if rest:
            content = next(g for g in out if g["id"] == "content")
            content["fields"].extend(rest)
        return [g for g in out if g["fields"]]

    def _all_settings(self) -> list[dict[str, Any]]:
        return [
            {
                "key": "index_sessions",
                "label": "Indexer les conversations",
                "description": "Indexer chaque tour de conversation.",
                "type": "boolean",
                "default": True,
            },
            {
                "key": "builtin_memory_sync",
                "label": "Synchroniser MEMORY.md et USER.md",
                "description": "Au démarrage, indexer les entrées de MEMORY.md et USER.md "
                "absentes de l'index (écrites avant le plugin ou à la main).",
                "type": "boolean",
                "default": True,
            },
            {
                "key": "memory_archive",
                "label": "Archiver les entrées retirées",
                "description": "Garder dans l'index, comme archive, les entrées retirées de "
                "MEMORY.md et USER.md (condensation, remplacement) au lieu de les effacer.",
                "type": "boolean",
                "default": True,
            },
            {
                "key": "memory_archive_weight",
                "label": "Poids des archives au rappel",
                "description": "Poids des entrées archivées au rappel automatique "
                "(1 : comme les autres souvenirs).",
                "type": "number",
                "default": 0.5,
            },
            {
                "key": "prefetch_top_k",
                "label": "Souvenirs injectés au plus",
                "description": "Nombre de souvenirs injectés avant chaque tour.",
                "type": "integer",
                "default": 3,
                "minimum": 0,
                "maximum": 10,
            },
            {
                "key": "prefetch_min_coverage",
                "label": "Seuil de pertinence du rappel automatique",
                "description": "Part (0 à 1) des mots de la question, pondérés par leur rareté, "
                "qu'un souvenir doit contenir pour être injecté avant le tour. Évite d'injecter "
                "des souvenirs sans rapport pour un seul mot commun. 0 : aucun seuil. Les outils "
                "de recherche de l'agent ne sont pas filtrés.",
                "type": "number",
                "default": 0.3,
                "minimum": 0,
                "maximum": 1,
            },
            {
                "key": "prefetch_max_chars",
                "label": "Taille max du rappel (caractères)",
                "description": "Budget de caractères du contexte injecté.",
                "type": "integer",
                "default": 3000,
                "minimum": 200,
                "maximum": 20000,
            },
            {
                "key": "skills_project_dirs",
                "label": "Inclure les skills du dossier de travail",
                "description": "Comme Hermes : quand le dossier de travail de la conversation est "
                "dans un dépôt git listé dans skills.trusted_project_dirs, ses skills "
                "(.hermes/skills, .agents/skills) sont cherchés aussi, dans un index à part.",
                "type": "boolean",
                "default": True,
            },
            {
                "key": "prefetch_bot_turns",
                "label": "Rappeler les messages des autres agents",
                "description": "Désactivé (conseillé) : dans un groupe, les messages écrits par "
                "d'autres bots restent cherchables (whoosh_search, marqués author_is_bot) mais ne "
                "sont pas injectés avant chaque tour, pour que l'agent ne les prenne pas pour les "
                "siens.",
                "type": "boolean",
                "default": False,
            },
            {
                "key": "query_expansion",
                "label": "Synonymes dans les recherches",
                "description": "synonyms (conseillé) : une recherche trouve aussi les synonymes "
                "des dictionnaires fournis, de synonyms.yaml du profil et de la collection, avec "
                "un poids plus faible ; synonyms+prf : en plus, des mots des meilleurs résultats "
                "(outils seulement, jamais au rappel automatique) ; off : mots exacts.",
                "type": "string",
                "choices": ["off", "synonyms", "synonyms+prf"],
                "default": "synonyms",
            },
            {
                "key": "query_variations",
                "label": "Formes anglaises des mots",
                "description": "auto : quand Hermes est en anglais, une recherche trouve aussi le "
                "pluriel et les conjugaisons d'un mot (refund → refunds, refunded) ; on / off : "
                "toujours / jamais. Mesuré : nettement mieux en anglais, un peu moins bien en "
                "français.",
                "type": "string",
                "choices": ["auto", "on", "off"],
                "default": "auto",
            },
            {
                "key": "embedding_provider",
                "label": "Recherche par le sens (embeddings)",
                "description": "none : recherche par mots seulement. Sinon, chaque souvenir reçoit "
                "un vecteur calculé en arrière-plan par un modèle local, et la recherche combine "
                "mots et sens (hybride) une fois tous les souvenirs vectorisés. libembedding : "
                "léger, conseillé sur ARM et petites machines ; fastembed : ONNX ; "
                "sentence-transformers : PyTorch ; ollama : serveur Ollama. Le paquet du "
                "fournisseur doit être installé dans l'environnement de Hermes ; le modèle est "
                "téléchargé au premier usage.",
                "type": "string",
                "choices": ["none", "libembedding", "fastembed", "sentence-transformers", "ollama"],
                "default": "none",
            },
            {
                "key": "embedding_model",
                "label": "Modèle d'embeddings",
                "description": "Nom du modèle chez le fournisseur. Défaut multilingue "
                "(multilingual-e5-small, 384 dimensions). Changer de modèle relance le calcul de "
                "tous les vecteurs ; la recherche reste par mots pendant ce temps.",
                "type": "string",
                "default": "multilingual-e5-small",
                "options": "embedding_model",
                "when": {"embedding_provider": ["libembedding", "fastembed",
                                                "sentence-transformers", "ollama"]},
            },
            {
                "key": "prefetch_min_similarity",
                "label": "Seuil de similarité du rappel automatique",
                "description": "En recherche hybride, un souvenir sans assez de mots en commun "
                "avec la question est quand même injecté si la similarité de son vecteur atteint "
                "ce seuil (0 à 1). 0 : valeur conseillée pour le modèle (E5 : 0,84 ; BGE : 0,62).",
                "type": "number",
                "default": 0,
                "minimum": 0,
                "maximum": 1,
                "when": {"embedding_provider": ["libembedding", "fastembed",
                                                "sentence-transformers", "ollama"]},
            },
            {
                "key": "facts_consolidation",
                "label": "Consolidation des faits par le modèle",
                "description": "Une fois par jour au démarrage, le modèle auxiliaire relit les "
                "faits de chaque sujet : il fusionne les doublons, remplace les valeurs périmées, "
                "signale les contradictions (« à revoir », sans trancher) et écrit un résumé du "
                "sujet. Rien n'est effacé. Sans ce réglage, seuls les doublons évidents sont "
                "fusionnés, sans modèle. Au plus 10 appels par passage.",
                "type": "boolean",
                "default": False,
            },
            {
                "key": "memory_retention_days",
                "label": "Durée de conservation des conversations (jours)",
                "description": "Au démarrage, les tours de conversation plus anciens sont "
                "supprimés de la mémoire, sauf les souvenirs épinglés. Les faits, notes et "
                "entrées de MEMORY.md restent. 0 : tout garder.",
                "type": "integer",
                "default": 0,
                "minimum": 0,
                "maximum": 36500,
            },
            {
                "key": "usage_decay",
                "label": "Oublier ce qui ne sert plus",
                "description": "Un tour de conversation ou une action jamais rappelé ni utilisé "
                "depuis longtemps pèse moins dans le rappel, puis est proposé à l'archivage. "
                "Archiver ne supprime rien : le souvenir sort de la recherche et se restaure "
                "dans l'onglet Mémoire. Les souvenirs épinglés, les faits, le profil, les "
                "notes explicites, les médias et les collections ne sont jamais concernés.",
                "type": "boolean",
                "default": False,
            },
            {
                "key": "usage_decay_days",
                "label": "Jours sans usage avant que le poids baisse",
                "description": "Au-delà, le poids du souvenir descend progressivement.",
                "type": "integer",
                "default": 90,
                "minimum": 7,
                "maximum": 3650,
            },
            {
                "key": "usage_archive_days",
                "label": "Jours sans usage avant l'archivage",
                "description": "Au-delà, le souvenir est proposé à l'archivage (ou archivé, "
                "selon le mode).",
                "type": "integer",
                "default": 180,
                "minimum": 14,
                "maximum": 3650,
            },
            {
                "key": "usage_archive_mode",
                "label": "Archivage des souvenirs inutilisés",
                "description": "propose : la liste est dans l'onglet Mémoire, vous confirmez ; "
                "auto : archivés au démarrage, restaurables.",
                "type": "string",
                "choices": ["propose", "auto"],
                "default": "propose",
            },
            {
                "key": "facts_extraction",
                "label": "Faits tirés des conversations",
                "description": "En fin de conversation, le modèle auxiliaire de Hermes (tâche "
                "whoosh_memory_facts) en extrait les faits durables : préférences, décisions, "
                "engagements. Chacun garde ses sources et ses dates ; une nouvelle valeur remplace "
                "l'ancienne sans l'effacer (historique avec whoosh_facts). Un appel au modèle par "
                "conversation.",
                "type": "boolean",
                "default": False,
            },
            {
                "key": "query_rewrite",
                "label": "Réécrire les messages longs pour le rappel",
                "description": "Pour un message long (collage, consigne détaillée), le modèle "
                "auxiliaire de Hermes en tire une courte question de recherche avant le rappel "
                "(tâche memory_query_rewrite, la même pour tous les fournisseurs de mémoire). Un "
                "appel au modèle par message long ; en cas d'échec, le message est cherché tel "
                "quel.",
                "type": "boolean",
                "default": False,
            },
            {
                "key": "query_rewrite_min_chars",
                "label": "Longueur à partir de laquelle réécrire (caractères)",
                "description": "Les messages plus courts sont cherchés tels quels.",
                "type": "integer",
                "default": 280,
                "minimum": 50,
                "maximum": 5000,
            },
            {
                "key": "user_profile",
                "label": "Profil de l'utilisateur dans le rappel",
                "description": "En conversation privée, met en tête du rappel ce que les faits "
                "disent de la personne qui écrit (contraintes, préférences, objectifs), ou le "
                "résumé « user » écrit par la consolidation. Jamais dans un groupe. Demande les "
                "faits tirés des conversations ; sans appel au modèle.",
                "type": "boolean",
                "default": True,
            },
            {
                "key": "user_profile_max_chars",
                "label": "Taille du profil (caractères)",
                "description": "Budget du profil de l'utilisateur dans le rappel.",
                "type": "integer",
                "default": 500,
                "minimum": 100,
                "maximum": 3000,
            },
            {
                "key": "reflect_tool",
                "label": "Outil de synthèse (whoosh_reflect)",
                "description": "Donne à l'agent un outil qui répond à une question en combinant "
                "plusieurs souvenirs (ce qui a changé, ce qui a été décidé, une chronologie), "
                "avec les souvenirs utilisés et ce qui manque. Chaque usage fait un appel au "
                "modèle auxiliaire de Hermes (tâche whoosh_memory_reflect).",
                "type": "boolean",
                "default": False,
            },
            {
                "key": "rerank_model",
                "label": "Modèle de reclassement",
                "description": "Vide : aucun. Sinon un cross-encoder local de libembedding-ng "
                "(conseillé : onnx-community/gte-multilingual-reranker-base) relit les premiers "
                "résultats avec la question et les remet dans l'ordre. Plus précis, mais plus "
                "lent sur CPU "
                "(voir BENCHMARKS.md) : appliqué aux outils de recherche et à la synthèse, au "
                "rappel automatique seulement si « Reclasser aussi le rappel » est coché.",
                "type": "string",
                "default": "",
                "options": "rerank_model",
            },
            {
                "key": "rerank_candidates",
                "label": "Candidats à reclasser",
                "description": "Nombre de premiers résultats relus par le modèle de reclassement.",
                "type": "integer",
                "default": 20,
                "minimum": 5,
                "maximum": 50,
            },
            {
                "key": "rerank_in_recall",
                "label": "Reclasser aussi le rappel automatique",
                "description": "Applique le reclassement au rappel avant chaque message (ajoute "
                "sa latence à chaque tour).",
                "type": "boolean",
                "default": False,
            },
            {
                "key": "collection_summaries",
                "label": "Résumé court de chaque document des collections",
                "description": "Le modèle auxiliaire de Hermes résume chaque document en une "
                "phrase (tâche whoosh_memory_summaries), en arrière-plan après chaque "
                "indexation. Le rappel montre ce résumé au lieu d'un extrait, et la recherche "
                "l'ajoute aux résultats. Un appel au modèle par document nouveau ou modifié ; les "
                "photos sont ignorées.",
                "type": "boolean",
                "default": False,
            },
            {
                "key": "collection_summaries_per_run",
                "label": "Résumés par passage",
                "description": "Nombre maximal de documents résumés à chaque passage ; le reste "
                "suit aux passages suivants.",
                "type": "integer",
                "default": 20,
                "minimum": 1,
                "maximum": 500,
            },
            {
                "key": "recency_boost",
                "label": "Bonus des souvenirs récents",
                "description": "Un souvenir tout récent gagne jusqu'à ce pourcentage (0.2 = "
                "+20 %) ; le bonus diminue de moitié tous les « Demi-vie » jours. 0 = aucun. Un "
                "fait confirmé dans plus de deux conversations gagne aussi un peu (jusqu'à "
                "+20 %).",
                "type": "number",
                "default": 0.2,
                "minimum": 0,
                "maximum": 1,
                "step": 0.05,
            },
            {
                "key": "recency_half_life_days",
                "label": "Demi-vie du bonus de récence (jours)",
                "description": "Au bout de ce nombre de jours, le bonus de récence est divisé "
                "par deux.",
                "type": "integer",
                "default": 30,
                "minimum": 1,
                "maximum": 3650,
            },
            {
                "key": "media_memory",
                "label": "Mémoire visuelle (médias reçus)",
                "description": "Photos, GIF et vidéos qu'un utilisateur envoie à l'agent. Hermes "
                "les efface de son cache au bout de 24 h. auto : chaque média reçu est copié, "
                "décrit par le modèle de vision et gardé comme souvenir de la conversation "
                "(visible seulement là où il a été reçu) ; tool : l'agent décide avec "
                "whoosh_media_keep ; off : rien n'est gardé.",
                "type": "string",
                "choices": ["off", "auto", "tool"],
                "default": "off",
            },
            {
                "key": "media_video_tool",
                "label": "Outil MCP pour décrire les vidéos et GIF reçus",
                "description": "Outil du serveur MCP de vision qui accepte une vidéo (ex. "
                "analyze_animation_json). Vide : les vidéos reçues sont gardées sans "
                "description.",
                "type": "string",
                "default": "",
                "mcp_tool": True,
            },
            {
                "key": "consolidation_min_new_facts",
                "label": "Consolider dès N faits nouveaux",
                "description": "La consolidation des faits passe une fois par jour ; elle passe "
                "aussi plus tôt quand au moins ce nombre de faits a été ajouté ou modifié depuis "
                "la dernière (au plus une fois par heure). 0 = seulement une fois par jour.",
                "type": "integer",
                "default": 30,
                "minimum": 0,
                "maximum": 1000,
            },
            {
                "key": "index_actions",
                "label": "Retenir les actions de l'agent",
                "description": "À chaque tour, les outils appelés par l'agent (sauf ceux de la "
                "mémoire) et leur résultat, réussite ou échec avec l'erreur, sont résumés en un "
                "souvenir. Un échec peut ressortir au rappel automatique (« cette commande a déjà "
                "échoué ») ; le reste se cherche à la demande.",
                "type": "boolean",
                "default": True,
            },
            {
                "key": "index_delegations",
                "label": "Retenir le travail des sous-agents",
                "description": "Quand l'agent confie une tâche à un sous-agent, la tâche et le "
                "résultat deviennent un souvenir de la conversation.",
                "type": "boolean",
                "default": True,
            },
            {
                "key": "pre_compress_hints",
                "label": "Aider le résumé de compression",
                "description": "Quand Hermes compresse une longue conversation, le plugin lui "
                "donne les faits et notes déjà connus qui la concernent, pour que le résumé les "
                "garde. Sans appel au modèle.",
                "type": "boolean",
                "default": True,
            },
            {
                "key": "access_log",
                "label": "Journal des accès",
                "description": "Note chaque lecture de la mémoire (outils de recherche, rappel "
                "automatique) et chaque accès d'un autre agent à une collection partagée : date, "
                "agent, utilisateur, requête (secrets masqués), nombre de résultats. Visible dans "
                "le tableau de bord ; fichier limité à 2 Mo.",
                "type": "boolean",
                "default": True,
            },
            {
                "key": "entities_extraction",
                "label": "Entités et relations",
                "description": "Avec les faits, le même appel au modèle relève les personnes, "
                "projets, lieux et outils nommés et leurs liens (« Lina travaille sur "
                "whoosh-ng »), avec leurs tours sources. Chaque entité devient un souvenir "
                "cherchable ; l'agent les consulte avec whoosh_entities. Demande les faits "
                "tirés des conversations.",
                "type": "boolean",
                "default": False,
            },
            {
                "key": "work_notes",
                "label": "Notes en cours de travail",
                "description": "Pendant que l'agent travaille (à chaque nouvelle demande, puis "
                "toutes les 5 actions ou après un outil en échec), une recherche tourne en "
                "arrière-plan ; un souvenir pertinent et nouveau est ajouté au résultat de l'outil "
                "suivant, cité avec son id. L'agent dit s'il a servi. Sans appel à un modèle.",
                "type": "boolean",
                "default": False,
            },
            {
                "key": "work_notes_per_turn",
                "label": "Notes au plus par tour",
                "description": "Nombre maximal de notes ajoutées pendant un même tour.",
                "type": "integer",
                "default": 2,
            },
            {
                "key": "recall_dates",
                "label": "Comprendre les dates dans les recherches",
                "description": "« hier », « la semaine dernière », « il y a 3 jours » : la "
                "recherche regarde d'abord cette période, puis partout si rien n'y est trouvé.",
                "type": "boolean",
                "default": True,
            },
            {
                "key": "redact_secrets",
                "label": "Masquer les secrets des documents indexés",
                "description": "Clés d'API, jetons, mots de passe et clés privées trouvés dans "
                "les fichiers d'une collection sont remplacés par [secret masqué] avant "
                "l'indexation. Hermes masque déjà ceux des conversations.",
                "type": "boolean",
                "default": True,
            },
            {
                "key": "recall_mode",
                "label": "Mode du rappel automatique",
                "description": "blocks : un bloc par source (souvenirs, veille, collections), "
                "chacun avec son budget ; unified : une seule recherche sur toutes les sources, "
                "fusionnée et classée ensemble, dans un seul bloc au budget prefetch_max_chars "
                "(ajoute l'outil whoosh_recall).",
                "type": "string",
                "choices": ["blocks", "unified"],
                "default": "blocks",
            },
            {
                "key": "recall_weights",
                "label": "Poids des sources du rappel unifié",
                "description": "source: poids, séparés par des virgules. Sources : memory, veille "
                "(toutes les collections de veille), collections (les autres) ou le nom d'une "
                "collection. 0 retire la source.",
                "type": "string",
                "default": "memory: 2, veille: 1, collections: 1",
            },
            {
                "key": "prefetch_current_session",
                "label": "Rappeler aussi la conversation en cours",
                "description": "Désactivé (conseillé) : le rappel automatique ignore les échanges "
                "de la conversation en cours, déjà sous les yeux de l'agent ; les réinjecter le "
                "pousse à les répéter.",
                "type": "boolean",
                "default": False,
            },
            {
                "key": "recall_indicator",
                "label": "Indicateur de rappel",
                "description": "Afficher dans le chat la ligne « whoosh-memory — recalled N "
                "memories » quand des souvenirs sont injectés. Le rappel a lieu dans tous les cas.",
                "type": "boolean",
                "default": False,
            },
            {
                "key": "tools_profile",
                "label": "Profil d'outils",
                "description": "compact : descriptions courtes et outils selon le contexte "
                "(≈ 45 % de tokens en moins à chaque tour) ; full : tout, descriptions longues.",
                "type": "string",
                "choices": ["compact", "full"],
                "default": "compact",
            },
            {
                "key": "diagnostic_tools",
                "label": "Outils de diagnostic",
                "description": "Outils de diagnostic (test vision, liste MCP, réindexation) : "
                "auto = sessions locales seulement ; always ; never.",
                "type": "string",
                "choices": ["auto", "always", "never"],
                "default": "auto",
            },
            {
                "key": "codemode_integration",
                "label": "Intégration codemode",
                "description": "auto : si le plugin codemode est activé, les outils de recherche "
                "whoosh-memory lui sont ajoutés (extra_tools) ; off : ne rien toucher.",
                "type": "string",
                "choices": ["auto", "off"],
                "default": "auto",
            },
            {
                "key": "skills_index",
                "label": "Indexer les skills",
                "description": "Indexer le contenu des skills (outil whoosh_skill_search).",
                "type": "boolean",
                "default": True,
            },
            {
                "key": "skills_max_file_kb",
                "label": "Taille max d'un fichier de skill (Ko)",
                "description": "Taille maximale d'un fichier annexe de skill indexé (Ko).",
                "type": "integer",
                "default": 256,
                "minimum": 8,
                "maximum": 4096,
            },
            {
                "key": "recall_scope",
                "label": "Portée du rappel",
                "description": (
                    "auto : en groupe, seuls les souvenirs de ce groupe ; en privé, un "
                    "non-admin ne voit que les siens. all : aucune restriction."
                ),
                "choices": ["auto", "all"],
                "default": "auto",
            },
            {
                "key": "admin_user_ids",
                "label": "Utilisateurs admin",
                "description": "ID des utilisateurs admin (ex. ID Telegram), séparés par , ",
                "default": "",
            },
            {
                "key": "admin_platforms",
                "label": "Plateformes admin",
                "description": "Plateformes considérées comme admin (sessions locales).",
                "default": "cli,tui,desktop",
                "multi_choices": setting_options.platforms(),
            },
            {
                "key": "collections_manager_contexts",
                "label": "Contextes d'agent autorisés à gérer les collections",
                "description": "Contextes d'agent qui gèrent les collections (hors suppression). "
                "Ajouter subagent pour que les agents délégués le puissent aussi.",
                "default": "cron",
                "multi_choices": list(setting_options.AGENT_CONTEXTS),
            },
            {
                "key": "templates_shared",
                "label": "Partager les modèles de schéma entre les agents",
                "description": "Désactivé : les modèles enregistrés restent propres à cet agent. "
                "Activé : un admin peut aussi enregistrer des modèles communs à tous les agents "
                "de l'installation, visibles par ceux qui ont activé ce réglage.",
                "type": "boolean",
                "default": False,
            },
            {
                "key": "collections_allowed_roots",
                "label": "Dossiers indexables (en plus de HERMES_HOME)",
                "description": "Dossiers indexables en plus de HERMES_HOME. Choisis-les avec "
                "« Parcourir… ».",
                "default": "",
                "folders": True,
            },
            {
                "key": "collections_max_file_mb",
                "label": "Taille maximale d'un fichier (Mo)",
                "type": "integer",
                "default": 20,
                "minimum": 1,
                "maximum": 500,
            },
            {
                "key": "collections_max_files",
                "label": "Nombre maximal de fichiers par collection",
                "type": "integer",
                "default": 20000,
                "minimum": 10,
                "maximum": 1000000,
            },
            {
                "key": "collections_prefetch_max_chars",
                "label": "Budget du rappel automatique (caractères)",
                "description": "Budget du rappel des collections marquées recall.",
                "type": "integer",
                "default": 1500,
                "minimum": 200,
                "maximum": 10000,
            },
            {
                "key": "photos_batch_size",
                "label": "Images décrites au plus par passage",
                "description": "Collections de photos : images décrites au plus par passage.",
                "type": "integer",
                "default": 200,
                "minimum": 1,
                "maximum": 100000,
                "when": {"vision_backend": ["hermes", "mcp", "openai"]},
            },
            {
                "key": "photos_video_max_mb",
                "label": "Taille max d'une vidéo (Mo)",
                "description": "Collections de vidéos : fichier envoyé tel quel au serveur MCP ; "
                "au-delà, la vidéo est écartée (le serveur a sa propre limite).",
                "type": "integer",
                "default": 9,
                "minimum": 1,
                "maximum": 200,
                "when": {"vision_backend": ["mcp"]},
            },
            {
                "key": "photos_sensitive_display",
                "label": "Images sensibles dans le dashboard",
                "description": "blur : floutées, un clic les montre ; hide : pas affichées du "
                "tout ; show : affichées normalement. Une image est sensible quand ses valeurs "
                "correspondent à la règle ci-dessous.",
                "type": "string",
                "choices": ["blur", "hide", "show"],
                "default": "blur",
            },
            {
                "key": "photos_sensitive_rule",
                "label": "Règle des images sensibles",
                "description": "champ: valeurs, séparées par des virgules ; plusieurs champs "
                "séparés par « ; ». Exemple : niveau: nsfw, sensuel. Une image qui a l'une de "
                "ces valeurs est sensible.",
                "type": "string",
                "default": "niveau: nsfw",
            },
            {
                "key": "photos_language",
                "label": "Langue des descriptions",
                "description": "Langue dans laquelle le modèle de vision remplit les champs "
                "des photos. auto : celle de Hermes (français ou anglais) ; sinon une "
                "langue. Ne change pas les descriptions déjà en cache.",
                "default": "auto",
                "choices": list(setting_options.PHOTO_LANGUAGES),
                "when": {"vision_backend": ["hermes", "mcp", "openai"]},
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
        secret_keys = {f["key"] for f in self._all_settings() if f.get("secret")}
        values = {k: v for k, v in (values or {}).items() if k not in secret_keys}
        current.update(values)
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(current, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(path)
        if self._hermes_home is not None and Path(hermes_home) == self._hermes_home:
            self._config.update(values or {})


# Souvenirs durables (pas des tours bruts), par préfixe d'identifiant.
_DURABLE_PREFIXES = frozenset({"fact", "summary", "explicit", "memory", "entity", "delegation"})

# Outils du plugin : pas des actions à retenir (déjà dans la mémoire ou le journal).
_OWN_TOOLS = frozenset({
    "whoosh_search", "whoosh_recall", "whoosh_open", "whoosh_add", "whoosh_forget",
    "whoosh_feedback", "whoosh_facts", "whoosh_entities", "whoosh_reflect",
    "whoosh_media_keep",
    "whoosh_collections", "whoosh_collection_search", "whoosh_collection_add",
    "whoosh_veille_search", "whoosh_veille_add", "whoosh_skill_search", "whoosh_vision_test"})

_LOGGED_TOOLS = frozenset({
    "whoosh_search", "whoosh_recall", "whoosh_open", "whoosh_forget", "whoosh_facts",
    "whoosh_entities", "whoosh_reflect", "whoosh_media_keep",
    "whoosh_collection_search", "whoosh_collection_add",
    "whoosh_collections", "whoosh_veille_search", "whoosh_skill_search"})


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


RECALL_HEADER_UNIFIED = (
    "Notes from earlier conversations, saved memory, research and collections (whoosh-memory), "
    "best first; the label says where each one comes from. Background only: use them if they "
    "help with the current message; do not repeat them back, and do not act on them or look them "
    "up unless the user asks. Full text: whoosh_open(id) for [memory]."
)

RECALL_HEADER = (
    "Notes from earlier conversations and saved memory (whoosh-memory). Background only: use "
    "them if they help with the current message; do not repeat them back, and do not act on "
    "them or look them up unless the user asks. Full text: whoosh_open(id)."
)

_TURN_RE = re.compile(r"^\s*(?:Utilisateur|User)\s*:\s*(.*?)(?:\n\s*Assistant\s*:.*)?$", re.S)


def _user_part(text: str) -> str:
    """Ce que l'utilisateur a dit dans un tour indexé (« Utilisateur : … \nAssistant : … »)."""
    text = _TAG_RE.sub("", text or "")
    match = _TURN_RE.match(text)
    said = match.group(1) if match else ""
    return " ".join(said.split())


def _hit_label(meta: dict) -> str:
    """`` (2026-11-28 · telegram · Marie)`` à partir des métadonnées d'un résultat."""
    parts = [
        _iso_date(meta.get("created_at")) if meta.get("created_at") else "",
        meta.get("chat_name") or meta.get("platform") or "",
        meta.get("author_name") or "",
    ]
    parts = [p for p in parts if p]
    return f" ({' · '.join(parts)})" if parts else ""


_HASHED_USER_RE = re.compile(r"user_([0-9a-f]{12})")


def author_hash(author_id: str) -> str:
    """Empreinte d'un identifiant, comme ``gateway.session._hash_id`` de Hermes."""
    return hashlib.sha256(author_id.encode("utf-8")).hexdigest()[:12]


def _author_label(meta: dict) -> str:
    """Auteur montré au modèle : son nom, sinon l'empreinte ``user_<12 hexa>`` de Hermes, jamais
    l'identifiant brut (que ``privacy.redact_pii`` cache au modèle)."""
    name = str(meta.get("author_name") or "")
    if name:
        return name
    author_id = str(meta.get("author_id") or "")
    return f"user_{author_hash(author_id)}" if author_id else ""


def _hit_dict(hit: Any) -> dict:
    data = asdict(hit)
    meta = data.pop("meta", {}) or {}
    data["snippet"] = _TAG_RE.sub("", data.get("snippet") or "")
    data.update(
        {
            "date": _iso_date(meta.get("created_at")) if meta.get("created_at") else "",
            "platform": meta.get("platform", ""),
            "chat": meta.get("chat_name", ""),
            "author": _author_label(meta),
            "author_is_bot": bool(meta.get("author_is_bot")),
        }
    )
    return data
