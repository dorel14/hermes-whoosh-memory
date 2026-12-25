"""Expansion de requête par synonymes (SPEC v0.17, phase B).

Une requête est complétée par les synonymes des mots qu'elle contient, avec un poids plus faible
que les mots d'origine. Les synonymes viennent de dictionnaires simples ``{mot: [synonymes]}`` :

- fournis avec le plugin (``data/synonyms/fr.yaml``, ``en.yaml`` ; ``fr-en.yaml`` pour le pont
  français → anglais des légendes de photos) ;
- du profil (``<profil>/whoosh-memory/synonyms.yaml``), qui complète ou remplace une entrée
  fournie, pour tous les index du profil ;
- de la collection (clé ``synonyms`` de sa configuration), qui complète ceux du profil.

Une clé de plusieurs mots (« cheveux foncés ») ne s'applique que si tous ses mots sont dans la
requête. Les dictionnaires sont **à sens unique**, comme ils sont écrits. Les mots sont passés par
l'analyseur du champ cherché (casse, accents, racines), pour correspondre aux termes indexés.

Les termes viennent de ``whoosh_modern.query_expansion`` (``ExpandedTerm``,
``PseudoRelevanceFeedbackExpander``, ``MultiSourceExpander``) ; sans ``whoosh_modern``, l'expansion
est désactivée et la recherche reste celle de la v0.16. Le retour d'information (PRF) n'est jamais
appliqué au rappel automatique, et cherche avec les mêmes filtres de visibilité que la requête :
un document caché ne peut pas fournir de terme.
"""

from __future__ import annotations

import hashlib
import json
import logging
import threading
from pathlib import Path
from typing import Any, Iterable, Optional, Sequence

logger = logging.getLogger(__name__)

__all__ = [
    "MODES",
    "Expansion",
    "available",
    "load_dictionary",
    "builtin_dictionary",
    "profile_dictionary_path",
]

#: Réglage ``query_expansion``.
MODES = ("off", "synonyms", "synonyms+prf")
#: Poids d'un synonyme (le mot d'origine pèse 1).
DEFAULT_WEIGHT = 0.5
#: Ponts entre langues proposés aux collections de photos (``query_bridge``).
BRIDGES = ("fr-en",)

_DATA = Path(__file__).resolve().parent / "data" / "synonyms"
_lock = threading.Lock()
_files: dict[str, tuple[float, dict[str, list[str]]]] = {}
_compiled: dict[tuple[str, str], "_Compiled"] = {}

try:  # pragma: no branch
    from whoosh_modern.query_expansion import (
        BaseExpander,
        ExpandedTerm,
        MultiSourceExpander,
        PseudoRelevanceFeedbackExpander,
    )

    _AVAILABLE = True
except Exception:  # whoosh_modern absent ou trop ancien
    BaseExpander = object  # type: ignore[assignment,misc]
    ExpandedTerm = MultiSourceExpander = PseudoRelevanceFeedbackExpander = None  # type: ignore
    _AVAILABLE = False


def available() -> bool:
    return _AVAILABLE


# -- dictionnaires -------------------------------------------------------------


def _clean(data: Any) -> dict[str, list[str]]:
    """``{mot: [synonymes]}`` en minuscules ; une valeur seule devient une liste."""
    out: dict[str, list[str]] = {}
    if not isinstance(data, dict):
        return out
    for key, values in data.items():
        k = str(key or "").strip().lower()
        if not k:
            continue
        if isinstance(values, str):
            values = [v for v in values.split(",")]
        if not isinstance(values, (list, tuple)):
            continue
        syns = [str(v).strip().lower() for v in values if str(v or "").strip()]
        syns = [s for s in dict.fromkeys(syns) if s != k]
        if syns:
            out[k] = syns
    return out


