"""Outil whoosh_search (Section 5) — plugin whoosh-memory.

Recherche sur l'index whoosh-ng avec trois modes :

- ``bm25``    : BM25F classique via ``QueryParser`` sur le champ ``content``.
- ``vector``  : recherche vectorielle pure via ``VectorSearcher`` (similarité
  cosinus sur la colonne native ``embedding``).
- ``hybrid``  : fusion BM25 + vecteur via ``HybridSearcher`` en mode colonne
  native (``vector_column="embedding"``) — fusion pondérée (``alpha``) ou RRF.

Quand whoosh-ng n'est pas importable (ou ``numpy`` absent), le plugin se
DÉgrade en BM25 pur Python (``_PyBM25Index``), sans erreur ni appel réseau.

Le mode ``auto`` choisit hybride si un provider d'embeddings est disponible et
que la colonne vectorielle existe, sinon BM25 seul.
"""

from __future__ import annotations

import math
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Optional, Sequence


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
    from whoosh_modern.searching import HybridSearcher, VectorSearcher

    _VECTOR_AVAILABLE = True
except Exception:  # ImportError / ModuleNotFoundError / numpy absent
    VECTOR = None
    HybridSearcher = None
    VectorSearcher = None
    _VECTOR_AVAILABLE = False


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


def _make_schema(dimension: int) -> Schema:
    """Schéma de l'index de recherche (doc_id/path/title/content + métadonnées + embedding)."""
    fields = {
        "doc_id": ID(stored=True, unique=True),
        "path": ID(stored=True),
        "title": TEXT(stored=True),
        "content": TEXT(stored=True),
        "type": ID(stored=True),
        **_meta_field_types(),
    }
    if _VECTOR_AVAILABLE:
        # whoosh-ng 7 : VectorSearcher calcule un produit scalaire et suppose des vecteurs
        # normalisés (``normalized=True``) ; le plugin normalise toujours avant d'écrire et de
        # chercher (``l2_normalize``). Un index créé en 5.4 (sans ce drapeau) s'ouvre tel quel :
        # ses vecteurs étaient déjà normalisés par défaut.
        fields["embedding"] = VECTOR(stored=True, dimension=dimension, normalized=True)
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
        missing = {k: v for k, v in _meta_field_types().items() if k not in names}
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
    ) -> None:
        """Ajoute ou remplace (upsert sur ``doc_id``) un document."""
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
            writer = self._whoosh.writer(timeout=10.0, delay=0.1)
            writer.update_document(**fields)
            writer.commit()
        else:
            self._py.add(doc_id, path, title, text, doc_type, meta)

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
                    expansion: Any = None, coverage: bool = False) -> list[dict]:
        """Recherche BM25F via QueryParser sur ``content``, filtrée par ``filters``
        (voir :func:`whoosh_search`) ; ``expansion`` ajoute des synonymes (phase B) ;
        ``coverage`` ajoute à chaque résultat la part de la requête qu'il couvre."""
        if self._whoosh is not None:
            with self._whoosh.searcher(weighting=BM25F) as searcher:
                parser = QueryParser("content", self._whoosh.schema, group=OrGroup.factory(0.9))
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
                synonyms: dict[str, str] = {}
                for added in (getattr(expansion, "added", None) or []):
                    for word in str(added.get("term", "")).split():
                        synonyms.setdefault(word, str(added.get("original", "")))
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

    def search_vector(self, query_vector: Sequence[float], top_k: int) -> list[dict]:
        """Recherche vectorielle pure via ``VectorSearcher`` (colonne native)."""
        if self._whoosh is None or not _VECTOR_AVAILABLE or VectorSearcher is None:
            return []
        with self._whoosh.searcher() as searcher:
            vs = VectorSearcher(searcher.reader(), "embedding")
            hits = vs.search(l2_normalize(query_vector), k=top_k)  # [(docnum, score)]
            out: list[dict] = []
            for docnum, score in hits:
                stored = searcher.stored_fields(docnum) or {}
                out.append(
                    {
                        "doc_id": stored.get("doc_id", ""),
                        "path": stored.get("path", ""),
                        "title": stored.get("title", ""),
                        "score": float(score),
                        "snippet": "",
                        "bm25_score": None,
                        "vector_score": float(score),
                    }
                )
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
    ) -> list[dict]:
        """Fusion BM25 + vecteur via ``HybridSearcher`` en mode colonne native."""
        if self._whoosh is None or not _VECTOR_AVAILABLE or HybridSearcher is None:
            return []
        with self._whoosh.searcher(weighting=BM25F) as searcher:
            parser = QueryParser("content", self._whoosh.schema, group=OrGroup.factory(0.9))
            try:
                parsed = parser.parse(natural_query(query))
            except Exception:
                return []
            if expansion is not None:
                parsed = expansion.expand_query(parsed, self._whoosh.schema, ["content"],
                                                searcher=searcher)
            hybrid = HybridSearcher(
                searcher, id_field="doc_id", vector_column="embedding"
            )
            results = hybrid.search(
                parsed,  # objet Query pre-parsé (évite le défaut schema.names()[0])
                query_vector=l2_normalize(query_vector),
                limit=top_k,
                alpha=alpha,
                method=method,
                rrf_k=rrf_k,
                vector_k=top_k,
            )
            out: list[dict] = []
            for r in results:
                fields = r.fields or {}
                out.append(
                    {
                        "doc_id": r.doc_id or fields.get("doc_id", ""),
                        "path": fields.get("path", ""),
                        "title": fields.get("title", ""),
                        "score": float(r.score),
                        "snippet": "",
                        "bm25_score": float(r.bm25_score),
                        "vector_score": float(r.vector_score),
                    }
                )
            return out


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
        filters: restreint les résultats (mode BM25) sur les métadonnées :
            ``{"eq": {champ: valeur}, "any": [(champ, valeur), ...], "since": ts,
            "until": ts}`` — ``eq`` : toutes les égalités ; ``any`` : au moins une ;
            ``since`` / ``until`` : bornes (secondes UTC) sur ``created_at``.
        expansion: :class:`whoosh_memory.expansion.Expansion` (synonymes) ; après l'appel,
            ``expansion.added`` liste les termes ajoutés. ``None`` : requête telle quelle.
        coverage: BM25 : ``SearchHit.coverage`` reçoit la part (0 à 1) des mots de la requête,
            pondérés par leur rareté, trouvés dans le document (sert de seuil au rappel
            automatique). Les mots-outils et interrogatifs ne comptent pas.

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
            query_vector = embeddings.embed(query)
        except Exception:
            query_vector = None
        if query_vector is None:
            mode_eff = "bm25"

    if mode_eff == "vector" and query_vector is not None:
        rows = index.search_vector(query_vector, top_k)
        source = "vector"
    elif mode_eff == "hybrid" and query_vector is not None:
        rows = index.search_hybrid(
            query, query_vector, top_k, alpha=alpha, method=method, rrf_k=rrf_k,
            expansion=expansion,
        )
        source = "hybrid"
    else:
        rows = index.search_bm25(query, top_k, filters=filters, expansion=expansion,
                                 coverage=coverage)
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