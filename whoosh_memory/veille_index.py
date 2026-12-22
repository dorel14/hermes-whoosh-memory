"""Index dédié à la veille : une fiche par URL, alimentée par un agent (souvent un cron).

- **Une URL = une fiche.** L'URL est normalisée (schéma et hôte en minuscules, fragment et
  paramètres de suivi ``utm_*``, ``fbclid``… retirés, ``/`` final ignoré) ; son empreinte est
  la clé. Revoir la même source met la fiche à jour et incrémente ``seen_count`` (signal de
  tendance : un sujet qui revient souvent).
- **La fraîcheur compte.** Le score BM25 est multiplié par une décroissance exponentielle
  (demi-vie configurable) sur la date de publication, sinon la date de dernière collecte.
- **Concurrence.** Le cron et la session principale tournent souvent dans le même process
  (gateway) avec deux instances du fournisseur : chaque écriture attend le verrou whoosh
  (``writer(timeout=...)``) au lieu d'échouer.
"""

from __future__ import annotations

import hashlib
import logging
import math
import re
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Optional
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from .search import natural_query

logger = logging.getLogger(__name__)

__all__ = ["VeilleIndex", "normalize_url", "parse_date"]

_TRACKING_PARAMS = re.compile(
    r"^(utm_[a-z]+|fbclid|gclid|mc_cid|mc_eid|igshid|ref|ref_src|ref_url|si|spm|_hs[a-z]+)$", re.I
)
_TAG_RE = re.compile(r"<[^>]+>")
_DAY = 86400.0
_LOCK_TIMEOUT = 10.0


