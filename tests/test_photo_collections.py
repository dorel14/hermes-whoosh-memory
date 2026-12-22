"""Collections de photos : schéma choisi par l'utilisateur, description, cache, filtres where."""

from __future__ import annotations

import json
import shutil
import sys

import pytest

from whoosh_memory import photo_index
from whoosh_memory.collections import CollectionError, Collections
from whoosh_memory.photo_schema import normalize_schema

LINA = {
    "filename": "lina_001.jpg",
    "contexte": "cabine / extérieur / lit / etc.",
    "tenue": "description de la tenue",
    "niveau": "soft / suggestif / sensuel / nsfw",
    "pose": "assise, debout…",
    "details": "accessoires, lumière",
    "mots_cles": ["hiver", "selfie"],
    "description_courte": "une phrase",
}

ANSWERS = {
    "plage": {"contexte": "extérieur", "tenue": "robe d'été bleue", "niveau": "Soft",
              "pose": "debout", "details": "coucher de soleil", "mots_cles": ["Plage", "Été"],
              "description_courte": "Lina sur la plage au coucher du soleil"},
    "lit": {"contexte": "lit", "tenue": "pyjama en satin", "niveau": "sensuel",
            "pose": "allongée", "details": "lumière tamisée", "mots_cles": ["nuit", "satin"],
            "description_courte": "Lina allongée, ambiance tamisée"},
    "neige": {"contexte": "extérieur", "tenue": "doudoune rouge", "niveau": "soft",
              "pose": "assise", "details": "flocons", "mots_cles": ["hiver", "neige"],
              "description_courte": "Lina assise dans la neige"},
}


class FakeDescriber:
    def __init__(self):
        self.calls: list[str] = []

    def __call__(self, path, fields):
        self.calls.append(path)
        for key, answer in ANSWERS.items():
            if key in path:
                return json.dumps(answer, ensure_ascii=False), "fake-vision"
        raise RuntimeError("image inconnue")


@pytest.fixture
def photos(tmp_path):
    root = tmp_path / "allowed" / "lina"
    root.mkdir(parents=True)
    for key in ANSWERS:
        (root / f"{key}.jpg").write_bytes(b"\xff\xd8" + key.encode() * 50)
    (root / "notes.txt").write_text("pas une image", encoding="utf-8")
    return root


@pytest.fixture
def colls(tmp_path):
    return Collections(tmp_path / "store", allowed_roots=[tmp_path / "allowed"])


def _create(colls, photos, **kw):
    return colls.create("lina", description="Photos de Lina", paths=[str(photos)],
                        photo_schema=LINA, **kw)


def test_index_schema_types():
    fields = normalize_schema(LINA)
    schema = photo_index.build_index_schema(fields)
    from whoosh.fields import ID, KEYWORD, TEXT

    assert isinstance(schema["f_niveau"], ID)
    assert isinstance(schema["f_mots_cles"], KEYWORD)
    assert isinstance(schema["f_tenue"], TEXT)
    assert all(schema[n].stored for n in schema.names())
    assert "f_filename" not in schema.names()  # rempli par le plugin


def test_index_schema_without_whoosh_modern(monkeypatch):
    monkeypatch.setitem(sys.modules, "whoosh_modern.schema_discovery", None)
    fields = normalize_schema({"note": 4.5, "etiquettes": ["a"], "texte": "x"})
    schema = photo_index.build_index_schema(fields)
    assert schema["f_note"].numtype is float
    assert schema["f_etiquettes"].stored


def test_index_schema_with_old_schema_discovery(monkeypatch):
    """whoosh-ng 5.4.0 : from_sample sans options de champ → reconstruction après coup."""
    import types

    from whoosh.fields import KEYWORD, NUMERIC, TEXT, Schema

    class OldDiscovery:
        @staticmethod
        def from_sample(documents, sample_size=5, overrides=None, exclude=None):
            mapping = {list: KEYWORD, float: NUMERIC, str: TEXT}
            fields = {k: mapping[type(v)] for k, v in documents[0].items()}
            fields.update(overrides or {})
            return Schema(**fields)

    fake = types.ModuleType("whoosh_modern.schema_discovery")
    fake.SchemaDiscovery = OldDiscovery
    monkeypatch.setitem(sys.modules, "whoosh_modern.schema_discovery", fake)
    schema = photo_index.build_index_schema(normalize_schema(LINA | {"score": 1.0}))
    assert schema["f_tenue"].stored and schema["f_score"].numtype is float
    assert schema["f_mots_cles"].stored
    tokens = [t.text for t in schema["f_tenue"].analyzer("Été")]
    assert tokens == ["ete"]


