"""Schémas par type de collection : fiches, métadonnées de documents, champs de veille, dates,
champs de recherche par le sens (déclarés), schémas par défaut."""

from __future__ import annotations

import pytest

from whoosh_memory import collection_types
from whoosh_memory.collections import CollectionError, Collections
from whoosh_memory.photo_schema import SchemaError, normalize_date, normalize_schema

BOOKS = {"fields": [
    {"name": "auteur", "type": "text", "required": True},
    {"name": "statut", "type": "choice", "values": ["à lire", "lu"]},
    {"name": "note", "type": "number"},
    {"name": "lu_le", "type": "date"},
    {"name": "themes", "type": "keywords"},
    {"name": "sens", "type": "embedding", "source": ["auteur", "themes"]},
]}


@pytest.fixture
def colls(tmp_path):
    (tmp_path / "allowed").mkdir()
    return Collections(tmp_path / "store", allowed_roots=[tmp_path / "allowed"])


def test_records_are_validated_and_filtered(colls):
    created = colls.create("lectures", description="Livres", kind="records", schema=BOOKS)
    assert created["kind"] == "records" and len(created["fields"]) == 6
    colls.add("lectures", title="Dune", content="Space opera", path="dune",
              fields={"auteur": "Frank Herbert", "statut": "Lu", "note": "4,5",
                      "lu_le": "12/03/2024", "themes": ["désert", "Politique"]})
    colls.add("lectures", title="Fondation", fields={"auteur": "Asimov", "statut": "à lire"})
    with pytest.raises(CollectionError) as err:
        colls.add("lectures", title="X", fields={"statut": "abandonné", "pages": 3})
    message = str(err.value)
    assert "hors liste" in message and "inconnu" in message and "auteur" in message
    assert "Champs attendus" in message

    hits = colls.search("", names=["lectures"], where={"statut": "lu"}, explicit=True)
    assert [h["title"] for h in hits] == ["Dune"]
    assert hits[0]["fields"]["lu_le"] == "2024-03-12" and hits[0]["fields"]["note"] == 4.5
    assert hits[0]["fields"]["themes"] == ["desert", "politique"]
    assert [h["title"] for h in colls.search("", names=["lectures"],
                                             where={"lu_le": "2024-03"})] == ["Dune"]
    assert [h["title"] for h in colls.search(
        "", names=["lectures"], where={"lu_le": {"min": "2024-01-01", "max": "2024-12-31"}})
    ] == ["Dune"]
    assert [h["title"] for h in colls.search("herbert", names=["lectures"])] == ["Dune"]
    # Même clé : la fiche est remplacée.
    colls.add("lectures", title="Dune", path="dune", fields={"auteur": "F. Herbert"})
    assert colls.summary("lectures")["documents"] == 2
    assert "semantic_search" in colls.summary("lectures")
    with pytest.raises(CollectionError, match="sens"):
        colls.search("", names=["lectures"], where={"sens": "x"})
    with pytest.raises(CollectionError, match="dossier source"):
        colls.update("lectures", add_paths=["/tmp"])


def test_document_fields_come_from_metadata(colls, tmp_path):
    docs = tmp_path / "allowed" / "docs"
    docs.mkdir()
    (docs / "a.md").write_text("---\nauteur: David\ndate: 2026-11-02\ntags: [erp, Docker]\n"
                               "---\n# Note\nMigration ERP.\n", encoding="utf-8")
    (docs / "b.md").write_text("Sans métadonnées, migration aussi.\n", encoding="utf-8")
    colls.create("docs", description="d", paths=[str(docs)],
                 schema=collection_types.default_schema("files", "fr"))
    stats = colls.scan("docs")
    assert stats["indexed"] == 2 and stats["with_metadata"] == 1
    hit = colls.search("", names=["docs"], where={"auteur": "david"})[0]
    assert hit["fields"] == {"auteur": "David", "date_document": "2026-11-02",
                             "mots_cles": ["erp", "docker"]}
    assert len(colls.search("migration", names=["docs"])) == 2

    # Champ ajouté : colonne créée, métadonnées relues au passage suivant.
    colls.update("docs", schema={"fields": [
        *collection_types.default_schema("files", "fr")["fields"],
        {"name": "langue", "type": "text"}]})
    (docs / "a.md").write_text((docs / "a.md").read_text(encoding="utf-8").replace(
        "auteur: David", "auteur: David\nlang: fr"), encoding="utf-8")
    assert colls.scan("docs")["indexed"] == 2
    assert colls.search("", names=["docs"], where={"langue": "fr"})[0]["path"].endswith("a.md")


