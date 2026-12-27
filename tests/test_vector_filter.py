"""Recherche par le sens filtrée : le filtre s'applique avant le choix des plus proches voisins."""

from __future__ import annotations

import pytest

pytest.importorskip("whoosh_modern")


@pytest.fixture
def index(tmp_path):
    from whoosh_memory import search

    ix = search._Index(tmp_path / "ix", dimension=4)
    for i in range(150):  # souvenirs d'une autre conversation, tout près de la question
        ix.add(f"pub{i}", "p", "t", "autre chose", embedding=[1.0, 0.0, 0.0, 0.0],
               doc_type="note", emb_model="m")
    for i in range(3):  # souvenirs de la conversation, plus loin
        ix.add(f"priv{i}", "p", "t", "autre chose", embedding=[0.2, 1.0, 0.0, 0.0],
               doc_type="turn", emb_model="m")
    return ix


def test_filtered_vector_search_returns_the_allowed_documents(index):
    rows = index.search_vector([1.0, 0.0, 0.0, 0.0], 5, filters={"eq": {"type": "turn"}})
    assert sorted(r["doc_id"] for r in rows) == ["priv0", "priv1", "priv2"]


def test_filtered_hybrid_search_returns_the_allowed_documents(index):
    rows = index.search_hybrid("introuvable", [1.0, 0.0, 0.0, 0.0], 5, method="rrf",
                               filters={"eq": {"type": "turn"}})
    assert sorted(r["doc_id"] for r in rows) == ["priv0", "priv1", "priv2"]


def test_vector_cache_follows_commits(index):
    query = [0.2, 1.0, 0.0, 0.0]
    turns = {"eq": {"type": "turn"}}
    assert len(index.search_vector(query, 5, filters=turns)) == 3
    index.delete("priv0")
    index.add("priv3", "p", "t", "autre chose", embedding=query, doc_type="turn", emb_model="m")
    rows = index.search_vector(query, 5, filters=turns)
    assert sorted(r["doc_id"] for r in rows) == ["priv1", "priv2", "priv3"]
    assert rows[0]["doc_id"] == "priv3"
