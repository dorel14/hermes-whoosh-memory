"""Collections : création, sécurité des chemins, scan incrémental, notes, recherche."""

from __future__ import annotations

import os
import time

import pytest

from whoosh_memory.collections import CollectionError, Collections


@pytest.fixture
def tree(tmp_path):
    docs = tmp_path / "allowed" / "acme"
    (docs / "contrats").mkdir(parents=True)
    (docs / "archives").mkdir()
    (docs / "contrats" / "cgv.md").write_text(
        "# CGV ACME\n\nLes pénalités de retard sont de 3 fois le taux légal.\n", encoding="utf-8"
    )
    (docs / "procedure.txt").write_text("Procédure de livraison : quai 4.", encoding="utf-8")
    (docs / "archives" / "vieux.md").write_text("Ancien contrat pénalités 2019", encoding="utf-8")
    (docs / ".env").write_text("API_KEY=secret", encoding="utf-8")
    (docs / "auth.json").write_text('{"token": "secret"}', encoding="utf-8")
    (docs / "photo.jpg").write_bytes(b"\xff\xd8")
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.md").write_text("hors racine pénalités", encoding="utf-8")
    return tmp_path


@pytest.fixture
def colls(tree):
    return Collections(tree / "store", allowed_roots=[tree / "allowed"])


def test_create_validates_name_description_and_paths(colls, tree):
    with pytest.raises(CollectionError, match="nom invalide"):
        colls.create("A B", description="x")
    with pytest.raises(CollectionError, match="réservé"):
        colls.create("skills", description="x")
    with pytest.raises(CollectionError, match="description"):
        colls.create("acme", description=" ")
    with pytest.raises(CollectionError, match="hors des racines"):
        colls.create("acme", description="d", paths=[str(tree / "outside")])
    with pytest.raises(CollectionError, match="introuvable"):
        colls.create("acme", description="d", paths=[str(tree / "allowed" / "absent")])
    created = colls.create("acme", description="Docs ACME", paths=[str(tree / "allowed" / "acme")])
    assert created["sources"] == [os.path.realpath(tree / "allowed" / "acme")]
    with pytest.raises(CollectionError, match="existe déjà"):
        colls.create("acme", description="Docs ACME")


def test_symlink_escaping_the_root_is_refused(colls, tree):
    link = tree / "allowed" / "lien"
    link.symlink_to(tree / "outside")
    with pytest.raises(CollectionError, match="hors des racines"):
        colls.create("lien", description="d", paths=[str(link)])
    (tree / "allowed" / "acme" / "fuite.md").symlink_to(tree / "outside" / "secret.md")
    colls.create("acme", description="d", paths=[str(tree / "allowed" / "acme")])
    colls.scan("acme")
    assert colls.search("hors racine", names=["acme"]) == []


def test_scan_skips_sensitive_binary_and_excluded(colls, tree):
    colls.create("acme", description="d", paths=[str(tree / "allowed" / "acme")],
                 exclude=["archives/*"])
    stats = colls.scan("acme")
    assert stats["indexed"] == 2 and stats["errors"] == 0
    titles = {h["title"] for h in colls.search("pénalités livraison", names=["acme"], limit=10)}
    assert titles == {"cgv.md", "procedure.txt"}
    assert colls.search("secret API_KEY token", names=["acme"]) == []


def test_extension_filter(colls, tree):
    colls.create("acme", description="d", paths=[str(tree / "allowed" / "acme")],
                 extensions=["md"])
    colls.scan("acme")
    titles = {h["title"] for h in colls.search("pénalités livraison", names=["acme"], limit=10)}
    assert titles == {"cgv.md", "vieux.md"}


def test_incremental_scan(colls, tree):
    root = tree / "allowed" / "acme"
    colls.create("acme", description="d", paths=[str(root)])
    assert colls.scan("acme")["indexed"] == 3
    assert colls.scan("acme")["indexed"] == 0
    proc = root / "procedure.txt"
    proc.write_text("Procédure de livraison : quai 7.", encoding="utf-8")
    os.utime(proc, ns=(time.time_ns(), time.time_ns() + 10**9))
    (root / "archives" / "vieux.md").unlink()
    stats = colls.scan("acme")
    assert stats["indexed"] == 1 and stats["removed"] == 1
    hit = colls.search("quai", names=["acme"])[0]
    assert "quai 7" in hit["snippet"]
    assert colls.summary("acme")["last_scan"]["indexed"] == 1


def test_notes_are_upserted_by_path_and_tagged(colls):
    colls.create("synth", description="Synthèses produites par l'agent")
    colls.add("synth", title="Bilan ACME", content="Le client ACME paie à 60 jours.",
              tags=["acme", "finance"], path="bilan-acme")
    colls.add("synth", title="Bilan ACME", content="Le client ACME paie à 45 jours.",
              tags=["acme"], path="bilan-acme")
    hits = colls.search("paie jours", names=["synth"], tags=["acme"])
    assert len(hits) == 1 and "45" in hits[0]["snippet"] and hits[0]["kind"] == "note"
    assert colls.search("paie", names=["synth"], tags=["autre"]) == []
    with pytest.raises(CollectionError):
        colls.add("inconnue", title="t", content="c")


def test_update_and_drop(colls, tree):
    colls.create("acme", description="d")
    updated = colls.update("acme", add_paths=[str(tree / "allowed" / "acme")], recall=True,
                           private=True, description="Docs ACME v2")
    assert updated["recall"] and updated["private"] and updated["description"] == "Docs ACME v2"
    assert colls.update("acme", remove_paths=[str(tree / "allowed" / "acme")])["sources"] == []
    colls.scan("acme")
    assert colls.drop("acme") == {"dropped": "acme"}
    assert colls.names() == [] and not (tree / "store" / "acme").exists()


def test_search_across_collections(colls, tree):
    colls.create("acme", description="d", paths=[str(tree / "allowed" / "acme")])
    colls.scan("acme")
    colls.create("synth", description="s")
    colls.add("synth", title="Pénalités", content="Rappel : pénalités négociées à la baisse.")
    found = {h["collection"] for h in colls.search("pénalités", names=["acme", "synth"], limit=10)}
    assert found == {"acme", "synth"}


def test_unreadable_registry_is_an_error_not_empty(tmp_path):
    """Après une copie entre machines, un registre abîmé ne doit pas passer pour vide
    (la création suivante l'écraserait)."""
    import pytest

    from whoosh_memory.collections import CollectionError, Collections

    base = tmp_path / "collections"
    colls = Collections(base, allowed_roots=[tmp_path])
    assert colls.names() == []  # pas encore de registre
    (base / "registry.json").write_text("{abîmé", encoding="utf-8")
    with pytest.raises(CollectionError, match="abîmé"):
        colls.names()
    with pytest.raises(CollectionError):
        colls.create("docs", description="d", kind="files")
    assert (base / "registry.json").read_text(encoding="utf-8") == "{abîmé"
