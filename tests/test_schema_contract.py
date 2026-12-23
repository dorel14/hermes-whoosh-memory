"""Contrat de schéma des fiches remplies par un modèle (SPEC v0.17, phase E)."""

from __future__ import annotations

import json

import pytest

from whoosh_memory.collections import Collections
from whoosh_memory.photo_schema import (
    SchemaError,
    field_specs,
    normalize_schema,
    validate_photo,
    validate_record,
)

SCHEMA = {"fields": [
    {"name": "cheveux", "type": "choice", "values": ["brun", "blond", "indéterminé"]},
    {"name": "lieu", "type": "choice", "values": ["intérieur", "extérieur"], "required": True},
    {"name": "description", "type": "text"},
]}


def test_field_specs_from_schema():
    specs = field_specs(normalize_schema(SCHEMA))
    assert specs["cheveux"].on_error == "default" and specs["cheveux"].default == "indéterminé"
    assert specs["lieu"].on_error == "null" and specs["lieu"].required


def test_unknown_choice_becomes_undetermined_and_is_recorded():
    fields = normalize_schema(SCHEMA)
    result = validate_photo({"cheveux": "dark", "lieu": "Extérieur", "description": "x"}, fields)
    assert result.values["cheveux"] == "indéterminé" and result.values["lieu"] == "extérieur"
    assert result.corrections == [{"field": "cheveux", "value": "dark"}] and not result.missing


def test_agent_records_stay_strict():
    fields = normalize_schema(SCHEMA)
    with pytest.raises(SchemaError, match="hors liste"):
        validate_record({"cheveux": "dark", "lieu": "intérieur"}, fields)
    with pytest.raises(SchemaError, match="obligatoire"):
        validate_record({"cheveux": "brun"}, fields)
    assert validate_record({"cheveux": "Brun", "lieu": "intérieur"}, fields)["cheveux"] == "brun"


ANSWERS = {
    "ok": {"cheveux": "brun", "lieu": "intérieur", "description": "salon"},
    "dark": {"cheveux": "dark", "lieu": "extérieur", "description": "plage"},
    "noreq": {"cheveux": "blond", "description": "lieu inconnu"},
}


@pytest.fixture
def setup(tmp_path):
    root = tmp_path / "allowed" / "photos"
    root.mkdir(parents=True)
    for key in ANSWERS:
        (root / f"{key}.jpg").write_bytes(b"\xff\xd8" + key.encode() * 30)
    colls = Collections(tmp_path / "store", allowed_roots=[tmp_path / "allowed"])
    colls.create("vacances", description="Photos", paths=[str(root)], kind="photos",
                 schema=SCHEMA)
    calls: list[str] = []

    def describe(path, fields):
        calls.append(path)
        key = next(k for k in ANSWERS if f"/{k}.jpg" in path)
        return json.dumps(ANSWERS[key], ensure_ascii=False), "fake"
    return colls, root, describe, calls


def test_photo_without_required_field_is_retried_then_rejected(setup):
    colls, root, describe, calls = setup
    stats = colls.scan("vacances", describe=describe)
    assert stats["indexed"] == 2 and stats["corrected"] == 1
    noreq = str((root / "noreq.jpg").resolve())
    assert colls.search("lieu inconnu", names=["vacances"]) == []  # jamais indexée
    for _ in range(2):
        colls.scan("vacances", describe=describe)
    assert calls.count(noreq) == 3
    colls.scan("vacances", describe=describe)
    assert calls.count(noreq) == 3  # écartée après 3 essais : plus de nouvel appel
    q = colls.preview("vacances")["quality"]
    assert (q["valid"], q["corrected"], q["rejected"]) == (1, 1, 1)
    assert q["unknown_values"] == {"cheveux": {"dark": 1}}
    assert colls.forget_photo("vacances", noreq)  # « Redécrire » : nouvel essai
    colls.scan("vacances", describe=describe)
    assert calls.count(noreq) == 4


def test_schema_change_is_reported_as_drift(setup):
    colls, root, describe, calls = setup
    colls.scan("vacances", describe=describe)
    colls.update("vacances", prompt="Décris sobrement.")
    q = colls.preview("vacances")["quality"]
    assert q["drift"] == 2 and q["valid"] == 0


def test_sensitive_rule():
    from whoosh_memory.photo_schema import is_sensitive, parse_sensitive_rule

    rule = parse_sensitive_rule("niveau: NSFW, sensuel; mots_cles: adulte")
    assert rule == {"niveau": {"nsfw", "sensuel"}, "mots_cles": {"adulte"}}
    assert is_sensitive({"niveau": "nsfw"}, rule)
    assert is_sensitive({"niveau": "commun", "mots_cles": ["plage", "Adulte"]}, rule)
    assert not is_sensitive({"niveau": "commun", "mots_cles": ["plage"]}, rule)
    assert not is_sensitive({}, parse_sensitive_rule(""))
