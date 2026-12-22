"""Aperçu des collections : contenu réel de l'index, écarts avec le schéma, échecs."""

from __future__ import annotations

import json

import pytest

from whoosh_memory.collections import CollectionError, Collections
from whoosh_memory.photo_schema import normalize_schema, record_problems

SCHEMA = {"fields": [
    {"name": "lieu", "type": "choice", "values": ["intérieur", "extérieur", "indéterminé"],
     "required": True},
    {"name": "description", "type": "text"},
    {"name": "mots_cles", "type": "keywords"},
]}
ANSWERS = {
    "plage": {"lieu": "extérieur", "description": "plage au coucher du soleil",
              "mots_cles": ["plage", "été"]},
    "salon": {"lieu": "indéterminé", "description": "", "mots_cles": ["canapé"]},
    "neige": {"lieu": "extérieur", "description": "paysage enneigé", "mots_cles": ["hiver"]},
}


def describe(path, fields):
    for key, answer in ANSWERS.items():
        if key in path:
            return json.dumps(answer, ensure_ascii=False), "fake-vision"
    raise RuntimeError("modèle injoignable")


@pytest.fixture
def setup(tmp_path):
    root = tmp_path / "allowed" / "photos"
    root.mkdir(parents=True)
    for key in [*ANSWERS, "cassee"]:
        (root / f"{key}.jpg").write_bytes(b"\xff\xd8" + key.encode() * 40)
    colls = Collections(tmp_path / "store", allowed_roots=[tmp_path / "allowed"])
    colls.create("vacances", description="Photos de vacances", paths=[str(root)],
                 kind="photos", schema=SCHEMA)
    colls.scan("vacances", describe=describe)
    return colls, root


def test_record_problems():
    fields = normalize_schema(SCHEMA)
    probs = record_problems(fields, {"lieu": "", "description": "x", "mots_cles": []})
    assert {"field": "lieu", "issue": "required"} in probs
    assert {"field": "mots_cles", "issue": "empty"} in probs
    assert record_problems(fields, {"lieu": "Indéterminé", "description": "x",
                                    "mots_cles": ["a"]}) == [
        {"field": "lieu", "issue": "undetermined"}]


def test_photo_preview_counts_problems_and_failures(setup):
    colls, root = setup
    out = colls.preview("vacances")
    assert out["kind"] == "photos" and out["total"] == 3
    assert out["distribution"]["lieu"] == {"extérieur": 2, "indéterminé": 1}
    assert out["empty"]["description"] == 1
    assert out["with_problems"] == 1
    assert out["issues"] == {"undetermined": 1, "empty": 1}
    assert out["failure_count"] == 1 and "injoignable" in out["failures"][0]["error"]
    salon = colls.preview("vacances", problems_only=True)["items"]
    assert [i["title"] for i in salon] == ["salon.jpg"]
    only = colls.preview("vacances", field="lieu", value="extérieur")
    assert only["matched"] == 2
    empty = colls.preview("vacances", field="description", value="")
    assert [i["title"] for i in empty["items"]] == ["salon.jpg"]
    with pytest.raises(CollectionError):
        colls.preview("vacances", field="inconnu")


def test_photo_item_keeps_raw_answer_and_can_be_redescribed(setup):
    colls, root = setup
    path = str((root / "salon.jpg").resolve())
    item = colls.preview_item("vacances", path)
    assert json.loads(item["raw"])["lieu"] == "indéterminé"
    assert item["model"] == "fake-vision"
    assert colls.forget_photo("vacances", path) is True
    calls = []

    def spy(p, fields):
        calls.append(p)
        return describe(p, fields)

    colls.scan("vacances", describe=spy)
    assert path in calls


def test_failures_cleared_once_described(setup):
    colls, root = setup
    (root / "cassee.jpg").unlink()
    (root / "plage.jpg").write_bytes(b"\xff\xd8" + b"plage" * 41)  # un changement à traiter
    colls.scan("vacances", describe=describe)
    assert colls.preview("vacances")["failure_count"] == 0  # photo disparue : échec oublié


def test_file_collection_preview_groups_chunks(tmp_path):
    root = tmp_path / "allowed" / "docs"
    root.mkdir(parents=True)
    (root / "long.md").write_text("# Titre\n\n" + ("paragraphe de test. " * 400), encoding="utf-8")
    (root / "court.txt").write_text("une note courte", encoding="utf-8")
    colls = Collections(tmp_path / "store", allowed_roots=[tmp_path / "allowed"])
    colls.create("docs", description="Documents", paths=[str(root)], kind="files")
    colls.scan("docs")
    out = colls.preview("docs")
    assert out["total"] == 2
    long_item = next(i for i in out["items"] if i["path"].endswith("long.md"))
    assert long_item["chunks"] > 1
    detail = colls.preview_item("docs", long_item["path"])
    assert detail["chunks"] == long_item["chunks"] and "paragraphe" in detail["text"]
    assert colls.preview("docs", query="courte")["matched"] == 1


def test_veille_preview(tmp_path):
    colls = Collections(tmp_path / "store", allowed_roots=[tmp_path])
    colls.create("veille", description="Veille", kind="veille")
    colls.veille("veille").add(url="https://example.org/a", title="Article A",
                               summary="Résumé de l'article.", topics=["ia"])
    out = colls.preview("veille")
    assert out["total"] == 1 and out["items"][0]["title"] == "Article A"
    detail = colls.preview_item("veille", out["items"][0]["path"])
    assert detail["text"] == "Résumé de l'article."