def _read_yaml(path: Path) -> dict[str, list[str]]:
    """Fichier de synonymes, relu seulement s'il a changé ; ``{}`` s'il manque ou est invalide."""
    try:
        mtime = path.stat().st_mtime
    except OSError:
        return {}
    key = str(path)
    with _lock:
        cached = _files.get(key)
        if cached and cached[0] == mtime:
            return cached[1]
    try:
        import yaml

        data = _clean(yaml.safe_load(path.read_text(encoding="utf-8")) or {})
    except Exception as exc:
        logger.warning("whoosh-memory: synonymes illisibles (%s) : %s", path, exc)
        data = {}
    with _lock:
        _files[key] = (mtime, data)
    return data


def builtin_dictionary(name: str) -> dict[str, list[str]]:
    """Dictionaire fourni : ``fr``, ``en`` ou ``fr-en``."""
    return _read_yaml(_DATA / f"{name}.yaml")


def profile_dictionary_path(home: Path) -> Path:
    return Path(home) / "whoosh-memory" / "synonyms.yaml"


def load_dictionary(
    home: Optional[Path],
    *,
    extra: Optional[dict[str, Any]] = None,
    bridge: str = "",
    builtin: Iterable[str] = ("fr", "en"),
) -> dict[str, list[str]]:
    """Dictionnaire effectif : fournis, puis profil (remplace une entrée), puis ``extra``
    (synonymes de la collection, ajoutés à ceux de l'entrée), puis le pont de langue."""
    merged: dict[str, list[str]] = {}
    for name in builtin:
        merged.update(builtin_dictionary(name))
    if home is not None:
        merged.update(_read_yaml(profile_dictionary_path(home)))
    for k, syns in _clean(extra or {}).items():
        merged[k] = list(dict.fromkeys([*merged.get(k, []), *syns]))
    if bridge in BRIDGES:
        for k, syns in builtin_dictionary(bridge).items():
            merged[k] = list(dict.fromkeys([*merged.get(k, []), *syns]))
    return merged


def _signature(mapping: dict[str, list[str]]) -> str:
    raw = json.dumps(mapping, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha1(raw).hexdigest()


# -- expansion -----------------------------------------------------------------


def _tokens(analyzer: Any, text: str) -> tuple[str, ...]:
    try:
        return tuple(t.text for t in analyzer(text))
    except Exception:
        return tuple(text.lower().split())


class _Compiled(BaseExpander):  # type: ignore[misc,valid-type]
    """Dictionnaire passé par l'analyseur d'un champ : clés d'un mot et clés de plusieurs mots."""

    def __init__(self, mapping: dict[str, list[str]], analyzer: Any, weight: float) -> None:
        self.weight = weight
        self.single: dict[str, list[tuple[str, str]]] = {}
        self.phrases: list[tuple[tuple[str, ...], list[tuple[str, str]], str]] = []
        for key, syns in mapping.items():
            key_tokens = _tokens(analyzer, key)
            if not key_tokens:
                continue
            # Un synonyme de plusieurs mots reste une expression (« copie de secours ») : ses mots
            # seuls (« de ») ajouteraient du bruit.
            added = [(" ".join(toks), syn) for syn in syns if (toks := _tokens(analyzer, syn))]
            if len(key_tokens) == 1:
                self.single.setdefault(key_tokens[0], []).extend(added)
            else:
                self.phrases.append((key_tokens, added, key))

    def expand(self, terms: Sequence[str], *, searcher: Any = None,
               fieldname: Optional[str] = None) -> list[Any]:
        originals = set(terms)
        out: list[Any] = []
        seen: set[str] = set()

        def add(tok: str, original: str) -> None:
            if tok in originals or tok in seen:
                return
            seen.add(tok)
            out.append(ExpandedTerm(tok, self.weight, "dictionary", original))

        for key_tokens, added, key in self.phrases:
            if all(t in originals for t in key_tokens):
                for tok, _syn in added:
                    add(tok, key)
        for term in terms:
            for tok, _syn in self.single.get(term, ()):
                add(tok, term)
        return out


class _FilteredSearcher:
    """Searcher vu par le PRF : chaque recherche applique les filtres de visibilité."""

    def __init__(self, searcher: Any, filter_query: Any) -> None:
        self._searcher = searcher
        self._filter = filter_query

    def search(self, query: Any, limit: int = 10, **kwargs: Any) -> Any:
        if self._filter is not None:
            kwargs["filter"] = self._filter
        return self._searcher.search(query, limit=limit, **kwargs)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._searcher, name)


