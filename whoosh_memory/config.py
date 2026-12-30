"""Configuration loader for the whoosh-memory Hermes plugin.

Reads ``<hermes_home>/whoosh-memory/config.json`` (the flat-JSON file the
Hermes dashboard memory panel edits) and merges it
over the defaults below (spec section 8). 100% local, no network calls, no
secrets stored — this module only loads plain JSON and expands ``~`` in path
listings. A missing or invalid config file never crashes the plugin: it falls
back to ``DEFAULTS``.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Dict, Optional, Union

__all__ = ["DEFAULTS", "hermes_home", "config_path", "load_config"]

#: Default configuration — mirrors spec section 8 ("Configuration exemple").
DEFAULTS: Dict[str, Any] = {
    # --- Indexing sources (P0/P1) ---
    "index_sessions": True,
    "builtin_memory_sync": True,  # relit MEMORY.md / USER.md au démarrage
    "memory_archive": True,  # entrée retirée de MEMORY.md / USER.md : archivée, pas effacée
    "memory_archive_weight": 0.5,  # poids des entrées archivées au rappel automatique
    "index_tool_results": False,
    "index_paths": [],  # aucun dossier personnel par défaut (opt-in)
    "index_skills": True,
    "exclude_patterns": ["*.log", "node_modules", ".git"],
    # --- Chunking ---
    "chunk_size": 1000,
    # --- Prefetch ---
    "prefetch_top_k": 3,
    "prefetch_max_chars": 3000,
    "prefetch_min_coverage": 0.3,  # part de la question présente dans un souvenir injecté
    "prefetch_use_hybrid": True,
    "skills_project_dirs": True,  # skills du dossier de travail (projet approuvé), comme Hermes
    "prefetch_current_session": False,  # ne pas réinjecter la conversation en cours
    "prefetch_bot_turns": False,  # messages d'autres agents (groupes) : pas de rappel automatique
    "recall_indicator": False,  # ligne « 🧠 whoosh-memory — recalled N memories » dans le chat
    "templates_shared": False,
    "photos_sensitive_display": "blur",  # blur | hide | show (dashboard)
    "photos_sensitive_rule": "niveau: nsfw",
    "memory_retention_days": 0,  # 0 : tout garder
    "usage_decay": False,  # oubli par non-usage : poids en baisse puis candidat à l'archivage
    "usage_decay_days": 90,  # jours sans usage avant que le poids baisse
    "usage_archive_days": 180,  # jours sans usage avant d'être candidat à l'archivage
    "usage_archive_mode": "propose",  # propose | auto
    "facts_extraction": False,  # faits extraits en fin de conversation (modèle auxiliaire)
    "facts_min_turns": 2,
    "facts_consolidation": False,
    "entities_extraction": False,
    "access_log": True,
    "media_memory": "off",  # médias reçus : off | auto | tool (whoosh_media_keep)
    "media_video_tool": "",  # outil MCP pour les vidéos et GIF reçus (ex. analyze_animation_json)
    "index_actions": True,  # résumé des outils appelés à chaque tour (échecs rappelés)
    "index_delegations": True,
    "query_rewrite": False,  # question de recherche tirée d'un message long (modèle auxiliaire)
    "query_rewrite_min_chars": 280,
    "user_profile": True,  # profil (faits « user ») en tête du rappel, conversations privées
    "user_profile_max_chars": 500,
    "reflect_tool": False,  # outil whoosh_reflect (un appel au modèle auxiliaire par usage)
    "collection_summaries": False,  # résumé d'une phrase par document (modèle auxiliaire)
    "collection_summaries_per_run": 20,
    "rerank_model": "",  # cross-encoder libembedding-ng (vide : aucun reclassement)
    "rerank_candidates": 20,
    "rerank_in_recall": False,
    "recency_boost": 0.2,  # bonus des souvenirs récents (×1.2 au plus)
    "recency_half_life_days": 30,  # tâche et résultat des sous-agents indexés
    "pre_compress_hints": True,  # faits connus donnés au résumé de compression  # journal des accès à la mémoire (tableau de bord)
    # « quoi à qui » : {agent: ["coll:<nom>", "facts", "entities"]} (onglet Partage & journal)
    "shares": {},
    "consolidation_interval_hours": 24,
    "consolidation_min_new_facts": 30,  # consolidation plus tôt dès N faits nouveaux
    "work_notes": False,  # notes en cours de travail (façon Hindsight Thoughts)
    "work_notes_per_turn": 2,
    "recall_dates": True,
    "redact_secrets": True,
    "recall_mode": "blocks",  # blocks | unified (SPEC v0.17 C)
    "recall_weights": "memory: 2, veille: 1, collections: 1",
    "query_expansion": "synonyms",  # off | synonyms | synonyms+prf (SPEC v0.17 B)  # modèles de schéma communs à tous les profils (sur option)
    # --- Hybrid search (Phase 2; BM25-only is the MVP fallback) ---
    "hybrid_enabled": "auto",
    "hybrid_method": "rrf",
    "hybrid_weight_bm25": 0.65,
    "hybrid_weight_vector": 0.35,
    # --- Embeddings (local, optional) ---
    "embedding_provider": "none",  # opt-in : libembedding | fastembed | sentence-transformers | ollama
    "embedding_model": "multilingual-e5-small",  # multilingue, 384 dimensions
    "query_variations": "auto",  # formes anglaises des mots : auto (Hermes en anglais) | on | off
    "prefetch_min_similarity": 0,  # 0 : seuil conseillé pour le modèle (vectors.py)
    "embedding_dim": 384,
    "embedding_cache": True,
    # --- File indexing limits / lifecycle ---
    "max_file_mb": 8,
    "background_refresh": True,
    # --- Images (spec images v0.2) ---
    "index_images": False,  # opt-in
    "index_image_paths": [],
    "image_ocr": False,
    "image_embedding": False,
    "image_embedding_provider": "libembedding-ng",
    "image_max_mb": 20,
    "image_max_dimension": 1024,
    "image_base64_max_mb": 10,
}


def hermes_home() -> Path:
    """Resolve ``$HERMES_HOME``.

    Raises:
        RuntimeError: if ``$HERMES_HOME`` is not set. Paths must always derive
            from the ``hermes_home`` received in ``initialize()``; we never
            guess ``~/.hermes`` or any other hardcoded location (spec R6).
    """
    env = os.environ.get("HERMES_HOME")
    if env:
        return Path(env).expanduser()
    raise RuntimeError(
        "whoosh-memory: $HERMES_HOME n'est pas défini. "
        "Lancez le plugin via Hermes, ou définissez HERMES_HOME pour l'usage CLI."
    )


#: Absolute path to the plugin's config file under HERMES_HOME (lazy).
def config_path() -> Path:
    return hermes_home() / "whoosh-memory" / "config.json"


def _expand_paths(value: Any) -> Any:
    """Expand ``~`` in a string or in every entry of a list of strings."""
    if isinstance(value, str):
        return os.path.expanduser(value)
    if isinstance(value, list):
        return [os.path.expanduser(v) if isinstance(v, str) else v for v in value]
    return value


def load_config(path: Optional[Union[str, Path]] = None) -> Dict[str, Any]:
    """Load config, merging the user file over ``DEFAULTS``.

    Args:
        path: Optional override for the config file location. Defaults to
            ``$HERMES_HOME/plugin-data/whoosh-memory/config.json``.

    Returns:
        A merged configuration dict. ``~`` is expanded in ``index_paths``.
        Never raises on a missing or malformed file — the defaults win.
    """
    cfg: Dict[str, Any] = dict(DEFAULTS)
    p = Path(path) if path is not None else config_path()
    try:
        with open(p, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except FileNotFoundError:
        return cfg
    except (json.JSONDecodeError, OSError, ValueError):
        # Invalid config must never break the plugin; fall back to defaults.
        return cfg

    if isinstance(data, dict):
        # Keep unknown keys for forward compatibility; drop explicit nulls.
        cfg.update({k: v for k, v in data.items() if v is not None})

    if isinstance(cfg.get("index_paths"), list):
        cfg["index_paths"] = _expand_paths(cfg["index_paths"])
    return cfg