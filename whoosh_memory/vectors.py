"""Vecteurs de l'index mémoire (SPEC v0.17, phase D) : calcul en arrière-plan et état.

Chaque document de l'index ``memory`` reçoit un vecteur calculé par le modèle d'embeddings
réglé, dans le thread d'écriture du plugin, jamais pendant un tour. Le champ ``emb_model`` de
chaque document garde l'identité du modèle (``provider:modèle:dimension``).

La recherche hybride n'est utilisée que quand tous les documents ont un vecteur du modèle
courant (état ``ready``). Un changement de modèle remet l'état à « en cours » et tout est
revectorisé : jamais de mélange de vecteurs incompatibles. Pendant ce temps, la recherche reste
en BM25.

L'état est enregistré dans ``<hermes_home>/whoosh-memory/vectors.json`` ; le tableau de bord
l'affiche.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger(__name__)

#: Texte vectorisé par document : les petits modèles lisent environ 512 jetons.
MAX_CHARS = 2000
BATCH = 32

#: Seuil de similarité par défaut du rappel automatique, par famille de modèle. Les modèles
#: n'étalent pas leurs similarités pareil (E5 : tout au-dessus de 0,7). À calibrer avec
#: ``scripts/bench.py --embedding-provider …`` ; ``prefetch_min_similarity`` le remplace.
_SIMILARITY_FLOOR = (("e5", 0.84), ("bge", 0.62), ("minilm", 0.5), ("nomic", 0.55))
_DEFAULT_FLOOR = 0.6


def whoosh_ng_supports_hybrid() -> bool:
    """whoosh-ng ≥ 8 : version avec laquelle la recherche par le sens est testée (colonnes
    ``VECTOR``, ``VectorSearcher``)."""
    try:
        import whoosh

        return int(str(whoosh.versionstring()).split(".")[0]) >= 8
    except Exception:
        return False


def default_similarity(model: str) -> float:
    name = (model or "").lower()
    for marker, floor in _SIMILARITY_FLOOR:
        if marker in name:
            return floor
    return _DEFAULT_FLOOR


class VectorState:
    """État du calcul des vecteurs, partagé entre le thread d'écriture et les lectures."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self._lock = threading.Lock()
        self.data: dict[str, Any] = {"key": "", "ready": False, "done": 0, "total": 0,
                                     "error": "", "updated": 0}
        try:
            loaded = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                self.data.update(loaded)
        except (OSError, ValueError):
            pass

    def ready_for(self, key: str) -> bool:
        with self._lock:
            return bool(key) and self.data.get("key") == key and bool(self.data.get("ready"))

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return dict(self.data)

    def update(self, **values: Any) -> None:
        with self._lock:
            if values.get("key") is not None and values["key"] != self.data.get("key"):
                self.data["ready"] = False  # nouveau modèle : rien n'est prêt
            self.data.update(values, updated=int(time.time()))
            data = dict(self.data)
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            tmp.replace(self.path)
        except OSError as exc:
            logger.debug("whoosh-memory: état des vecteurs non enregistré : %s", exc)


def vectorize_batch(index: Any, embeddings: Any, state: VectorState) -> bool:
    """Calcule un lot de vecteurs manquants. ``True`` s'il en reste à calculer.

    ``index`` : ``search._Index`` ouvert ; ``embeddings`` : ``embeddings.Embeddings`` disponible.
    """
    key = embeddings.key
    if not whoosh_ng_supports_hybrid():
        state.update(key=key, ready=False, error="whoosh-ng 8 ou plus est requis pour les vecteurs")
        return False
    dim = index.vector_dimension()
    if dim is None:
        state.update(key=key, error="index sans champ vectoriel (whoosh_modern absent)")
        return False
    native = embeddings.native_dim
    if embeddings.dim != dim or (native and native != dim):
        state.update(key=key, ready=False, error=(
            f"dimension : le modèle produit {native or embeddings.dim} valeurs, l'index en "
            f"attend {dim}. Régler embedding_dim ou choisir un modèle de {dim} dimensions."))
        return False
    if not index.vectors_enabled():
        index.enable_vectors()  # une fois : vecteur nul pour chaque document existant
    docs = index.missing_vectors(key, BATCH)
    if docs:
        vectors = embeddings.embed_passages([d["text"][:MAX_CHARS] for d in docs])
        got = {d["doc_id"]: v for d, v in zip(docs, vectors) if v is not None and d["doc_id"]}
        if not got:
            state.update(key=key, error="le modèle n'a renvoyé aucun vecteur")
            return False
        index.set_vectors(got, key)
    done, total = index.vector_progress(key)
    remaining = total - done
    # Une fois prêt pour ce modèle, le reste : un nouveau souvenir sans vecteur est encore
    # trouvé par les mots, et le lot suivant le rattrape.
    state.update(key=key, done=done, total=total,
                 ready=remaining <= 0 or state.ready_for(key), error="")
    return remaining > 0


def embed_for_write(embeddings: Optional[Any], text: str) -> tuple[Optional[list[float]], str]:
    """Vecteur d'un document au moment de l'écrire (``(None, "")`` si indisponible)."""
    if embeddings is None or not getattr(embeddings, "available", False):
        return None, ""
    try:
        vector = embeddings.embed_passages([text[:MAX_CHARS]])[0]
    except Exception as exc:  # le document reste indexé en BM25 ; rattrapé plus tard
        logger.debug("whoosh-memory: vecteur non calculé : %s", exc)
        return None, ""
    return (vector, embeddings.key) if vector is not None else (None, "")


__all__ = ["VectorState", "default_similarity", "whoosh_ng_supports_hybrid", "embed_for_write",
           "vectorize_batch", "MAX_CHARS", "BATCH"]