class Expansion:
    """Expansion d'une recherche. Une instance par appel : ``added`` liste les termes ajoutés.

    ``mode`` : ``off`` | ``synonyms`` | ``synonyms+prf`` ; ``allow_prf=False`` pour le rappel
    automatique (le PRF coûte une recherche de plus).
    """

    def __init__(
        self,
        mapping: dict[str, list[str]],
        *,
        mode: str = "synonyms",
        weight: float = DEFAULT_WEIGHT,
        allow_prf: bool = True,
    ) -> None:
        self.mapping = mapping
        self.mode = mode if mode in MODES else "synonyms"
        self.weight = weight
        self.prf = self.mode == "synonyms+prf" and allow_prf
        self.added: list[dict[str, Any]] = []
        self._sig = _signature(mapping) if mapping else ""

    @property
    def enabled(self) -> bool:
        return _AVAILABLE and self.mode != "off" and (bool(self.mapping) or self.prf)

    def _compiled(self, analyzer: Any) -> "_Compiled":
        key = (self._sig, f"{self.weight}:{analyzer!r}")
        with _lock:
            found = _compiled.get(key)
        if found is None:
            found = _Compiled(self.mapping, analyzer, self.weight)
            with _lock:
                if len(_compiled) > 64:
                    _compiled.clear()
                _compiled[key] = found
        return found

    def expand_query(
        self,
        query: Any,
        schema: Any,
        fieldnames: Sequence[str],
        *,
        searcher: Any = None,
        filter_query: Any = None,
    ) -> Any:
        """Requête complétée : ``Or([requête, termes ajoutés dans chaque champ])``. Les mots
        lus et l'analyseur sont ceux du premier champ de ``fieldnames`` (le texte principal)."""
        if not self.enabled:
            return query
        from whoosh.query import Or, Term

        fields = [f for f in dict.fromkeys(fieldnames) if f in schema.names()]
        if not fields:
            return query
        primary = fields[0]
        terms: list[str] = []
        for fname, text in query.iter_all_terms():
            if fname != primary:
                continue
            if isinstance(text, bytes):
                text = text.decode("utf-8", "replace")
            if text not in terms:
                terms.append(text)
        if not terms:
            return query
        try:
            expanders: list[Any] = []
            if self.mapping:
                expanders.append(self._compiled(schema[primary].analyzer))
            if self.prf and searcher is not None:
                expanders.append(PseudoRelevanceFeedbackExpander(weight=self.weight))
            expander = expanders[0] if len(expanders) == 1 else MultiSourceExpander(expanders)
            target = _FilteredSearcher(searcher, filter_query) if searcher is not None else None
            added = expander.expand(terms, searcher=target, fieldname=primary)
        except Exception as exc:  # une expansion ratée ne doit pas casser la recherche
            logger.debug("whoosh-memory: expansion ignorée : %s", exc)
            return query
        if not added:
            return query
        self.added = [
            {"term": t.term, "weight": round(float(t.weight), 3), "source": t.source,
             "original": t.original}
            for t in added
        ]
        from whoosh.query import Phrase

        def positions(field: str) -> bool:
            try:
                return bool(schema[field].supports("positions"))
            except Exception:
                return False

        # Un synonyme en plusieurs mots devient une phrase : seulement sur les champs qui
        # gardent les positions (un KEYWORD comme « tags » ferait échouer toute la requête).
        extra = [
            Phrase(f, t.term.split(), boost=t.weight) if " " in t.term
            else Term(f, t.term, boost=t.weight)
            for t in added for f in fields
            if " " not in t.term or positions(f)
        ]
        return Or([query, *extra])