def normalize_url(url: str) -> str:
    url = (url or "").strip()
    if not url:
        raise ValueError("url est obligatoire")
    if "://" not in url:
        url = "https://" + url
    parts = urlsplit(url)
    if parts.scheme.lower() not in ("http", "https") or not parts.netloc:
        raise ValueError(f"URL invalide : {url}")
    host = parts.netloc.lower()
    if host.startswith("www."):
        host = host[4:]
    query = urlencode(
        sorted((k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
               if not _TRACKING_PARAMS.match(k))
    )
    path = parts.path.rstrip("/") or "/"
    return urlunsplit((parts.scheme.lower(), host, path, query, ""))


def parse_date(value: Any) -> Optional[float]:
    """Horodatage (s) depuis un nombre, ``AAAA-MM-JJ`` ou ISO 8601 ; ``None`` si vide/illisible."""
    if value in (None, ""):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip().replace("Z", "+00:00")
    for candidate in (text, text[:10]):
        try:
            dt = datetime.fromisoformat(candidate)
        except ValueError:
            continue
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    return None


def _iso(ts: Optional[float]) -> str:
    if not ts:
        return ""
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d")


def _as_list(value: Any) -> list[str]:
    if isinstance(value, str):
        value = re.split(r"[,;\n]", value)
    if not isinstance(value, (list, tuple)):
        return []
    out: list[str] = []
    for item in value:
        text = str(item).strip()
        if text and text.lower() not in {o.lower() for o in out}:
            out.append(text)
    return out


#: Fiche de veille telle qu'elle est enregistrée (une par URL), pour l'affichage :
#: ``(champ, type, rempli par, description)``. Le schéma est fixe : les mêmes champs pour
#: toutes les collections de veille, remplis par ``whoosh_veille_add``.
RECORD_FIELDS: tuple[tuple[str, str, str, str], ...] = (
    ("url", "texte", "agent", "Adresse de la source, normalisée (sans utm_*, fbclid ni www.) : "
     "une seule fiche par URL."),
    ("title", "texte", "agent", "Titre de la source."),
    ("summary", "texte", "agent", "Résumé de 2 à 5 phrases écrit par l'agent avec ses mots."),
    ("key_points", "liste", "agent", "Points clés, un par ligne (facultatif)."),
    ("topics", "mots-clés", "agent", "Thèmes courts, fusionnés quand la source est revue ; "
     "filtrables."),
    ("published_at", "date", "agent", "Date de publication si l'agent la connaît (sinon la "
     "fraîcheur se calcule sur la dernière collecte)."),
    ("lang", "texte", "agent", "Langue de la source (ex. fr, en ; facultatif)."),
    ("first_seen", "date", "automatique", "Première collecte."),
    ("last_seen", "date", "automatique", "Dernière collecte : sert à la purge."),
    ("seen_count", "nombre", "automatique", "Nombre de fois où la source a été revue : indice "
     "de tendance."),
    ("collected_by", "texte", "automatique", "Contexte de l'agent qui l'a enregistrée (ex. cron)."),
)


def _schema():
    from whoosh.analysis import CharsetFilter, StandardAnalyzer
    from whoosh.fields import ID, KEYWORD, NUMERIC, STORED, TEXT, Schema
    from whoosh.support.charset import accent_map

    analyzer = StandardAnalyzer() | CharsetFilter(accent_map)
    return Schema(
        doc_id=ID(stored=True, unique=True),
        url=ID(stored=True),
        source=ID(stored=True),
        title=TEXT(stored=True, analyzer=analyzer, field_boost=3.0),
        summary=TEXT(stored=True, analyzer=analyzer, field_boost=1.5),
        key_points=TEXT(stored=True, analyzer=analyzer),
        topics=KEYWORD(stored=True, commas=True, lowercase=True, scorable=True, field_boost=2.5),
        published_at=NUMERIC(int, bits=64, stored=True, sortable=True),  # secondes UTC
        first_seen=NUMERIC(int, bits=64, stored=True, sortable=True),  # secondes UTC
        last_seen=NUMERIC(int, bits=64, stored=True, sortable=True),  # secondes UTC
        seen_count=NUMERIC(int, stored=True),
        collected_by=ID(stored=True),
        lang=ID(stored=True),
        extra=STORED(),
    )


_CREATE_LOCK = threading.Lock()


class VeilleIndex:
    SEARCH_FIELDS = ["title", "summary", "key_points", "topics"]

    def __init__(self, index_dir: Path, *, half_life_days: float = 30.0,
                 fields: Optional[list[Any]] = None) -> None:
        """``fields`` : champs ajoutés par l'utilisateur (:class:`photo_schema.PhotoField`),
        remplis par l'agent avec ``add(fields=…)``."""
        from whoosh.index import create_in, exists_in, open_dir

        from . import photo_index

        self.index_dir = Path(index_dir)
        self.index_dir.mkdir(parents=True, exist_ok=True)
        self.half_life_days = max(0.0, float(half_life_days))
        self.fields = list(fields or [])
        with _CREATE_LOCK:  # dashboard et agent peuvent ouvrir le même index en même temps
            if exists_in(str(self.index_dir)):
                self._ix = open_dir(str(self.index_dir))
                if photo_index.add_missing_fields(self._ix, self.fields):
                    self._ix = open_dir(str(self.index_dir))
            else:
                schema = _schema()
                for key, field in photo_index.dynamic_fields(self.fields).items():
                    schema.add(key, field)
                self._ix = create_in(str(self.index_dir), schema)

    def add_fields(self, fields: list[Any]) -> None:
        """Colonnes des champs ajoutés au schéma (sans réindexer)."""
        from whoosh.index import open_dir

        from . import photo_index

        with _CREATE_LOCK:
            if photo_index.add_missing_fields(self._ix, fields):
                self._ix = open_dir(str(self.index_dir))
        self.fields += [f for f in fields if f.name not in {g.name for g in self.fields}]

    def _writer(self):
        return self._ix.writer(timeout=_LOCK_TIMEOUT, delay=0.1)

    # -- écriture --

    def add(
        self,
        *,
        url: str,
        title: str,
        summary: str,
        key_points: Iterable[str] | str = (),
        topics: Iterable[str] | str = (),
        published_at: Any = None,
        collected_by: str = "",
        lang: str = "",
        now: Optional[float] = None,
        fields: Optional[dict[str, Any]] = None,
    ) -> dict[str, Any]:
        """Crée ou met à jour la fiche de ``url`` ; renvoie ``{id, url, created, seen_count}``.

        ``fields`` : valeurs des champs ajoutés au schéma (validées : ``ValueError`` détaillée) ;
        une source revue garde les valeurs qui ne sont pas renvoyées."""
        from . import photo_index
        from .photo_schema import validate_record

        values = validate_record(fields or {}, self.fields) if self.fields else {}
        if fields and not self.fields:
            raise ValueError("cette collection de veille n'a pas de champs ajoutés : fields "
                             "ne s'applique pas")
        canonical = normalize_url(url)
        title = (title or "").strip()
        summary = (summary or "").strip()
        doc_id = "veille:" + hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:24]
        now = time.time() if now is None else now
        previous = self.get(doc_id=doc_id)
        topic_list = _as_list(topics)
        if isinstance(key_points, str):
            points = [ln.strip().lstrip("-• ").strip() for ln in key_points.splitlines()]
            points = [p for p in points if p]
        else:
            points = [str(p).strip() for p in key_points if str(p).strip()]
        if previous:
            topic_list = _as_list([*previous.get("topics", []), *topic_list])
            title = title or previous.get("title", "")
            summary = summary or previous.get("summary", "")
            points = points or previous.get("key_points_list", [])
        if not title and not summary:
            raise ValueError("title ou summary est obligatoire")
        published = parse_date(published_at) or (previous or {}).get("published_ts")
        fields = {
            "doc_id": doc_id,
            "url": canonical,
            "source": urlsplit(canonical).netloc,
            "title": title,
            "summary": summary,
            "key_points": "\n".join(f"- {p.lstrip('- ')}" for p in points if p),
            "topics": ",".join(t.lower() for t in topic_list),
            "first_seen": int((previous or {}).get("first_seen_ts") or now),
            "last_seen": int(now),
            "seen_count": int((previous or {}).get("seen_count", 0)) + 1,
            "collected_by": collected_by or (previous or {}).get("collected_by", ""),
            "lang": lang or (previous or {}).get("lang", ""),
        }
        if published:
            fields["published_at"] = int(published)
        if self.fields:
            kept = {k: v for k, v in ((previous or {}).get("fields") or {}).items()
                    if v not in ("", None, [])}
            given = {k: v for k, v in values.items() if v not in ("", None, [])}
            fields.update(photo_index.field_values(self.fields, {**kept, **given}))
        writer = self._writer()
        try:
            writer.update_document(**fields)
            writer.commit()
        except Exception:
            writer.cancel()
            raise
        return {
            "id": doc_id,
            "url": canonical,
            "created": previous is None,
            "seen_count": fields["seen_count"],
        }

    def delete(self, *, doc_id: str = "", url: str = "") -> int:
        if url and not doc_id:
            doc_id = "veille:" + hashlib.sha256(normalize_url(url).encode()).hexdigest()[:24]
        if not doc_id:
            return 0
        writer = self._writer()
        removed = writer.delete_by_term("doc_id", doc_id)
        writer.commit()
        return int(removed or 0)

    def purge(self, max_age_days: float, *, now: Optional[float] = None) -> int:
        """Supprime les fiches non revues depuis ``max_age_days`` jours (0 : jamais)."""
        if not max_age_days or max_age_days <= 0:
            return 0
        from whoosh.query import NumericRange

        cutoff = (time.time() if now is None else now) - max_age_days * _DAY
        writer = self._writer()
        removed = writer.delete_by_query(NumericRange("last_seen", None, int(cutoff), endexcl=True))
        writer.commit()
        return int(removed or 0)

    # -- lecture --

    def _to_item(self, stored: dict[str, Any], *, score: Optional[float] = None,
                 snippet: str = "") -> dict[str, Any]:
        points = [p[2:] if p.startswith("- ") else p
                  for p in (stored.get("key_points") or "").splitlines() if p.strip()]
        item = {
            "id": stored.get("doc_id"),
            "url": stored.get("url"),
            "source": stored.get("source"),
            "title": stored.get("title", ""),
            "summary": stored.get("summary", ""),
            "key_points": points,
            "topics": [t for t in (stored.get("topics") or "").split(",") if t],
            "published_at": _iso(stored.get("published_at")),
            "first_seen": _iso(stored.get("first_seen")),
            "last_seen": _iso(stored.get("last_seen")),
            "seen_count": int(stored.get("seen_count") or 1),
            "collected_by": stored.get("collected_by", ""),
        }
        if self.fields:
            from . import photo_index

            item["fields"] = photo_index.stored_values(self.fields, stored)
        if snippet:
            item["snippet"] = snippet
        if score is not None:
            item["score"] = round(score, 3)
        return item

    def get(self, *, doc_id: str = "", url: str = "") -> Optional[dict[str, Any]]:
        if url and not doc_id:
            doc_id = "veille:" + hashlib.sha256(normalize_url(url).encode()).hexdigest()[:24]
        with self._ix.searcher() as searcher:
            stored = searcher.document(doc_id=doc_id)
        if not stored:
            return None
        item = self._to_item(stored)
        item.update(
            key_points_list=item["key_points"],
            published_ts=stored.get("published_at"),
            first_seen_ts=stored.get("first_seen"),
        )
        return item

    def _freshness(self, stored: dict[str, Any], now: float) -> float:
        if not self.half_life_days:
            return 1.0
        ts = stored.get("published_at") or stored.get("last_seen") or now
        age_days = max(0.0, (now - float(ts)) / _DAY)
        return math.pow(0.5, age_days / self.half_life_days)

    def search(
        self,
        query: str = "",
        *,
        topics: Iterable[str] | str = (),
        since_days: Optional[float] = None,
        limit: int = 5,
        now: Optional[float] = None,
        where: Optional[dict[str, Any]] = None,
        expansion: Any = None,
    ) -> list[dict[str, Any]]:
        """Recherche pondérée par la fraîcheur ; sans ``query``, les fiches les plus récentes.
        ``where`` : filtres sur les champs ajoutés au schéma ; ``expansion`` : synonymes."""
        from whoosh.qparser import MultifieldParser, OrGroup
        from whoosh.query import And, Every, NumericRange, Or, Term

        from .collections import _field_filter

        now = time.time() if now is None else now
        clauses = []
        by_name = {f.name: f for f in self.fields}
        for key, value in (where or {}).items():
            if key not in by_name:
                raise ValueError(f"champ inconnu : {key}")
            clauses.append(_field_filter(self._ix.schema, by_name[key], value))
        topic_list = [t.lower() for t in _as_list(topics)]
        if topic_list:
            clauses.append(Or([Term("topics", t) for t in topic_list]))
        if since_days:
            clauses.append(NumericRange("last_seen", int(now - float(since_days) * _DAY), None))
        query = (query or "").strip()
        with self._ix.searcher() as searcher:
            if query:
                extra = [
                    "f_" + f.name for f in self.fields
                    if f.type in ("text", "keywords") and "f_" + f.name in self._ix.schema
                ]
                parser = MultifieldParser(
                    self.SEARCH_FIELDS + extra, self._ix.schema, group=OrGroup.factory(0.9)
                )
                q = parser.parse(natural_query(query))
                if expansion is not None:
                    q = expansion.expand_query(
                        q, self._ix.schema, ["summary", *self.SEARCH_FIELDS, *extra],
                        searcher=searcher)
                q = And([q, *clauses]) if clauses else q
                results = searcher.search(q, limit=max(limit * 5, 25))
                scored = []
                for hit in results:
                    stored = hit.fields()
                    snippet = _TAG_RE.sub("", hit.highlights("summary", top=2) or "").strip()
                    score = float(hit.score) * self._freshness(stored, now)
                    scored.append((score, stored, snippet))
                scored.sort(key=lambda s: s[0], reverse=True)
                return [self._to_item(st, score=sc, snippet=sn) for sc, st, sn in scored[:limit]]
            q = And(clauses) if clauses else Every()
            results = searcher.search(q, limit=limit, sortedby="last_seen", reverse=True)
            return [self._to_item(hit.fields()) for hit in results]

    def stats(self) -> dict[str, Any]:
        topics: dict[str, int] = {}
        newest = 0.0
        with self._ix.searcher() as searcher:
            n = searcher.doc_count()
            for stored in searcher.all_stored_fields():
                newest = max(newest, float(stored.get("last_seen") or 0))
                for t in (stored.get("topics") or "").split(","):
                    if t:
                        topics[t] = topics.get(t, 0) + 1
        top = sorted(topics.items(), key=lambda kv: kv[1], reverse=True)[:15]
        return {"documents": n, "last_collected": _iso(newest), "top_topics": dict(top)}
