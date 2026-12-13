"""Modèles de schéma : galerie fournie, modèles enregistrés partagés entre profils, outils."""

from __future__ import annotations

import json
import sys
import types

import pytest

from whoosh_memory import collection_types
from whoosh_memory.photo_schema import normalize_schema
from whoosh_memory.templates import TemplateError, Templates


@pytest.mark.parametrize("lang", ["fr", "en"])
def test_gallery_is_valid(tmp_path, lang):
    items = Templates(tmp_path).list(lang)
    assert {t["source"] for t in items} == {"default", "builtin"}
    assert {t["kind"] for t in items} == set(collection_types.KINDS)
    for item in items:
        normalize_schema(item["schema"], reserved=collection_types.reserved_names(item["kind"]),
                         allow_empty=True)
    assert [t["kind"] for t in Templates(tmp_path).list(lang, "veille")] == ["veille", "veille"]


def test_save_get_delete(tmp_path):
    tpl = Templates(tmp_path)
    saved = tpl.save(title="Mes vins préférés", kind="records",
                     schema={"cepage": "rouge / blanc / rosé", "annee": 2020},
                     description="Cave")
    assert saved["id"] == "mes-vins-preferes"
    assert tpl.get("mes-vins-preferes")["schema"]["fields"][0]["values"] == ["rouge", "blanc",
                                                                            "rosé"]
    assert tpl.list("fr", "records")[-1]["source"] == "user"
    assert tpl.get("contacts")["id"] == "builtin:contacts"  # préfixe facultatif
    with pytest.raises(TemplateError, match="type"):
        tpl.save(title="x2", kind="records", schema={"url": {"type": "couleur"}})
    with pytest.raises(TemplateError, match="réservé"):
        tpl.save(title="Veille", kind="veille", schema={"url": "x"})
    with pytest.raises(TemplateError, match="fournis"):
        tpl.delete("builtin:contacts")
    assert tpl.delete("mes-vins-preferes") == {"deleted": "mes-vins-preferes"}
    with pytest.raises(TemplateError, match="inconnu"):
        tpl.get("mes-vins-preferes")


def test_saved_templates_are_shared_between_profiles(tmp_path, monkeypatch):
    root = tmp_path / "hermes"
    fake = types.ModuleType("hermes_constants")
    fake.get_default_hermes_root = lambda home=None: root
    monkeypatch.setitem(sys.modules, "hermes_constants", fake)
    Templates(root / "profiles" / "lina").save(title="Tenues", kind="records",
                                               schema={"couleur": "texte"})
    other = Templates(root / "profiles" / "pro")
    assert other.get("tenues")["title"] == "Tenues"
    assert (root / "whoosh-memory" / "templates.json").exists()


def test_agent_tools(tmp_path):
    from whoosh_memory.provider import WhooshMemoryProvider

    p = WhooshMemoryProvider()
    p.initialize("s", hermes_home=str(tmp_path), platform="cli")

    def call(tool, **args):
        return json.loads(p.handle_tool_call(tool, args))

    ids = [t["id"] for t in call("whoosh_collections", action="templates",
                                 kind="records")["templates"]]
    assert "builtin:lectures" in ids
    created = call("whoosh_collections", action="create", name="livres", description="Livres",
                   template="lectures")
    assert created["kind"] == "records" and created["fields"][0]["name"] in ("auteur", "author")
    wrong = call("whoosh_collections", action="create", name="x1", description="d",
                 template="lectures", kind="photos")
    assert "type" in wrong["error"]
    saved = call("whoosh_collections", action="save_template", name="livres", title="Ma biblio")
    assert saved["id"] == "ma-biblio" and saved["kind"] == "records"
    again = call("whoosh_collections", action="create", name="livres2", description="d",
                 template="ma-biblio")
    assert [f["name"] for f in again["fields"]] == [f["name"] for f in created["fields"]]
    assert call("whoosh_collections", action="delete_template",
                template="ma-biblio") == {"deleted": "ma-biblio"}
    p.shutdown()


@pytest.mark.parametrize("lang", ["fr", "en"])
def test_photo_choices_allow_undetermined(tmp_path, lang):
    """Un modèle de vision ne doit pas être poussé à deviner : chaque liste de choix des schémas
    photo fournis a une valeur « indéterminé »."""
    unknown = "indéterminé" if lang == "fr" else "undetermined"
    for item in Templates(tmp_path).list(lang, "photos"):
        for field in item["schema"]["fields"]:
            if field["type"] == "choice":
                assert unknown in field["values"], (item["id"], field["name"])
