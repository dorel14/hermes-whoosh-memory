"""Reclassement par cross-encoder (``whoosh_modern.reranking.LibEmbeddingReranker``).

Optionnel (``rerank_model``) : les premiers candidats d'une recherche (BM25 ou hybride) sont
relus avec la question par un petit modèle local (libembedding-ng, CPU, sans PyTorch), qui note
chaque paire question/passage ; l'ordre suit cette note. Un seul modèle chargé par processus et
par nom de modèle. Toute erreur (modèle absent, téléchargement impossible) laisse l'ordre
d'origine.
"""

from __future__ import annotations

import logging
import threading
from typing import Any, Callable, Optional, Sequence

logger = logging.getLogger(__name__)

_MODELS: dict[str, Any] = {}
_LOCK = threading.Lock()
MAX_CHARS = 1200


def get(model: str) -> Optional[Any]:
    """Reranker partagé pour ``model`` (``None`` si whoosh-ng ou libembedding-ng manque)."""
    if not model:
        return None
    with _LOCK:
        if model in _MODELS:
            return _MODELS[model]
        try:
            from whoosh_modern.reranking.libembedding_reranker import LibEmbeddingReranker
        except Exception as exc:
            logger.warning("whoosh-memory: reclassement indisponible : %s", exc)
            _MODELS[model] = None
            return None
        _MODELS[model] = LibEmbeddingReranker(model)
        return _MODELS[model]


def rerank(query: str, hits: Sequence[Any], text_of: Callable[[Any], str], *,
           model: str, candidates: int = 20) -> tuple[list[Any], dict[str, float]]:
    """``(hits reclassés, {doc_id: note})`` ; les candidats au-delà de ``candidates`` gardent
    leur rang après les autres."""
    reranker = get(model)
    head, tail = list(hits[:candidates]), list(hits[candidates:])
    if reranker is None or len(head) < 2:
        return list(hits), {}
    try:
        texts = [" ".join(str(text_of(h) or "").split())[:MAX_CHARS] for h in head]
        scores = reranker.score(query, texts)
    except Exception as exc:  # modèle introuvable, téléchargement bloqué…
        logger.warning("whoosh-memory: reclassement ignoré : %s", exc)
        return list(hits), {}
    order = sorted(range(len(head)), key=lambda i: -float(scores[i]))
    notes = {str(getattr(head[i], "doc_id", "")): round(float(scores[i]), 4) for i in order}
    return [head[i] for i in order] + tail, notes


__all__ = ["get", "rerank"]
