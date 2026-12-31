"""Vecteurs creux : champ migré, lot de calcul, troisième liste de la fusion RRF."""

from __future__ import annotations

import sys

import pytest

pytest.importorskip("whoosh_modern.sparse")

from whoosh_memory import search as S  # noqa: E402
from whoosh_memory import vectors as V  # noqa: E402
from whoosh_memory.vectors import VectorState  # noqa: E402


class FakeEmbeddings:
    key = "fake:m:4"
    dim = 4
    native_dim = 4
    available = True

    def embed_passages(self, texts):
        return [[1.0, 0.0, 0.0, 0.0] for _ in texts]


class FakeSparse:
    key = "sparse:fake"

    def __init__(self, fail=False):
        self.fail = fail

    def encode_passages(self, texts):
        if self.fail:
            raise RuntimeError("téléchargement impossible")
        # « voiture » et « auto » partagent le terme 7 : le sens que les mots ne voient pas
        return [{"7": 1.0} if ("voiture" in t or "auto" in t) else None for t in texts]


@pytest.fixture
def index(tmp_path):
    ix = S._Index(tmp_path / "idx", dimension=4)
    ix.add("a", "p", "t", "ma voiture est rouge")
    ix.add("b", "p", "t", "le chat dort")
    ix.add("c", "p", "t", "l'auto est au garage")
    yield ix
    ix.finish()


def test_fusion_adds_a_third_ranked_list():
    bm25, vector = {1: 3.0, 2: 1.0}, {2: 0.9, 3: 0.5}
    two = dict(S._fuse(bm25, vector, method="rrf", alpha=0.5, rrf_k=60))
    three = dict(S._fuse(bm25, vector, method="rrf", alpha=0.5, rrf_k=60, sparse={3: 2.0}))
    assert three[3] > two[3] and three[1] == two[1]
    weighted = S._fuse(bm25, vector, method="weighted", alpha=0.5, rrf_k=60, sparse={3: 2.0})
    assert weighted == S._fuse(bm25, vector, method="weighted", alpha=0.5, rrf_k=60)


def test_batch_computes_both_and_state_tracks_sparse_readiness(index, tmp_path):
    state = VectorState(tmp_path / "vectors.json")
    emb, sp = FakeEmbeddings(), FakeSparse()
    assert V.vectorize_batch(index, emb, state, sp) is False  # tout calculé d'un lot
    assert state.ready_for(emb.key) and state.sparse_ready_for(sp.key)
    # « chat » n'a aucun terme creux : marqué quand même, sinon il reviendrait à chaque lot
    assert index.vector_progress(emb.key, sp.key) == (3, 3)
    assert index.missing_vectors(emb.key, 10, sp.key) == []


def test_third_list_finds_a_document_the_words_miss(index, tmp_path):
    state = VectorState(tmp_path / "vectors.json")
    V.vectorize_batch(index, FakeEmbeddings(), state, FakeSparse())
    rows = index.search_hybrid("voiture", [0.0, 1.0, 0.0, 0.0], 3, method="rrf",
                               sparse_vector={"7": 1.0})
    assert [r["doc_id"] for r in rows][:2] == ["a", "c"]  # « auto » (c) remonte sans le mot
    without = index.search_hybrid("voiture", [0.0, 1.0, 0.0, 0.0], 3, method="rrf")
    assert [r["doc_id"] for r in without][:1] == ["a"] and "c" not in [
        r["doc_id"] for r in without][:2]


def test_failing_sparse_model_keeps_dense_and_never_loops(index, tmp_path):
    state = VectorState(tmp_path / "vectors.json")
    emb = FakeEmbeddings()
    assert V.vectorize_batch(index, emb, state, FakeSparse(fail=True)) is False
    snapshot = state.snapshot()
    assert "modèle creux" in snapshot["error"] and not state.sparse_ready_for("sparse:fake")
    assert index.vector_progress(emb.key)[0] == 3  # denses écrits
    # sans le modèle creux, tout passe comme avant
    assert V.vectorize_batch(index, emb, state, None) is False and state.ready_for(emb.key)


def test_dense_only_rewrite_drops_the_sparse_marker(index, tmp_path):
    state = VectorState(tmp_path / "vectors.json")
    emb, sp = FakeEmbeddings(), FakeSparse()
    V.vectorize_batch(index, emb, state, sp)
    index.set_vectors({"a": [1.0, 0, 0, 0]}, emb.key)  # réécriture sans creux : termes perdus
    assert [d["doc_id"] for d in index.missing_vectors(emb.key, 10, sp.key)] == ["a"]


def test_provider_uses_the_third_list_only_when_all_documents_have_it(tmp_path, plugin):
    pytest.importorskip("agent.memory_provider")
    sparse_mod = sys.modules[plugin.WhooshMemoryProvider.__module__.rsplit(".", 1)[0] + ".sparse"]

    (tmp_path / "whoosh-memory").mkdir()
    (tmp_path / "whoosh-memory" / "config.json").write_text(
        '{"sparse_model": "fake-sparse"}')
    sparse_mod._MODELS["fake-sparse"] = sparse_mod.SparseModel("fake-sparse", object())
    try:
        p = plugin.WhooshMemoryProvider()
        p.initialize("s1", hermes_home=str(tmp_path), platform="cli")
        p._embeddings = FakeEmbeddings()
        p._config["sparse_model"] = "fake-sparse"
        p._config["hybrid_method"] = "rrf"
        p._vectors.update(key=FakeEmbeddings.key, ready=True)
        assert p._hybrid_kwargs()["mode"] == "hybrid"
        assert "sparse" not in p._hybrid_kwargs()  # creux pas encore calculés
        p._vectors.update(sparse_key="sparse:fake-sparse", sparse_ready=True)
        assert p._hybrid_kwargs()["sparse"].key == "sparse:fake-sparse"
        p._config["hybrid_method"] = "weighted"
        assert "sparse" not in p._hybrid_kwargs()  # pondéré : deux listes
        p.shutdown()
    finally:
        sparse_mod._MODELS.pop("fake-sparse", None)