def test_veille_extra_fields(colls):
    colls.create("veille", description="IA", kind="veille",
                 schema=collection_types.default_schema("veille", "fr"))
    veille = colls.veille("veille")
    veille.add(url="https://ex.com/a", title="A", summary="Agent IA",
               fields={"type_source": "Article", "pertinence": "haute"})
    veille.add(url="https://ex.com/a?utm_source=x", title="A", summary="Agent IA revu",
               fields={"pertinence": "moyenne"})
    with pytest.raises(SchemaError, match="hors liste"):
        veille.add(url="https://ex.com/b", title="B", summary="s",
                   fields={"pertinence": "énorme"})
    item = colls.search("agent", names=["veille"], where={"pertinence": "moyenne"})[0]
    assert item["fields"]["type_source"] == "article"  # gardé quand la source est revue
    assert item["seen_count"] == 2

    # Ajout d'un champ à une veille existante : sans réindexer.
    colls.update("veille", schema={"fields": [
        *collection_types.default_schema("veille", "fr")["fields"],
        {"name": "lu", "type": "choice", "values": ["oui", "non"]}]})
    colls.veille("veille").add(url="https://ex.com/c", title="C", summary="s",
                               fields={"lu": "oui"})
    assert colls.search("", names=["veille"], where={"lu": "oui"})[0]["title"] == "C"


def test_schema_rules():
    with pytest.raises(SchemaError, match="source"):
        normalize_schema({"e": {"type": "embedding"}})
    with pytest.raises(SchemaError, match="source inconnue"):
        normalize_schema({"e": {"type": "embedding", "source": ["absent"]}})
    with pytest.raises(SchemaError, match="réservé"):
        normalize_schema({"url": "x"}, reserved=collection_types.reserved_names("veille"))
    assert normalize_schema({}, allow_empty=True) == []
    assert normalize_schema({"quand": "2026-01-01"})[0].type == "date"
    assert normalize_date("D:20240131120000") == "2024-01-31"
    assert normalize_date("bientôt") == ""


def test_types_describe_every_kind():
    kinds = {t["kind"]: t for t in collection_types.types("en")}
    assert set(kinds) == set(collection_types.KINDS)
    assert kinds["records"]["filled_by"] == "agent"
    assert any(f["name"] == "url" for f in kinds["veille"]["base_fields"])
    for kind, info in kinds.items():  # chaque schéma par défaut est valide pour son type
        normalize_schema(info["default_schema"], reserved=collection_types.reserved_names(kind))


# -- outils de l'agent ---------------------------------------------------------------


def test_agent_tools_for_records(tmp_path):
    import json

    from whoosh_memory.provider import WhooshMemoryProvider

    cron = WhooshMemoryProvider()
    cron.initialize("c", hermes_home=str(tmp_path), platform="cron", agent_context="cron")

    def call(tool, **args):
        return json.loads(cron.handle_tool_call(tool, args))

    kinds = {t["kind"] for t in call("whoosh_collections", action="types")["types"]}
    assert "records" in kinds
    created = call("whoosh_collections", action="create", name="lectures", kind="records",
                   description="Livres", schema=BOOKS)
    assert created["kind"] == "records"
    refused = call("whoosh_collection_add", collection="lectures", title="X",
                   fields={"statut": "jamais"})
    assert "hors liste" in refused["error"] and "auteur" in refused["error"]
    added = call("whoosh_collection_add", collection="lectures", title="Dune",
                 fields={"auteur": "Herbert", "statut": "lu"})
    assert added["fields"]["statut"] == "lu"
    hits = call("whoosh_collection_search", collections=["lectures"], where={"statut": "lu"})
    assert hits["results"][0]["fields"]["auteur"] == "Herbert"
    listed = call("whoosh_collections", action="list")["collections"][0]
    assert listed["fields"][0]["name"] == "auteur"
    assert "records: add with whoosh_collection_add" in cron.system_prompt_block()
    cron.shutdown()


def test_answer_without_any_expected_field_does_not_loop():
    """Un objet JSON sans aucun des champs attendus (noms dans une autre langue, réponse d'un
    modèle hors sujet) ne doit pas boucler : texte libre, ou erreur listant les champs."""
    from whoosh_memory.photo_schema import validate_values, validate_record

    fields = normalize_schema({"fields": [{"name": "author", "type": "text"},
                                          {"name": "status", "type": "choice",
                                           "values": ["read", "to read"]}]})
    values, errors = validate_values({"foo": "bar"}, fields)
    assert values["author"] == '{"foo": "bar"}' and errors
    with pytest.raises(SchemaError, match="inconnu"):
        validate_record({"auteur": "Herbert", "statut": "lu"}, fields)