def test_create_photo_collection(colls, photos):
    created = _create(colls, photos, recall=True)
    assert created["kind"] == "photos"
    assert created["recall"] is False  # jamais de rappel automatique
    assert ".jpg" in created["extensions"] and ".txt" not in created["extensions"]
    niveau = next(f for f in created["fields"] if f["name"] == "niveau")
    assert niveau["type"] == "choice"
    assert niveau["values"] == ["soft", "suggestif", "sensuel", "nsfw"]
    with pytest.raises(CollectionError, match="schéma invalide"):
        colls.create("autre", description="d", photo_schema={"1champ": "x"})


def test_scan_describes_and_indexes(colls, photos):
    _create(colls, photos)
    describe = FakeDescriber()
    stats = colls.scan("lina", describe=describe)
    assert stats["files"] == 3 and stats["described"] == 3 and stats["indexed"] == 3
    assert len(describe.calls) == 3
    hits = colls.search("coucher de soleil", names=["lina"])
    assert hits[0]["filename"] == "plage.jpg"
    assert hits[0]["fields"]["niveau"] == "soft"  # « Soft » ramené à la valeur de la liste
    assert hits[0]["fields"]["mots_cles"] == ["plage", "ete"]
    # deuxième passage : rien à décrire
    again = colls.scan("lina", describe=describe)
    assert again["described"] == 0 and len(describe.calls) == 3


def test_where_filters(colls, photos):
    _create(colls, photos)
    colls.scan("lina", describe=FakeDescriber())
    soft = colls.search("", names=["lina"], where={"niveau": "soft"}, limit=10)
    assert sorted(h["filename"] for h in soft) == ["neige.jpg", "plage.jpg"]
    both = colls.search("", names=["lina"], where={"niveau": ["sensuel", "nsfw"]})
    assert [h["filename"] for h in both] == ["lit.jpg"]
    kw = colls.search("", names=["lina"], where={"mots_cles": ["hiver", "neige"]})
    assert [h["filename"] for h in kw] == ["neige.jpg"]
    text = colls.search("", names=["lina"], where={"tenue": "doudoune"})
    assert [h["filename"] for h in text] == ["neige.jpg"]
    combined = colls.search("Lina", names=["lina"], where={"contexte": "exterieur"})
    assert sorted(h["filename"] for h in combined) == ["neige.jpg", "plage.jpg"]
    assert colls.search("", names=["lina"], tags=["satin"])  == []  # tags seuls : rien
    tagged = colls.search("Lina", names=["lina"], tags=["satin"])
    assert [h["filename"] for h in tagged] == ["lit.jpg"]
    with pytest.raises(CollectionError, match="hors liste"):
        colls.search("", names=["lina"], where={"niveau": "hard"})
    with pytest.raises(CollectionError, match="inconnu"):
        colls.search("", names=["lina"], where={"couleur": "x"}, explicit=True)
    assert colls.search("", names=["lina"], where={"couleur": "x"}) == []


def test_cache_survives_rename(colls, photos):
    _create(colls, photos)
    describe = FakeDescriber()
    colls.scan("lina", describe=describe)
    shutil.move(photos / "neige.jpg", photos / "hiver_2026.jpg")
    stats = colls.scan("lina", describe=describe)
    assert stats["removed"] == 1 and stats["cached"] == 1 and stats["described"] == 0
    assert len(describe.calls) == 3
    hit = colls.search("", names=["lina"], where={"tenue": "doudoune"})[0]
    assert hit["filename"] == "hiver_2026.jpg"


def test_limit_and_resume(colls, photos):
    _create(colls, photos)
    describe = FakeDescriber()
    first = colls.scan("lina", describe=describe, limit=2)
    assert first["described"] == 2 and first["pending"] == 1
    second = colls.scan("lina", describe=describe, limit=2)
    assert second["described"] == 1 and second["pending"] == 0
    assert colls.summary("lina")["documents"] == 3


def test_errors_are_retried(colls, photos):
    _create(colls, photos)
    (photos / "inconnue.jpg").write_bytes(b"\xff\xd8zz")
    describe = FakeDescriber()
    stats = colls.scan("lina", describe=describe)
    assert stats["errors"] == 1 and stats["indexed"] == 3
    assert "inconnue.jpg" in stats["warnings"][0]
    again = colls.scan("lina", describe=describe)
    assert again["errors"] == 1  # réessayée, pas mise en manifeste


def test_without_backend_everything_is_pending(colls, photos):
    _create(colls, photos)
    stats = colls.scan("lina", describe=None)
    assert stats["pending"] == 3 and stats["indexed"] == 0


def test_free_text_answer_goes_to_first_text_field(colls, photos):
    _create(colls, photos)
    caption = ("Une femme sur une plage", "moondream")
    stats = colls.scan("lina", describe=lambda path, fields: caption)
    assert stats["indexed"] == 3 and "texte libre" in stats["warnings"][0]
    hit = colls.search("plage", names=["lina"])[0]
    assert hit["fields"]["description_courte"] == "Une femme sur une plage"


