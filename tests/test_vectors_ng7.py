"""Index de mémoire avec vecteurs sous whoosh-ng 7 : champ ``VECTOR(normalized=True)``,
vecteurs normalisés à l'écriture et à la recherche, index rouvrable (whoosh-ng ≥ 7.1 :
dorel14/whoosh-ng#572 corrigé, plus de correctif local)."""

from __future__ import annotations

import math

import pytest

from whoosh_memory import search

pytestmark = pytest.mark.skipif(not search._VECTOR_AVAILABLE,
                                reason="whoosh_modern ou numpy indisponible")


def test_vector_index_reopens_and_searches(tmp_path):
    d = tmp_path / "index"
    ix = search._Index(d, dimension=3)
    ix.add("a", "p", "t", "chat", embedding=[3.0, 0.0, 0.0])  # non normalisé à l'entrée
    ix.add("b", "p", "t", "chien", embedding=[0.0, 2.0, 0.0])
    reopened = search._Index(d, dimension=3)
    assert reopened._whoosh is not None  # pas de repli BM25 pur
    assert reopened._whoosh.schema["embedding"].normalized is True
    hits = reopened.search_vector([0.0, 5.0, 0.1], top_k=2)
    assert hits[0]["doc_id"] == "b"
    assert math.isclose(hits[0]["score"], 5.0 / math.hypot(5.0, 0.1), rel_tol=1e-4)
    with reopened._whoosh.searcher() as s:
        stored = [s.stored_fields(n)["doc_id"] for n in range(s.doc_count())]
    assert sorted(stored) == ["a", "b"]
