"""Part de la question couverte par un résultat (seuil du rappel automatique)."""

from __future__ import annotations

import pytest

pytest.importorskip("whoosh")

from whoosh_memory.search import stopwords, whoosh_search  # noqa: E402
from whoosh_memory.tools import whoosh_add  # noqa: E402


def test_coverage_weighs_rare_words_and_ignores_stopwords(tmp_path):
    index = str(tmp_path / "ix")
    whoosh_add(index, id="a", path="a", title="",
               content="Les cartes de stationnement coûtent 30 $.")
    for i in range(20):
        whoosh_add(index, id=f"n{i}", path=f"n{i}", title="",
                   content=f"Le portail {i} suit les registres de la cour sud.")
    hits = whoosh_search(index, "prix de la carte de stationnement", top_k=3, coverage=True)
    assert hits[0].doc_id == "a" and 0 < hits[0].coverage < 1
    weak = whoosh_search(index, "quelle est la capitale de l'hémisphère sud", top_k=3,
                         coverage=True)
    assert weak and all(h.coverage < 0.3 for h in weak)
    assert whoosh_search(index, "stationnement", top_k=1)[0].coverage is None  # sur demande


def test_stopwords_cover_both_languages_and_question_words():
    words = stopwords()
    assert {"est", "la", "the", "quelle", "how"} <= words


def test_english_variations_find_plural_and_conjugation(tmp_path):
    index = str(tmp_path / "ix")
    whoosh_add(index, id="a", path="a", title="",
               content="Refunds are processed within ten days.")
    for i in range(10):
        whoosh_add(index, id=f"n{i}", path=f"n{i}", title="", content=f"Unrelated note {i}.")
    assert not whoosh_search(index, "processing", top_k=3)
    hits = whoosh_search(index, "refund processing", top_k=3, coverage=True, variations=True)
    # « processing » trouve « processed » et compte pour la part couverte.
    assert hits[0].doc_id == "a" and hits[0].coverage >= 0.5
