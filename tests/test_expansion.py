"""Expansion de requête par synonymes (SPEC v0.17, phase B)."""

from __future__ import annotations

import json

import pytest

from whoosh_memory import expansion
from whoosh_memory.collections import CollectionError, Collections, parse_synonyms
from whoosh_memory.search import _Index, whoosh_search

pytestmark = pytest.mark.skipif(not expansion.available(), reason="whoosh_modern absent")


def _memory(tmp_path, docs):
    ix = _Index(tmp_path / "idx")
    for doc_id, text in docs.items():
        ix.add(doc_id, doc_id, doc_id, text)
    ix.finish()
    return tmp_path / "idx"


def test_multiword_key_finds_synonym_only_document(tmp_path):
    idx = _memory(tmp_path, {"a": "elle a les cheveux bruns et courts", "b": "un chat noir"})
    plain = whoosh_search(idx, "cheveux foncés", top_k=5)
    exp = expansion.Expansion({"cheveux foncés": ["noirs", "bruns"]})
    hits = whoosh_search(idx, "cheveux foncés", top_k=5, expansion=exp)
    assert [h.doc_id for h in hits][0] == "a"
    assert {t["original"] for t in exp.added} == {"cheveux foncés"}
    assert [h.doc_id for h in plain] in ([], ["a"])


def test_synonym_only_document_found(tmp_path):
    idx = _memory(tmp_path, {"a": "rendez-vous chez le toubib mardi", "b": "garage pour l'auto"})
    assert whoosh_search(idx, "médecin", top_k=5) == []
    exp = expansion.Expansion({"médecin": ["docteur", "toubib"]})
    assert [h.doc_id for h in whoosh_search(idx, "médecin", top_k=5, expansion=exp)] == ["a"]


def test_original_term_ranks_above_synonym(tmp_path):
    idx = _memory(tmp_path, {"syn": "la voiture de Paul", "orig": "l'auto de Paul"})
    exp = expansion.Expansion({"auto": ["voiture"]})
    hits = whoosh_search(idx, "auto", top_k=5, expansion=exp)
    assert [h.doc_id for h in hits] == ["orig", "syn"]


def test_off_gives_plain_results(tmp_path):
    idx = _memory(tmp_path, {"a": "voiture rouge", "b": "auto bleue"})
    plain = whoosh_search(idx, "voiture", top_k=5)
    exp = expansion.Expansion({"voiture": ["auto"]}, mode="off")
    assert [(h.doc_id, h.score) for h in whoosh_search(idx, "voiture", top_k=5, expansion=exp)] \
        == [(h.doc_id, h.score) for h in plain]
    assert exp.added == []


def test_profile_dictionary_overrides_builtin(tmp_path):
    (tmp_path / "whoosh-memory").mkdir()
    (tmp_path / "whoosh-memory" / "synonyms.yaml").write_text(
        "voiture: [bagnole]\n", encoding="utf-8")
    merged = expansion.load_dictionary(tmp_path, extra={"voiture": ["caisse"]})
    assert merged["voiture"] == ["bagnole", "caisse"]
    assert "médecin" in merged  # fourni
    assert "robe" not in merged and "robe" in expansion.load_dictionary(tmp_path, bridge="fr-en")


def test_parse_synonyms_text():
    assert parse_synonyms("# commentaire\ncheveux foncés: noirs, bruns\n\n") == {
        "cheveux foncés": ["noirs", "bruns"]}
    with pytest.raises(CollectionError):
        parse_synonyms("pas de deux-points")


def describe(path, fields):
    captions = {"img1": "a woman in a red dress on the beach", "img2": "a man in a blue shirt"}
    for key, caption in captions.items():
        if key in path:
            return json.dumps({"description": caption}), "fake"
    raise RuntimeError("?")


def test_photo_bridge_fr_en(tmp_path):
    root = tmp_path / "allowed" / "photos"
    root.mkdir(parents=True)
    for key in ("img1", "img2"):
        (root / f"{key}.jpg").write_bytes(b"\xff\xd8" + key.encode() * 30)
    colls = Collections(tmp_path / "home" / "whoosh-memory" / "collections",
                        allowed_roots=[tmp_path / "allowed"])
    colls.create("vacances", description="Photos", paths=[str(root)], kind="photos",
                 schema={"fields": [{"name": "description", "type": "text"}]},
                 query_bridge="fr-en")
    colls.scan("vacances", describe=describe)
    assert colls.search("robe rouge", names=["vacances"]) == []
    added: list = []
    hits = colls.search("robe rouge", names=["vacances"], expansion_mode="synonyms",
                        expanded=added)
    assert [h["filename"] for h in hits][0] == "img1.jpg"
    assert {"dress", "red"} <= {t["term"] for t in added}
    with pytest.raises(CollectionError):
        colls.update("vacances", query_bridge="xx-yy")
    colls.update("vacances", query_bridge="", synonyms="plage: beach, seaside")
    entry = colls.get("vacances")
    assert "query_bridge" not in entry and entry["synonyms"] == {"plage": ["beach", "seaside"]}


def test_prf_respects_filters(tmp_path):
    idx = _memory(tmp_path, {"a": "projet secret zanzibar", "b": "autre chose"})
    open_exp = expansion.Expansion({}, mode="synonyms+prf")
    whoosh_search(idx, "projet", top_k=5, expansion=open_exp)
    assert "zanzibar" in {t["term"] for t in open_exp.added}  # témoin : le PRF agit
    exp = expansion.Expansion({}, mode="synonyms+prf")
    whoosh_search(idx, "projet", top_k=5, filters={"eq": {"user_id": "autre"}}, expansion=exp)
    assert all(t["term"] != "zanzibar" for t in exp.added)


def test_question_mark_is_not_a_wildcard(tmp_path):
    idx = _memory(tmp_path, {"a": "le serveur proxmox de la maison", "b": "autre chose"})
    assert [h.doc_id for h in whoosh_search(idx, "c'est quoi proxmox?", top_k=5)] == ["a"]
def test_multiword_synonym_is_a_phrase(tmp_path):
    idx = _memory(tmp_path, {"a": "une copie de secours du NAS", "b": "recette de crêpes",
                             "c": "rien à voir"})
    exp = expansion.Expansion({"sauvegarde": ["copie de secours"]})
    hits = whoosh_search(idx, "sauvegarde", top_k=5, expansion=exp)
    assert [h.doc_id for h in hits] == ["a"]  # pas « recette de crêpes » par le mot « de »
    assert [t["term"] for t in exp.added] == ["copie de secours"]
