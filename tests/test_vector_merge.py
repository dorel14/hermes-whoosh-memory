"""whoosh-ng #657 (corrigé en 8.0.1) : documents avec et sans vecteur dans un même index."""

from __future__ import annotations

import pytest

pytest.importorskip("whoosh_modern")


def test_mixed_documents_with_and_without_vector_merge(tmp_path):
    # Des segments mêlant les deux sortes de documents se fusionnent sans erreur : le plugin
    # n'écrit plus de vecteur nul lui-même (ancien contournement, repère VECTORS_ON).
    from whoosh_memory import search

    index = search._Index(tmp_path / "ix", dimension=4)
    for i in range(40):  # un commit par document : whoosh fusionne les segments en route
        emb = [1.0, 0.0, 0.0, 0.0] if i % 2 else None
        index.add(f"d{i}", "p", "t", f"texte {i}", embedding=emb, doc_type="note",
                  emb_model="m" if emb else "")
    assert len(index.missing_vectors("m", 100)) == 20
    assert not (tmp_path / "ix" / "VECTORS_ON").exists()
