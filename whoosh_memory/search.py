"""Outil whoosh_search (Section 5) — plugin whoosh-memory.

Recherche sur l'index whoosh-ng avec trois modes :

- ``bm25``    : BM25F classique via ``QueryParser`` sur le champ ``content``.
- ``vector``  : recherche vectorielle pure via ``VectorSearcher`` (similarité
  cosinus sur la colonne native ``embedding``).
- ``hybrid``  : fusion BM25 + vecteur (colonne native ``embedding``), RRF ou pondérée
  (``alpha``), faite par le plugin (``_fuse``), filtres de visibilité compris.

Quand whoosh-ng n'est pas importable (ou ``numpy`` absent), le plugin se
DÉgrade en BM25 pur Python (``_PyBM25Index``), sans erreur ni appel réseau.

Le mode ``auto`` choisit hybride si un provider d'embeddings est disponible et
que la colonne vectorielle existe, sinon BM25 seul.
"""

from __future__ import annotations

import logging
import math
import threading
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Optional, Sequence

logger = logging.getLogger(__name__)

_QMARK_RE = re.compile(r"[?¿]")


def natural_query(text: str) -> str:
    """Requête en langage naturel pour le ``QueryParser`` : sans ``?``, que whoosh lit comme un
    joker d'un caractère. « c'est quoi proxmox? » devenait ``Wildcard('proxmox?')``, qui exige
    un caractère de plus : aucun résultat. ``*`` est gardé (joker voulu : ``proxm*``)."""
    return _QMARK_RE.sub(" ", text or "")


#: Mots-outils et mots interrogatifs : ils ne portent pas le sens d'une question. Ils ne comptent
#: pas dans la part de la question couverte par un souvenir (seuil du rappel automatique).
_QUESTION_WORDS = frozenset({
    "quel", "quelle", "quels", "quelles", "comment", "quand", "combien", "pourquoi", "où",
    "quoi", "est-ce", "what", "when", "how", "why", "where", "which", "who", "whom", "does",
    "did", "many", "much",
})
_STOPWORDS: Optional[frozenset] = None


def stopwords() -> frozenset:
    """Mots-outils français et anglais (listes de whoosh) et mots interrogatifs."""
    global _STOPWORDS
    if _STOPWORDS is None:
        words = set(_QUESTION_WORDS)
        try:
            from whoosh.lang import stopwords_for_language

            for lang in ("fr", "en"):
                words.update(stopwords_for_language(lang) or ())
        except Exception:
            pass
        _STOPWORDS = frozenset(words)
    return _STOPWORDS


def _term_text(text: Any) -> str:
    return text.decode("utf-8", "replace") if isinstance(text, bytes) else str(text)


def informative_terms(query: Any, fieldname: str = "content") -> list[str]:
    """Termes de la requête qui portent le sens : sans mots-outils ni lettres seules."""
    stops = stopwords()
    out: list[str] = []
    for fname, text in query.iter_all_terms():
        word = _term_text(text)
        if fname == fieldname and len(word) > 1 and word not in stops and word not in out:
            out.append(word)
    return out


def _coverage(hit: Any, informative: list[str], idf: dict[str, float],
              synonyms: dict[str, str], fieldname: str = "content") -> float:
    """Part (0 à 1) du poids des termes de la requête présente dans le document, chaque terme
    pondéré par sa rareté ; un synonyme trouvé compte pour son mot d'origine."""
    total = sum(idf[t] for t in informative)
    if total <= 0:
        return 0.0
    covered: set[str] = set()
    for fname, text in hit.matched_terms() or ():
        if fname == fieldname:
            word = _term_text(text)
            covered.add(synonyms.get(word, word))
    return sum(idf[t] for t in informative if t in covered) / total


def _tokenize(text: str) -> list[str]:
    """Tokenise un texte en minuscules (alphanumérique uniquement)."""
    return re.findall(r"[a-zA-Z0-9\u00c0-\u024f]+", text.lower())


from .extractors import (
    DEFAULT_CHUNK_OVERLAP,
    DEFAULT_CHUNK_SIZE,
    ExtractedDocument,
    chunk_text,
)
from .embeddings import l2_normalize
from .schema import DEFAULT_EMBEDDING_DIM
from .skills_parser import ParsedSkill

_WORD_RE = re.compile(r"\w+", re.UNICODE)

# whoosh + whoosh_modern sont optionnels (degradation BM25 pur sinon).
try:
    from whoosh.fields import ID, NUMERIC, STORED, Schema, TEXT  # noqa: F401
    from whoosh.index import create_in, exists_in, open_dir
    from whoosh.qparser import OrGroup, QueryParser
    from whoosh.scoring import BM25F

    _WHOOSH_AVAILABLE = True
except Exception:  # ImportError / ModuleNotFoundError
    _WHOOSH_AVAILABLE = False

# Composants vectoriels modernes (natif whoosh-ng). Disponibles seulement si
# whoosh_modern + numpy sont importables.
try:
    from whoosh_modern.fields import VECTOR
    from whoosh_modern.searching import VectorSearcher

    _VECTOR_AVAILABLE = True
except Exception:  # ImportError / ModuleNotFoundError / numpy absent
    VECTOR = None
    VectorSearcher = None
    _VECTOR_AVAILABLE = False

# Champ de vecteurs creux (whoosh-ng ≥ 8.1) : troisième liste de la recherche hybride.
try:
    from whoosh_modern.sparse import SPARSE, SparseQuery

    _SPARSE_AVAILABLE = True
except Exception:  # ImportError / numpy absent
    SPARSE = None
    SparseQuery = None
    _SPARSE_AVAILABLE = False


#: Métadonnées d'un souvenir (v0.9) : d'où il vient et qui l'a écrit.
#: ``scope`` identifie la conversation (clé de session du gateway, sinon plateforme + chat).
META_ID_FIELDS = (
    "platform", "session_id", "chat_id", "chat_type", "thread_id", "scope",
    "author_id", "author_key", "user_id",
)
META_STORED_FIELDS = ("author_name", "chat_name", "author_is_bot")  # author_is_bot : "1"
META_FIELDS = (*META_ID_FIELDS, *META_STORED_FIELDS, "created_at")


