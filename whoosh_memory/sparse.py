"""Troisième liste de la recherche hybride : vecteurs creux appris (SPLADE, OpenSearch sparse).

Un modèle creux note chaque document par des termes pondérés, y compris des termes que le texte
ne contient pas (« voiture » pour « auto »). La liste creuse s'ajoute à la fusion RRF des mots
et du sens : aucun modèle ne tourne à la question (le modèle OpenSearch pèse la question par
l'IDF de ses jetons), seul le document passe dans le modèle, en arrière-plan, comme les
vecteurs denses (réglage ``sparse_model``, vide par défaut).

Un modèle chargé par processus et par nom (agent principal et sous-agents le partagent).
Toute erreur (paquet ou modèle absent, téléchargement impossible) laisse la recherche à deux
listes.
"""

from __future__ import annotations

import logging
import threading
from typing import Any, Optional, Sequence

logger = logging.getLogger(__name__)

#: Texte lu par le modèle pour un document, comme pour les vecteurs denses.
MAX_CHARS = 2000
#: Termes de la question gardés (borne le coût d'une recherche).
QUERY_TOP_TERMS = 64

_MODELS: dict[str, Any] = {}
_LOCK = threading.Lock()


def available() -> bool:
    """whoosh-ng ≥ 8.2 (``encode_query``) et le champ ``SPARSE`` sont importables."""
    try:
        from whoosh_modern.sparse import LibEmbeddingSparseEncoder, SparseQuery  # noqa: F401

        return hasattr(LibEmbeddingSparseEncoder, "encode_query")
    except Exception:
        return False


class SparseModel:
    """Encodeur creux partagé : ``key`` identifie le modèle dans l'index (``sparse_model``)."""

    def __init__(self, name: str, encoder: Any) -> None:
        self.name = name
        self.key = f"sparse:{name}"
        self._encoder = encoder

    @property
    def available(self) -> bool:
        return self._encoder is not None

    def encode_passages(self, texts: Sequence[str]) -> list[Optional[dict[str, float]]]:
        """Un vecteur creux par texte (``None`` si le modèle n'a rien rendu)."""
        if self._encoder is None or not texts:
            return [None] * len(texts)
        vectors = self._encoder.encode([t[:MAX_CHARS] for t in texts])
        return [dict(v) if v else None for v in vectors]

    def encode_query(self, text: str) -> Optional[dict[str, float]]:
        """Vecteur creux d'une question (``None`` si indisponible)."""
        if self._encoder is None or not text.strip():
            return None
        try:
            vectors = self._encoder.encode_query([text])
        except Exception as exc:
            logger.debug("whoosh-memory: question non encodée (creux) : %s", exc)
            return None
        return dict(vectors[0]) if vectors and vectors[0] else None


def get(name: str, *, build: bool = True) -> Optional[SparseModel]:
    """Modèle creux partagé pour ``name`` (``None`` : désactivé ou indisponible)."""
    name = (name or "").strip()
    if not name or not available():
        return None
    with _LOCK:
        if name in _MODELS or not build:
            return _MODELS.get(name)
    try:
        from whoosh_modern.sparse import LibEmbeddingSparseEncoder

        # ``threads=0`` : cœurs physiques ; le modèle ne se charge qu'au premier encodage.
        model = SparseModel(name, LibEmbeddingSparseEncoder(name, threads=0))
    except Exception as exc:
        logger.warning("whoosh-memory: modèle creux indisponible : %s", exc)
        return None
    with _LOCK:
        return _MODELS.setdefault(name, model)


__all__ = ["SparseModel", "available", "get", "MAX_CHARS", "QUERY_TOP_TERMS"]