def test_update_adds_field_and_refuses_type_change(colls, photos):
    _create(colls, photos)
    describe = FakeDescriber()
    colls.scan("lina", describe=describe)
    with pytest.raises(CollectionError, match="changement de type"):
        colls.update("lina", photo_schema={**LINA, "niveau": "texte libre"})
    colls.update("lina", photo_schema={**LINA, "saison": "été / hiver / printemps / automne"})
    assert "f_saison" in colls._index("lina").schema.names()
    stats = colls.scan("lina", describe=describe)
    assert stats["described"] == 3  # schéma changé : nouvelles descriptions
    # Un schéma s'applique désormais à tout type de collection (ici des documents).
    colls.create("docs", description="d")
    assert colls.update("docs", schema={"auteur": "nom"})["fields"][0]["name"] == "auteur"


def test_add_note_refused_on_photos(colls, photos):
    _create(colls, photos)
    with pytest.raises(CollectionError, match="photos"):
        colls.add("lina", title="t", content="c")


def test_file_collection_ignores_where_unless_named(colls, photos, tmp_path):
    docs = tmp_path / "allowed" / "docs"
    docs.mkdir()
    (docs / "a.md").write_text("Lina aime la plage", encoding="utf-8")
    colls.create("docs", description="d", paths=[str(docs)])
    colls.scan("docs")
    _create(colls, photos)
    colls.scan("lina", describe=FakeDescriber())
    hits = colls.search("", names=["docs", "lina"], where={"niveau": "sensuel"})
    assert [h["collection"] for h in hits] == ["lina"]
    with pytest.raises(CollectionError, match="inconnu"):
        colls.search("", names=["docs"], where={"niveau": "soft"}, explicit=True)
    mixed = colls.search("plage", names=["docs", "lina"], limit=10)
    assert {h["collection"] for h in mixed} == {"docs", "lina"}


# -- provider -------------------------------------------------------------------


def _call(p, tool, **args):
    return json.loads(p.handle_tool_call(tool, args))


class FakeBackend:
    name = "openai"

    def __init__(self):
        self.prompts = []

    def describe_raw(self, image, mime, *, prompt, json_schema=None, path=""):
        self.prompts.append((prompt, json_schema))
        for key, answer in ANSWERS.items():
            if key in path:
                return json.dumps(answer, ensure_ascii=False), "fake"
        raise RuntimeError("inconnue")


def _png(path):
    path.write_bytes(bytes.fromhex(
        "89504e470d0a1a0a0000000d4948445200000001000000010806000000"
        "1f15c4890000000d49444154789c63f8cfc0500f000484018084a98c21"
        "0000000049454e44ae426082"
    ) + path.stem.encode())  # octets différents : empreintes distinctes


def test_provider_cron_creates_and_searches(plugin, tmp_path, monkeypatch):
    root = tmp_path / "lina"
    root.mkdir()
    for key in ANSWERS:
        _png(root / f"{key}.png")
    backend = FakeBackend()
    module = sys.modules[plugin.WhooshMemoryProvider.__module__]
    monkeypatch.setattr(module.vision, "build_backend", lambda *a, **k: backend)
    cron = plugin.WhooshMemoryProvider()
    cron.initialize("c", hermes_home=str(tmp_path), platform="cron", agent_context="cron")
    created = _call(cron, "whoosh_collections", action="create", name="lina",
                    description="Photos de Lina", paths=[str(root)], photo_schema=LINA)
    assert created["kind"] == "photos" and created["scan"]["described"] == 3
    prompt, schema = backend.prompts[0]
    assert '"niveau"' in prompt and schema["properties"]["niveau"]["enum"][0] == "soft"
    res = _call(cron, "whoosh_collection_search", where={"niveau": "sensuel"})
    assert [r["filename"] for r in res["results"]] == ["lit.png"]
    assert "query ou where" in _call(cron, "whoosh_collection_search")["error"]
    assert "where filters: contexte" in cron.system_prompt_block()
    assert cron.prefetch("plage") == "" or "Extraits de collections" not in cron.prefetch("plage")
    report = _call(cron, "whoosh_collections", action="check", name="lina")
    assert report["total"] == 3 and "niveau" in report["distribution"]
    assert "items" not in report and isinstance(report["sample_problems"], list)
    assert "inconnue" in _call(cron, "whoosh_collections", action="check", name="nope")["error"]
    cron.shutdown()