def _meta_field_types() -> dict:
    types = {name: ID(stored=True) for name in META_ID_FIELDS}
    types.update({name: STORED() for name in META_STORED_FIELDS})
    types["created_at"] = NUMERIC(int, bits=64, stored=True, sortable=True)
    return types


def _extra_field_types() -> dict:
    """Champs techniques : ``emb_model`` / ``sparse_model`` = modèles qui ont calculé le vecteur
    dense et le vecteur creux du document ; ``sparse`` = les termes pondérés (non stockés)."""
    types = {"emb_model": ID(stored=True), "sparse_model": ID(stored=True)}
    if _SPARSE_AVAILABLE:
        types["sparse"] = SPARSE(stored=False)
    return types


def _make_schema(dimension: int) -> Schema:
    """Schéma de l'index de recherche (doc_id/path/title/content + métadonnées + embedding)."""
    fields = {
        "doc_id": ID(stored=True, unique=True),
        "path": ID(stored=True),
        "title": TEXT(stored=True),
        "content": TEXT(stored=True),
        "type": ID(stored=True),
        **_meta_field_types(),
        **_extra_field_types(),
    }
    if _VECTOR_AVAILABLE:
        # whoosh-ng 7 : VectorSearcher calcule un produit scalaire et suppose des vecteurs
        # normalisés (``normalized=True``) ; le plugin normalise toujours avant d'écrire et de
        # chercher (``l2_normalize``). Un index créé en 5.4 (sans ce drapeau) s'ouvre tel quel :
        # ses vecteurs étaient déjà normalisés par défaut.
        # Colonne seulement : la recherche lit la colonne, une copie dans les champs stockés
        # doublerait la taille de l'index (environ 3,4 Ko par document en 384 dimensions).
        fields["embedding"] = VECTOR(stored=False, dimension=dimension, normalized=True)
    return Schema(**fields)


@dataclass
class SearchHit:
    doc_id: str
    path: str
    title: str
    score: float
    snippet: str
    source: str = "bm25"  # "bm25" | "vector" | "hybrid"
    coverage: Optional[float] = None  # part de la requête couverte (BM25, sur demande)
    vector_score: Optional[float] = None
    bm25_score: Optional[float] = None
    meta: dict = field(default_factory=dict)


