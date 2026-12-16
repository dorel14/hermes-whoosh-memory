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


def test_saved_templates_stay_in_the_profile_unless_shared(tmp_path, monkeypatch):
    """Par défaut, un modèle enregistré reste dans le profil qui l'a créé ; le partage entre
    profils est un choix explicite (templates_shared)."""
    root = tmp_path / "hermes"
    fake = types.ModuleType("hermes_constants")
    fake.get_default_hermes_root = lambda home=None: root
    monkeypatch.setitem(sys.modules, "hermes_constants", fake)
    lina, pro = root / "profiles" / "lina", root / "profiles" / "pro"

    Templates(lina).save(title="Tenues", kind="records", schema={"couleur": "texte"})
    assert (lina / "whoosh-memory" / "templates.json").exists()
    assert not (root / "whoosh-memory").exists()
    with pytest.raises(TemplateError, match="inconnu"):
        Templates(pro).get("tenues")
    with pytest.raises(TemplateError, match="désactivé"):
        Templates(lina).save(title="Commun", kind="records", schema={"a": "x"}, scope="shared")

    saved = Templates(lina, shared=True).save(title="Commun", kind="records",
                                              schema={"a": "x"}, scope="shared")
    assert saved["id"] == "shared:commun"
    assert (root / "whoosh-memory" / "shared-templates.json").exists()
    assert Templates(pro, shared=True).get("shared:commun")["scope"] == "shared"
    with pytest.raises(TemplateError, match="inconnu"):  # option désactivée : fichier ignoré
        Templates(pro).get("shared:commun")
    with pytest.raises(TemplateError, match="désactivé"):
        Templates(pro).delete("shared:commun")
    assert Templates(pro, shared=True).delete("shared:commun") == {"deleted": "shared:commun"}


def test_authorized_agent_cannot_share_templates(tmp_path):
    """Un agent autorisé à gérer les collections (cron) n'enregistre que dans son profil."""
    from whoosh_memory.provider import WhooshMemoryProvider

    cron = WhooshMemoryProvider()
    cron.initialize("c", hermes_home=str(tmp_path), platform="cron", agent_context="cron")
    cron._config["templates_shared"] = True

    def call(tool, **args):
        return json.loads(cron.handle_tool_call(tool, args))

    refused = call("whoosh_collections", action="save_template", title="X", kind="records",
                   schema={"a": "x"}, scope="shared")
    assert "admin" in refused["error"]
    own = call("whoosh_collections", action="save_template", title="Mes tenues", kind="records",
               schema={"a": "x"})
    assert own["scope"] == "profile" and own["id"] == "mes-tenues"
    cron.shutdown()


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