def test_provider_primary_runs_photos_on_a_job_thread(plugin, tmp_path, monkeypatch):
    root = tmp_path / "lina"
    root.mkdir()
    for key in ANSWERS:
        _png(root / f"{key}.png")
    module = sys.modules[plugin.WhooshMemoryProvider.__module__]
    monkeypatch.setattr(module.vision, "build_backend", lambda *a, **k: FakeBackend())
    p = plugin.WhooshMemoryProvider()
    p.initialize("s", hermes_home=str(tmp_path), platform="cli")
    created = _call(p, "whoosh_collections", action="create", name="lina",
                    description="Photos", paths=[str(root)], photo_schema=LINA, limit=2)
    assert created["scan"]["queued"] and created["scan"]["limit"] == 2
    p._photo_jobs["lina"].join(timeout=30)
    listing = _call(p, "whoosh_collections", action="list")["collections"][0]
    assert listing["last_scan"]["described"] == 2 and listing["last_scan"]["pending"] == 1
    p.shutdown()


# -- photo_schema ---------------------------------------------------------------


def test_example_record_inference():
    from whoosh_memory.photo_schema import build_json_schema, build_prompt

    fields = {f.name: f for f in normalize_schema(LINA)}
    assert "filename" not in fields
    assert fields["niveau"].type == "choice"
    assert fields["contexte"].type == "text"  # « etc. » : liste ouverte
    assert fields["mots_cles"].type == "keywords"
    prompt = build_prompt(list(fields.values()))
    assert "soft | suggestif | sensuel | nsfw" in prompt
    schema = build_json_schema(list(fields.values()))
    assert schema["required"] == list(fields)


def test_explicit_form_and_validation():
    from whoosh_memory.photo_schema import SchemaError, validate_values

    fields = normalize_schema({"fields": [
        {"name": "Saison", "type": "enum", "values": ["Été", "Hiver"]},
        {"name": "tags_photo", "type": "list"},
        {"name": "note", "type": "number"},
    ]})
    assert [f.name for f in fields] == ["saison", "tags_photo", "note"]
    values, errors = validate_values(
        '```json\n{"saison": "ete", "tags_photo": "#Neige, neige, Ski", "note": "4,5"}\n```',
        fields,
    )
    assert values == {"saison": "Été", "tags_photo": ["neige", "ski"], "note": 4.5}
    assert errors == []
    _, errors = validate_values({"saison": "printemps", "note": "beaucoup"}, fields)
    assert len(errors) == 2
    with pytest.raises(SchemaError, match="au moins 2"):
        normalize_schema({"x": {"type": "choice", "values": ["seul"]}})
    with pytest.raises(SchemaError, match="type inconnu"):
        normalize_schema({"x": {"type": "couleur"}})


def test_prompt_modes():
    from whoosh_memory.photo_schema import build_prompt, validate_values

    fields = normalize_schema(LINA)
    complete = build_prompt(fields, "Lina est un agent IA ({champs}).")
    assert complete.startswith("Lina est un agent IA (contexte, tenue")
    assert '"niveau"' in complete
    replaced = build_prompt(fields, "Describe the photo.", "replace")
    assert replaced == "Describe the photo."
    assert build_prompt(fields, "", "replace") == build_prompt(fields)
    # backend qui renvoie {caption: ...} en consigne libre : légende rangée en description
    values, problems = validate_values({"caption": "Une femme en robe"}, fields)
    assert values["description_courte"] == "Une femme en robe" and problems


def test_prompt_change_redescribes(colls, photos):
    _create(colls, photos, prompt="Consigne A")
    describe = FakeDescriber()
    colls.scan("lina", describe=describe)
    assert colls.scan("lina", describe=describe)["described"] == 0
    colls.update("lina", prompt="Consigne B")
    assert colls.scan("lina", describe=describe)["described"] == 3
    with pytest.raises(CollectionError, match="prompt_mode"):
        colls.update("lina", prompt_mode="autre")
    colls.create("docs", description="d")
    with pytest.raises(CollectionError, match="photos"):
        colls.update("docs", prompt="x")


def test_vision_prompt_language_and_fields_marker(tmp_path):
    from whoosh_memory.photo_jobs import description_language
    from whoosh_memory.photo_schema import build_prompt, normalize_schema

    fields = normalize_schema({"lieu": "plage / ville", "mots": []})
    prompt = build_prompt(fields, "Context ({fields}).", language="German")
    assert prompt.startswith("Context (lieu, mots).") and "in German" in prompt
    assert build_prompt(fields, "Lina ({champs}).", "replace") == "Lina (lieu, mots)."
    (tmp_path / "config.yaml").write_text("display:\n  language: fr\n", encoding="utf-8")
    assert description_language({"photos_language": "auto"}, tmp_path) == "French"
    assert description_language({"photos_language": "Spanish"}, tmp_path) == "Spanish"
    (tmp_path / "config.yaml").write_text("display:\n  language: ja\n", encoding="utf-8")
    assert description_language({}, tmp_path) == "English"