class _PyBM25Index:
    """Index BM25 pur en Python (fallback quand whoosh est absent)."""

    k1 = 1.5
    b = 0.75

    def __init__(self) -> None:
        self.docs: list[dict] = []
        self.df: dict[str, int] = {}
        self.idf: dict[str, float] = {}
        self.avgdl = 0.0

    def add(
        self, doc_id: str, path: str, title: str, text: str, doc_type: str = "",
        meta: Optional[dict] = None,
    ) -> None:
        """Ajoute ou remplace (upsert sur ``doc_id``) un document."""
        self.docs = [d for d in self.docs if d.get("id") != doc_id]
        self.docs.append(
            {
                "id": doc_id,
                "path": path,
                "title": title,
                "text": text,
                "type": doc_type,
                "meta": dict(meta or {}),
                "tokens": _tokenize(text),
            }
        )

    def finish(self) -> None:
        self.df = {}
        for doc in self.docs:
            for token in set(doc.get("tokens") or _tokenize(doc.get("text", ""))):
                self.df[token] = self.df.get(token, 0) + 1
        self.idf = {}
        n = len(self.docs)
        total = sum(len(d["tokens"]) for d in self.docs)
        self.avgdl = total / n if n else 0.0
        for token, df in self.df.items():
            self.idf[token] = math.log((n - df + 0.5) / (df + 0.5) + 1.0)

    def _score(self, tokens: list[str], freqs: dict[str, int], dl: int) -> float:
        if self.avgdl <= 0:
            return 0.0
        score = 0.0
        for token in tokens:
            f = freqs.get(token, 0)
            if f == 0 or token not in self.idf:
                continue
            idf = self.idf[token]
            denom = f + self.k1 * (1 - self.b + self.b * dl / self.avgdl)
            score += idf * (f * (self.k1 + 1) / denom)
        return score

    def search(self, query: str, top_k: int = 10) -> list[tuple[str, float]]:
        if not self.docs or top_k <= 0:
            return []
        qtokens = _tokenize(query)
        if not qtokens:
            return []
        scored: list[tuple[str, float]] = []
        for doc in self.docs:
            freqs: dict[str, int] = {}
            for token in doc["tokens"]:
                freqs[token] = freqs.get(token, 0) + 1
            score = self._score(qtokens, freqs, len(doc["tokens"]) or 1)
            if score > 0:
                scored.append((doc["id"], score))
        scored.sort(key=lambda item: item[1], reverse=True)
        return scored[:top_k]

    def _clean(self, word: str) -> str:
        return re.sub(r"\W+", "", word.lower())

    def snippet(self, doc_id: str, query: str, width: int = 220) -> str:
        text = ""
        for doc in self.docs:
            if doc["id"] == doc_id:
                text = doc["text"]
                break
        if not text:
            return ""
        words = text.split()
        if not words:
            return ""
        qtokens = set(_tokenize(query))
        window = max(6, width // 8)
        best_pos, best_count = 0, -1
        for i, word in enumerate(words):
            if self._clean(word) in qtokens:
                lo = max(0, i - window)
                hi = min(len(words), i + window)
                count = sum(1 for w in words[lo:hi] if self._clean(w) in qtokens)
                if count > best_count:
                    best_count, best_pos = count, lo
        take = max(8, width // 8)
        return " ".join(words[best_pos : best_pos + take]).strip()


class _Index:
    """Wrapper : whoosh (+ vectoriel natif) quand disponible, BM25 pur sinon."""

    def __init__(self, index_dir: Path, dimension: int = DEFAULT_EMBEDDING_DIM) -> None:
        self.index_dir = Path(index_dir)
        self.dimension = dimension
        self._whoosh = None
        self._py: Optional[_PyBM25Index] = None
        self._json_path = self.index_dir / "index_bm25.json"
        if _WHOOSH_AVAILABLE:
            try:
                self.index_dir.mkdir(parents=True, exist_ok=True)
                if exists_in(str(self.index_dir)):
                    self._whoosh = open_dir(str(self.index_dir))
                    self._migrate_schema()
                else:
                    self._whoosh = create_in(str(self.index_dir), _make_schema(dimension))
            except Exception:  # index corrompu / verrou : bascule BM25 pur
                self._whoosh = None
                self._py = _PyBM25Index()
                self._load_json()
        else:
            self._py = _PyBM25Index()
            self._load_json()

    def _migrate_schema(self) -> None:
        """Index créé avant la v0.9 : ajoute les champs de métadonnées manquants."""
        assert self._whoosh is not None
        names = set(self._whoosh.schema.names())
        wanted = {**_meta_field_types(), **_extra_field_types()}
        missing = {k: v for k, v in wanted.items() if k not in names}
        if not missing:
            return
        writer = self._whoosh.writer(timeout=10.0, delay=0.1)
        for name, field_type in missing.items():
            writer.add_field(name, field_type)
        writer.commit()
        self._whoosh = open_dir(str(self.index_dir))

    def _load_json(self) -> None:
        if not self._json_path.exists():
            return
        try:
            import json

            data = json.loads(self._json_path.read_text(encoding="utf-8"))
        except Exception:
            return
        assert self._py is not None
        self._py.docs = data.get("docs", [])
        self._py.df = data.get("df", {})
        self._py.avgdl = data.get("avgdl", 0.0)

    def _save_json(self) -> None:
        import json

        assert self._py is not None
        self._json_path.parent.mkdir(parents=True, exist_ok=True)
        self._json_path.write_text(
            json.dumps(
                {
                    "docs": self._py.docs,
                    "df": self._py.df,
                    "avgdl": self._py.avgdl,
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

    def add(
        self,
        doc_id: str,
        path: str,
        title: str,
        text: str,
        embedding: Optional[Sequence[float]] = None,
        doc_type: str = "",
        meta: Optional[dict] = None,
        emb_model: str = "",
    ) -> None:
        """Ajoute ou remplace (upsert sur ``doc_id``) un document ; ``emb_model`` : modèle
        qui a calculé ``embedding``."""
        if not text:
            return
        meta = {k: v for k, v in (meta or {}).items() if k in META_FIELDS and v not in (None, "")}
        if self._whoosh is not None:
            fields = {"doc_id": doc_id, "path": path, "title": title, "content": text}
            names = self._whoosh.schema.names()
            if "type" in names:
                fields["type"] = doc_type
            for key, value in meta.items():
                if key in names:
                    fields[key] = int(value) if key == "created_at" else str(value)
            if embedding is not None and _VECTOR_AVAILABLE and "embedding" in names:
                fields["embedding"] = l2_normalize(embedding)
                if emb_model and "emb_model" in names:
                    fields["emb_model"] = emb_model
            writer = self._whoosh.writer(timeout=10.0, delay=0.1)
            writer.update_document(**fields)
            writer.commit()
        else:
            self._py.add(doc_id, path, title, text, doc_type, meta)

    # -- Vecteurs (phase D) : calculés à part, document par document ----------
    #
    # Un document peut rester sans vecteur (pas encore calculé, embeddings désactivés) : depuis
    # whoosh-ng 8.0.1 (#657), la fusion de segments mêlant les deux sortes de documents lui
    # donne un vecteur nul. L'ancien contournement (vecteur nul écrit par le plugin, repère
    # ``VECTORS_ON``) n'est plus nécessaire ; les index qui l'ont gardent leurs vecteurs nuls.

    def vector_dimension(self) -> Optional[int]:
        """Dimension du champ ``embedding`` de l'index, ``None`` s'il n'y en a pas."""
        if self._whoosh is None or "embedding" not in self._whoosh.schema.names():
            return None
        return int(getattr(self._whoosh.schema["embedding"], "dimension", 0) or 0) or None

    def _has_sparse_field(self) -> bool:
        return bool(self._whoosh is not None and _SPARSE_AVAILABLE
                    and "sparse" in self._whoosh.schema.names())

    def _done_query(self, key: str, sparse_key: str = "") -> Any:
        """Documents qui ont le vecteur dense ``key`` (et le vecteur creux ``sparse_key``)."""
        from whoosh.query import And, Term

        terms = [Term("emb_model", key)]
        if sparse_key:
            terms.append(Term("sparse_model", sparse_key))
        return And(terms) if len(terms) > 1 else terms[0]

    def vector_progress(self, key: str, sparse_key: str = "") -> tuple[int, int]:
        """``(documents vectorisés par le modèle key, documents)`` ; avec ``sparse_key``, seuls
        comptent ceux qui ont aussi le vecteur creux."""
        if self._whoosh is None:
            return 0, 0
        with self._whoosh.searcher() as searcher:
            total = searcher.doc_count()
            if not key:
                done = 0
            elif sparse_key and self._has_sparse_field():
                done = len(searcher.search(self._done_query(key, sparse_key), limit=None,
                                           scored=False))
            else:
                done = searcher.doc_frequency("emb_model", key)
        return min(done, total), total

    def missing_vectors(self, key: str, limit: int, sparse_key: str = "") -> list[dict]:
        """Jusqu'à ``limit`` documents sans vecteur du modèle ``key`` (ou sans vecteur creux
        ``sparse_key``) : ``{doc_id, text}``."""
        if self._whoosh is None:
            return []
        from whoosh.query import Every

        mask = self._done_query(key, sparse_key if self._has_sparse_field() else "")
        with self._whoosh.searcher() as searcher:
            results = searcher.search(Every(), mask=mask, limit=limit, scored=False)
            return [{"doc_id": h.get("doc_id", ""),
                     "text": f"{h.get('title', '')}\n{h.get('content', '')}".strip()}
                    for h in results]

    def set_vectors(self, vectors: dict[str, Sequence[float]], key: str,
                    sparse: Optional[dict[str, dict[str, float]]] = None,
                    sparse_key: str = "") -> int:
        """Range les vecteurs (``doc_id`` → vecteur) sans toucher au reste du document.

        ``sparse`` (``doc_id`` → termes pondérés) et ``sparse_key`` : vecteurs creux, écrits dans
        la même mise à jour. Les termes creux ne sont pas stockés : réécrire un document sans
        eux les perd, donc le repère ``sparse_model`` est alors retiré et le document revient
        dans les manquants."""
        if self._whoosh is None or not vectors or "embedding" not in self._whoosh.schema.names():
            return 0
        names = set(self._whoosh.schema.names())
        written = 0
        writer = self._whoosh.writer(timeout=10.0, delay=0.1)
        try:
            with self._whoosh.searcher() as searcher:
                for doc_id, vector in vectors.items():
                    stored = searcher.document(doc_id=doc_id)
                    if not stored:  # oublié entre-temps
                        continue
                    fields = {k: v for k, v in stored.items() if k in names}
                    fields["embedding"] = l2_normalize(vector)
                    fields["emb_model"] = key
                    fields.pop("sparse_model", None)
                    if sparse_key and "sparse" in names:
                        # Un texte sans terme creux est marqué quand même : sans cela il
                        # reviendrait dans les manquants à chaque lot.
                        fields["sparse_model"] = sparse_key
                        if sparse and doc_id in sparse:
                            fields["sparse"] = sparse[doc_id]
                    writer.update_document(**fields)
                    written += 1
        except Exception:
            writer.cancel()
            raise
        writer.commit()
        return written

    # -- Accès direct (open / forget / stats), pour les deux moteurs ---------

    def get(self, doc_id: Optional[str] = None, path: Optional[str] = None) -> Optional[dict]:
        """Renvoie ``{id, path, title, type, text}`` du premier document trouvé."""
        if not doc_id and not path:
            return None
        if self._whoosh is not None:
            with self._whoosh.searcher() as searcher:
                stored = (
                    searcher.document(doc_id=doc_id) if doc_id else searcher.document(path=path)
                )
            if not stored:
                return None
            return {
                "id": stored.get("doc_id"),
                "path": stored.get("path"),
                "title": stored.get("title"),
                "type": stored.get("type", ""),
                "text": stored.get("content", ""),
                "meta": {k: stored[k] for k in META_FIELDS if stored.get(k) not in (None, "")},
            }
        assert self._py is not None
        for doc in self._py.docs:
            if (doc_id and doc.get("id") == doc_id) or (path and doc.get("path") == path):
                return {
                    "id": doc.get("id"),
                    "path": doc.get("path"),
                    "title": doc.get("title"),
                    "type": doc.get("type", ""),
                    "text": doc.get("text", ""),
                    "meta": dict(doc.get("meta") or {}),
                }
        return None

    def session_ids(self) -> dict[str, int]:
        """Conversations indexées : ``session_id`` → date du dernier tour."""
        out: dict[str, int] = {}
        if self._whoosh is None:
            for doc in (self._py.docs if self._py is not None else []):
                meta = doc.get("meta") or {}
                if doc.get("type") == "session_turn" and meta.get("session_id"):
                    sid = str(meta["session_id"])
                    out[sid] = max(out.get(sid, 0), int(meta.get("created_at") or 0))
            return out
        from whoosh.query import Term

        with self._whoosh.searcher() as searcher:
            for hit in searcher.search(Term("type", "session_turn"), limit=None, scored=False):
                sid = str(hit.get("session_id") or "")
                if sid:
                    out[sid] = max(out.get(sid, 0), int(hit.get("created_at") or 0))
        return out

    def list_docs(self, paths: Iterable[str]) -> list[dict]:
        """Documents dont le ``path`` est l'un de ``paths`` : ``{id, path, type, text, meta}``."""
        wanted = set(paths)
        out: list[dict] = []
        if not wanted:
            return out
        if self._whoosh is not None:
            from whoosh.query import Or, Term

            with self._whoosh.searcher() as searcher:
                query = Or([Term("path", p) for p in sorted(wanted)])
                for hit in searcher.search(query, limit=None):
                    stored = hit.fields()
                    out.append({
                        "id": stored.get("doc_id"),
                        "path": stored.get("path"),
                        "type": stored.get("type", ""),
                        "text": stored.get("content", ""),
                        "meta": {k: stored[k] for k in META_FIELDS
                                 if stored.get(k) not in (None, "")},
                    })
            return out
        assert self._py is not None
        for doc in self._py.docs:
            if doc.get("path") in wanted:
                out.append({
                    "id": doc.get("id"),
                    "path": doc.get("path"),
                    "type": doc.get("type", ""),
                    "text": doc.get("text", ""),
                    "meta": dict(doc.get("meta") or {}),
                })
        return out

    def type_counts(self) -> dict[str, int]:
        """Nombre de documents par ``type`` (sans charger le texte quand whoosh est là)."""
        counts: dict[str, int] = {}
        if self._whoosh is not None:
            with self._whoosh.searcher() as searcher:
                reader = searcher.reader()
                if "type" in self._whoosh.schema.names():
                    from whoosh.query import Term

                    for term in list(reader.lexicon("type")):
                        value = term.decode("utf-8") if isinstance(term, bytes) else str(term)
                        # Une recherche (et non doc_frequency) ignore les documents supprimés.
                        n = len(searcher.search(Term("type", value), limit=None, scored=False))
                        if n:
                            counts[value or "unknown"] = counts.get(value or "unknown", 0) + n
                    known = sum(counts.values())
                    if reader.doc_count() > known:
                        counts["unknown"] = counts.get("unknown", 0) + reader.doc_count() - known
                else:
                    counts["unknown"] = int(reader.doc_count())
            return counts
        assert self._py is not None
        for doc in self._py.docs:
            t = doc.get("type") or "unknown"
            counts[t] = counts.get(t, 0) + 1
        return counts

    def delete(self, doc_id: Optional[str] = None, path: Optional[str] = None) -> int:
        """Supprime par ``doc_id`` ou par ``path`` ; renvoie le nombre supprimé."""
        if not doc_id and not path:
            return 0
        if self._whoosh is not None:
            writer = self._whoosh.writer()
            removed = writer.delete_by_term("doc_id", doc_id) if doc_id else 0
            if path:
                removed += writer.delete_by_term("path", path)
            writer.commit()
            return int(removed or 0)
        assert self._py is not None
        before = len(self._py.docs)
        self._py.docs = [
            d
            for d in self._py.docs
            if not ((doc_id and d.get("id") == doc_id) or (path and d.get("path") == path))
        ]
        return before - len(self._py.docs)

    def stats(self) -> dict:
        """Nombre de documents, répartition par type et volume de texte."""
        by_type: dict[str, int] = {}
        total_chars = 0
        if self._whoosh is not None:
            with self._whoosh.searcher() as searcher:
                docs = list(searcher.all_stored_fields())
            for d in docs:
                t = d.get("type") or "unknown"
                by_type[t] = by_type.get(t, 0) + 1
                total_chars += len(d.get("content", ""))
            n = len(docs)
            backend = "whoosh"
        else:
            assert self._py is not None
            for d in self._py.docs:
                t = d.get("type") or "unknown"
                by_type[t] = by_type.get(t, 0) + 1
                total_chars += len(d.get("text", ""))
            n = len(self._py.docs)
            backend = "bm25_pure"
        return {
            "documents": n,
            "by_type": by_type,
            "total_chars": total_chars,
            "backend": backend,
            "vector_available": bool(self._whoosh is not None and _VECTOR_AVAILABLE),
        }

    def finish(self) -> None:
        if self._py is not None:
            self._py.finish()
            self._save_json()

    # -- BM25 ----------------------------------------------------------------

    def search_bm25(self, query: str, top_k: int, filters: Optional[dict] = None,
                    expansion: Any = None, coverage: bool = False,
                    variations: bool = False) -> list[dict]:
        """Recherche BM25F via QueryParser sur ``content``, filtrée par ``filters``
        (voir :func:`whoosh_search`) ; ``expansion`` ajoute des synonymes (phase B) ;
        ``coverage`` ajoute à chaque résultat la part de la requête qu'il couvre."""
        if self._whoosh is not None:
            with self._whoosh.searcher(weighting=BM25F) as searcher:
                parser = _parser(self._whoosh.schema, variations)
                try:
                    q = parser.parse(natural_query(query))
                except Exception:
                    return []
                fq = _whoosh_filter(filters, self._whoosh.schema.names())
                if fq is False:
                    return []
                informative = informative_terms(q) if coverage else []
                if expansion is not None:
                    q = expansion.expand_query(q, self._whoosh.schema, ["content"],
                                               searcher=searcher, filter_query=fq)
                synonyms = _synonym_origins(expansion)
                if variations:
                    synonyms = {**_variant_origins(informative), **synonyms}
                n_docs = searcher.doc_count() or 1
                idf = {t: math.log(1 + n_docs / (1 + searcher.doc_frequency("content", t)))
                       for t in informative}
                results = searcher.search(q, limit=top_k, filter=fq, terms=coverage)
                out: list[dict] = []
                for hit in results:
                    stored = hit.fields()
                    out.append(
                        {
                            "doc_id": stored["doc_id"],
                            "path": stored["path"],
                            "title": stored["title"],
                            "score": float(hit.score),
                            "snippet": hit.highlights("content") or "",
                            "bm25_score": float(hit.score),
                            "vector_score": None,
                            "meta": {
                                k: stored[k] for k in META_FIELDS if stored.get(k) not in (None, "")
                            },
                            "coverage": (round(_coverage(hit, informative, idf, synonyms), 3)
                                         if coverage else None),
                        }
                    )
                return out
        assert self._py is not None
        ranked = self._py.search(query, max(top_k * 10, 50) if filters else top_k)
        docs = {d["id"]: d for d in self._py.docs}
        out = []
        for doc_id, score in ranked:
            doc = docs.get(doc_id, {})
            meta = dict(doc.get("meta") or {})
            if filters and not _meta_matches(meta, filters):
                continue
            out.append(
                {
                    "doc_id": doc_id,
                    "path": doc.get("path", ""),
                    "title": doc.get("title", ""),
                    "score": score,
                    "snippet": self._py.snippet(doc_id, query),
                    "bm25_score": score,
                    "vector_score": None,
                    "meta": meta,
                }
            )
            if len(out) >= top_k:
                break
        return out

    # -- Vectoriel pur --------------------------------------------------------

    def _row(self, stored: dict, score: float, *, bm25: Optional[float] = None,
             vector: Optional[float] = None, snippet: str = "") -> dict:
        content = stored.get("content", "") or ""
        return {
            "doc_id": stored.get("doc_id", ""),
            "path": stored.get("path", ""),
            "title": stored.get("title", ""),
            "score": float(score),
            "snippet": snippet or " ".join(content.split())[:240],
            "bm25_score": bm25,
            "vector_score": vector,
            "meta": {k: stored[k] for k in META_FIELDS if stored.get(k) not in (None, "")},
            "content": content,
        }

    def search_vector(self, query_vector: Sequence[float], top_k: int,
                      filters: Optional[dict] = None) -> list[dict]:
        """Recherche vectorielle pure via ``VectorSearcher`` (colonne native), filtrée par
        ``filters`` comme la recherche BM25."""
        if self._whoosh is None or not _VECTOR_AVAILABLE or VectorSearcher is None:
            return []
        fq = _whoosh_filter(filters, self._whoosh.schema.names())
        if fq is False:
            return []
        with self._whoosh.searcher() as searcher:
            # ``allowed`` s'applique avant le choix des voisins : un filtre très sélectif
            # (conversation privée) rend quand même ``top_k`` souvenirs autorisés.
            allowed = None if fq is None else set(searcher.docs_for_query(fq))
            vs = _vector_searcher(self.index_dir, searcher)
            hits = vs.search(l2_normalize(query_vector), k=top_k, allowed=allowed)
            out: list[dict] = []
            for docnum, score in hits:
                stored = searcher.stored_fields(docnum) or {}
                out.append(self._row(stored, float(score), vector=float(score)))
            return out

    # -- Hybride (BM25 + vecteur) ---------------------------------------------

    def search_hybrid(
        self,
        query: str,
        query_vector: Sequence[float],
        top_k: int,
        alpha: float = 0.5,
        method: str = "weighted",
        rrf_k: int = 60,
        expansion: Any = None,
        filters: Optional[dict] = None,
        coverage: bool = False,
        variations: bool = False,
        sparse_vector: Optional[dict[str, float]] = None,
    ) -> list[dict]:
        """Fusion BM25 + vecteur (colonne native ``embedding``). ``filters`` s'applique aux
        listes ; ``coverage`` : part de la requête présente dans chaque résultat.
        ``sparse_vector`` : vecteur creux de la question, troisième liste (fusion RRF)."""
        if self._whoosh is None or not _VECTOR_AVAILABLE or VectorSearcher is None:
            return []
        fq = _whoosh_filter(filters, self._whoosh.schema.names())
        if fq is False:
            return []
        with self._whoosh.searcher(weighting=BM25F) as searcher:
            parser = _parser(self._whoosh.schema, variations)
            try:
                parsed = parser.parse(natural_query(query))
            except Exception:
                return []
            informative = informative_terms(parsed) if coverage else []
            if expansion is not None:
                parsed = expansion.expand_query(parsed, self._whoosh.schema, ["content"],
                                                searcher=searcher, filter_query=fq)
            synonyms = _synonym_origins(expansion)
            if variations:
                synonyms = {**_variant_origins(informative), **synonyms}
            n_docs = searcher.doc_count() or 1
            idf = {t: math.log(1 + n_docs / (1 + searcher.doc_frequency("content", t)))
                   for t in informative}
            # Fusion faite ici plutôt que par ``HybridSearcher`` : celui-ci n'accepte qu'un
            # ``VectorSearcher`` construit sur le lecteur de sa recherche, ce qui obligerait à
            # recopier tous les vecteurs à chaque question (voir ``_vector_searcher``).
            # Mêmes candidats : top_k par les mots, 20 au moins par les vecteurs, les deux sous
            # le même filtre.
            cand = max(top_k * 3, 20)
            lexical = searcher.search(parsed, limit=top_k, filter=fq)
            bm25 = {hit.docnum: float(hit.score) for hit in lexical}
            allowed = None if fq is None else set(searcher.docs_for_query(fq))
            vector = {
                docnum: float(score)
                for docnum, score in _vector_searcher(self.index_dir, searcher).search(
                    l2_normalize(query_vector), k=cand, allowed=allowed)
            }
            sparse: dict[int, float] = {}
            if sparse_vector and _SPARSE_AVAILABLE and "sparse" in self._whoosh.schema.names():
                try:
                    sparse = {hit.docnum: float(hit.score) for hit in searcher.search(
                        SparseQuery("sparse", sparse_vector, top_terms=64), limit=cand,
                        filter=fq)}
                except Exception as exc:  # liste creuse ignorée : mots et sens suffisent
                    logger.debug("whoosh-memory: recherche creuse ignorée : %s", exc)
            fused = _fuse(bm25, vector, method=method, alpha=alpha, rrf_k=rrf_k, sparse=sparse)
            class _R:  # même forme que HybridResult pour la suite
                __slots__ = ("docnum", "score", "bm25_score", "vector_score")

                def __init__(self, docnum: int, score: float) -> None:
                    self.docnum, self.score = docnum, score
                    self.bm25_score = bm25.get(docnum, 0.0)
                    self.vector_score = vector.get(docnum, 0.0)

            results = [_R(d, sc) for d, sc in fused[:top_k]]
            analyzer = self._whoosh.schema["content"].analyzer if coverage else None
            out: list[dict] = []
            for r in results:
                stored = searcher.stored_fields(r.docnum) or {}
                row = self._row(stored, float(r.score), bm25=float(r.bm25_score),
                                vector=float(r.vector_score))
                if coverage:
                    row["coverage"] = round(_text_coverage(
                        row["content"], informative, idf, synonyms, analyzer), 3)
                out.append(row)
            return out


def _parser(schema: Any, variations: bool) -> Any:
    """Analyseur de requête sur ``content`` ; ``variations`` : chaque mot cherche aussi ses formes
    anglaises (pluriel, conjugaison : refund → refunds, refunded), sans reconstruire l'index."""
    kwargs: dict[str, Any] = {"group": OrGroup.factory(0.9)}
    if variations:
        from whoosh.query import Variations

        kwargs["termclass"] = Variations
    return QueryParser("content", schema, **kwargs)


def _variant_origins(informative: list[str]) -> dict[str, str]:
    """Forme anglaise d'un mot → le mot de la requête (part couverte, avec ``variations``)."""
    try:
        from whoosh.lang.morph_en import variations as english_variations
    except Exception:
        return {}
    out: dict[str, str] = {}
    for word in informative:
        for form in english_variations(word):
            out.setdefault(form, word)
    return out


_VECTOR_CACHE: dict[str, tuple[int, Any]] = {}
_VECTOR_CACHE_LOCK = threading.Lock()


def _vector_searcher(index_dir: Path, searcher: Any) -> Any:
    """``VectorSearcher`` gardé tant que l'index ne change pas : il recopie tous les vecteurs
    dans une matrice à sa création (environ 40 ms à 10 000 souvenirs). La matrice ne dépend que
    de la génération de l'index, qui fixe les docnums."""
    reader = searcher.reader()
    generation = reader.generation() if hasattr(reader, "generation") else None
    key = str(index_dir)
    if generation is not None and generation >= 0:
        with _VECTOR_CACHE_LOCK:
            cached = _VECTOR_CACHE.get(key)
            if cached is not None and cached[0] == generation:
                return cached[1]
    vs = VectorSearcher(reader, "embedding")
    if generation is not None and generation >= 0:
        with _VECTOR_CACHE_LOCK:
            _VECTOR_CACHE[key] = (generation, vs)
    return vs


def _fuse(bm25: dict[int, float], vector: dict[int, float], *, method: str, alpha: float,
          rrf_k: int, sparse: Optional[dict[int, float]] = None) -> list[tuple[int, float]]:
    """Fusion des listes (docnum → score), comme ``HybridSearcher`` de whoosh-ng. ``sparse`` :
    troisième liste (vecteurs creux), prise en compte par ``rrf`` seulement (le mode pondéré
    reste à deux listes : la moyenne pondérée de trois échelles n'a pas été mesurée).
    ``rrf`` : somme de ``1 / (rrf_k + rang)`` (rang compté depuis 1) ; ``weighted`` :
    ``alpha`` × BM25 + (1 − ``alpha``) × similarité, chacun ramené entre 0 et 1 (min-max).
    Égalités départagées par docnum."""
    scores: dict[int, float] = {}
    if method == "weighted":
        for ranking, weight in ((bm25, alpha), (vector, 1 - alpha)):
            if not ranking:
                continue
            low, high = min(ranking.values()), max(ranking.values())
            for doc, value in ranking.items():
                scaled = (value - low) / (high - low) if high > low else 1.0
                scores[doc] = scores.get(doc, 0.0) + weight * scaled
    else:
        for ranking in (bm25, vector, sparse or {}):
            ordered = sorted(ranking.items(), key=lambda kv: (-kv[1], kv[0]))
            for rank, (doc, _value) in enumerate(ordered, start=1):
                scores[doc] = scores.get(doc, 0.0) + 1.0 / (rrf_k + rank)
    return sorted(scores.items(), key=lambda kv: (-kv[1], kv[0]))


def _synonym_origins(expansion: Any) -> dict[str, str]:
    """Terme ajouté par l'expansion → mot de la requête d'origine."""
    synonyms: dict[str, str] = {}
    for added in (getattr(expansion, "added", None) or []):
        for word in str(added.get("term", "")).split():
            synonyms.setdefault(word, str(added.get("original", "")))
    return synonyms


def _text_coverage(text: str, informative: list[str], idf: dict[str, float],
                   synonyms: dict[str, str], analyzer: Any) -> float:
    """Comme :func:`_coverage`, à partir du texte du document (résultats hybrides)."""
    total = sum(idf[t] for t in informative)
    if total <= 0 or analyzer is None:
        return 0.0
    words = {tok.text for tok in analyzer(text or "")}
    covered = {synonyms.get(w, w) for w in words} | words
    return sum(idf[t] for t in informative if t in covered) / total


def _embeddings_available() -> bool:
    for name in ("libembedding_ng", "fastembed", "sentence_transformers"):
        try:
            __import__(name)
            return True
        except Exception:
            continue
    return False


def _resolve_mode(
    mode: str | None,
    hybrid: str | bool,
    use_embeddings: Optional[bool],
    embeddings_ok: bool,
) -> str:
    """Résout le mode effectif (bm25 | vector | hybrid) depuis les paramètres."""
    if mode is not None:
        m = str(mode).strip().lower()
        if m in ("vector", "vec", "embedding", "embeddings"):
            return "vector" if embeddings_ok and _VECTOR_AVAILABLE else "bm25"
        if m in ("hybrid", "mixed", "fusion"):
            return "hybrid" if embeddings_ok and _VECTOR_AVAILABLE else "bm25"
        return "bm25"
    if isinstance(hybrid, bool):
        forced = hybrid
    else:
        forced = str(hybrid).strip().lower() in {"true", "1", "yes", "on"}
    if str(hybrid).strip().lower() in {"false", "0", "no", "off"}:
        return "bm25"
    if forced:
        return "hybrid" if embeddings_ok and _VECTOR_AVAILABLE else "bm25"
    # auto
    if use_embeddings is True:
        return "hybrid" if embeddings_ok and _VECTOR_AVAILABLE else "bm25"
    if use_embeddings is False:
        return "bm25"
    return "hybrid" if embeddings_ok and _VECTOR_AVAILABLE else "bm25"


def whoosh_search(
    index_dir: str | os.PathLike[str],
    query: str,
    *,
    top_k: int = 10,
    hybrid: str | bool = "auto",
    use_embeddings: Optional[bool] = None,
    embeddings=None,
    mode: Optional[str] = None,
    dimension: int = DEFAULT_EMBEDDING_DIM,
    alpha: float = 0.5,
    method: str = "weighted",
    rrf_k: int = 60,
    filters: Optional[dict] = None,
    expansion: Any = None,
    coverage: bool = False,
    variations: bool = False,
    sparse: Any = None,
) -> list[SearchHit]:
    """Recherche dans un index whoosh (BM25, vecteur ou hybride).

    Args:
        index_dir: répertoire de l'index whoosh (créé si vide).
        query: texte de la requête.
        top_k: nombre de résultats.
        hybrid: "true"/"false"/"auto" (ou bool) — conservé pour compatibilité.
        use_embeddings: forcé à True/False (compatibilité).
        embeddings: instance ``Embeddings`` (embeddings.py) ; fournit le
            vecteur de requête pour les modes vector/hybrid. Si ``None``,
            la recherche retombe sur BM25 seul.
        mode: "bm25" | "vector" | "hybrid" | "auto" (prioritaire sur hybrid).
        dimension: dimension des vecteurs (doit matcher le schéma d'index).
        alpha: poids BM25 en mode pondéré (vector = 1 - alpha).
        method: "weighted" | "rrf".
        rrf_k: constante k du RRF.
        filters: restreint les résultats (tous les modes) sur les métadonnées :
            ``{"eq": {champ: valeur}, "any": [(champ, valeur), ...], "since": ts,
            "until": ts}`` — ``eq`` : toutes les égalités ; ``any`` : au moins une ;
            ``since`` / ``until`` : bornes (secondes UTC) sur ``created_at``.
        expansion: :class:`whoosh_memory.expansion.Expansion` (synonymes) ; après l'appel,
            ``expansion.added`` liste les termes ajoutés. ``None`` : requête telle quelle.
        coverage: BM25 : ``SearchHit.coverage`` reçoit la part (0 à 1) des mots de la requête,
            pondérés par leur rareté, trouvés dans le document (sert de seuil au rappel
            automatique). Les mots-outils et interrogatifs ne comptent pas.
        variations: chaque mot cherche aussi ses formes anglaises (pluriel, conjugaison).
        sparse: :class:`whoosh_memory.sparse.SparseModel` prêt ; en hybride RRF, ajoute la liste
            des vecteurs creux. ``None`` : mots et sens seulement.

    Returns:
        Liste de SearchHit triée par score décroissant.
    """
    query = (query or "").strip()
    if not query or top_k <= 0:
        return []

    embeddings_ok = bool(embeddings is not None and getattr(embeddings, "available", False))
    mode_eff = _resolve_mode(mode, hybrid, use_embeddings, embeddings_ok)

    index = _Index(Path(index_dir), dimension=dimension)
    index.finish()

    query_vector = None
    if mode_eff in ("vector", "hybrid") and embeddings_ok:
        try:
            query_vector = (embeddings.embed_query(query) if hasattr(embeddings, "embed_query")
                            else embeddings.embed(query))
        except Exception:
            query_vector = None
        if query_vector is None:
            mode_eff = "bm25"

    if mode_eff == "vector" and query_vector is not None:
        rows = index.search_vector(query_vector, top_k, filters=filters)
        source = "vector"
    elif mode_eff == "hybrid" and query_vector is not None:
        sparse_vector = sparse.encode_query(query) if sparse is not None else None
        rows = index.search_hybrid(
            query, query_vector, top_k, alpha=alpha, method=method, rrf_k=rrf_k,
            expansion=expansion, filters=filters, coverage=coverage, variations=variations,
            sparse_vector=sparse_vector,
        )
        source = "hybrid"
    else:
        rows = index.search_bm25(query, top_k, filters=filters, expansion=expansion,
                                 coverage=coverage, variations=variations)
        source = "bm25"

    hits: list[SearchHit] = []
    for row in rows:
        hits.append(
            SearchHit(
                doc_id=row["doc_id"],
                path=row["path"],
                title=row["title"],
                score=round(float(row["score"]), 4),
                snippet=(row.get("snippet") or "")[:240],
                source=source,
                vector_score=row.get("vector_score"),
                bm25_score=row.get("bm25_score"),
                meta=dict(row.get("meta") or {}),
                coverage=row.get("coverage"),
            )
        )
    return hits


def _whoosh_filter(filters: Optional[dict], names: Iterable[str]):
    """Requête de filtre whoosh, ``None`` (aucun filtre) ou ``False`` (rien ne peut matcher)."""
    if not filters:
        return None
    from whoosh.query import And, NumericRange, Or, Term

    names = set(names)
    clauses = []
    for key, value in (filters.get("eq") or {}).items():
        if key not in names:
            return False
        clauses.append(Term(key, str(value)))
    any_of = [(k, v) for k, v in (filters.get("any") or []) if k in names and v not in (None, "")]
    if filters.get("any") is not None:
        if not any_of:
            return False
        clauses.append(Or([Term(k, str(v)) for k, v in any_of]))
    since, until = filters.get("since"), filters.get("until")
    if since is not None or until is not None:
        clauses.append(
            NumericRange(
                "created_at",
                int(since) if since is not None else None,
                int(until) if until is not None else None,
            )
        )
    if not clauses:
        return None
    return clauses[0] if len(clauses) == 1 else And(clauses)


def _meta_matches(meta: dict, filters: dict) -> bool:
    """Équivalent de :func:`_whoosh_filter` pour le repli BM25 pur."""
    for key, value in (filters.get("eq") or {}).items():
        if str(meta.get(key, "")) != str(value):
            return False
    any_of = filters.get("any")
    if any_of is not None and not any(
        v not in (None, "") and str(meta.get(k, "")) == str(v) for k, v in any_of
    ):
        return False
    created = meta.get("created_at")
    if filters.get("since") is not None and (created is None or created < filters["since"]):
        return False
    if filters.get("until") is not None and (created is None or created > filters["until"]):
        return False
    return True


def index_documents(
    index_dir: str | os.PathLike[str],
    documents: Iterable[ExtractedDocument | ParsedSkill],
    *,
    embeddings=None,
    dimension: int = DEFAULT_EMBEDDING_DIM,
) -> int:
    """Indexe des documents (fichiers extraits ou skills parsés).

    Applique le découpage ~1000 caractères / overlap 150. Si ``embeddings``
    est fourni et disponible, chaque chunk est encodé et stocké dans la
    colonne ``embedding`` (recherche vectorielle/hybride ultérieure).
    Retourne le nombre de chunks indexés.
    """
    index = _Index(Path(index_dir), dimension=dimension)
    count = 0
    for document in documents:
        if isinstance(document, ParsedSkill):
            text = document.content
            doc_id = f"skill:{document.path}"
            path = document.path
            title = document.title
            doc_type = "skill"
        else:
            text = document.text
            doc_id = f"file:{document.path}"
            path = document.path
            title = document.title
            doc_type = "file"
        chunks = chunk_text(
            text, size=DEFAULT_CHUNK_SIZE, overlap=DEFAULT_CHUNK_OVERLAP
        )
        for i, chunk in enumerate(chunks):
            chunk_id = f"{doc_id}#{i}" if len(chunks) > 1 else doc_id
            vec = None
            if embeddings is not None and getattr(embeddings, "available", False):
                try:
                    vec = embeddings.embed(chunk)
                except Exception:
                    vec = None
            index.add(chunk_id, path, title, chunk, embedding=vec, doc_type=doc_type)
            count += 1
    index.finish()
    return count


__all__ = ["SearchHit", "whoosh_search", "index_documents"]