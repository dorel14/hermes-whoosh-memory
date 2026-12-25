"""Recherche par le sens (SPEC v0.17, phase D) avec un modèle d'embeddings simulé.

Le modèle simulé range chaque mot dans un « concept » (voiture et automobile ensemble) : deux
textes de même sens ont des vecteurs proches sans partager de mot.
"""

from __future__ import annotations

import hashlib
import json
import math
import sys

import pytest

pytest.importorskip("agent.memory_provider")
pytest.importorskip("whoosh_modern.fields")
_whoosh = pytest.importorskip("whoosh")
if int(str(_whoosh.versionstring()).split(".")[0]) < 8:
    pytest.skip("recherche hybride filtrée : whoosh-ng ≥ 8", allow_module_level=True)

CONCEPTS = {
    "voiture": "car", "automobile": "car", "véhicule": "car", "bagnole": "car",
    "réparée": "fix", "réparer": "fix", "garage": "fix", "mécanicien": "fix",
    "chat": "pet", "minou": "pet", "félin": "pet",
    "mange": "food", "croquettes": "food", "nourriture": "food",
}
DM_OTHER = dict(platform="telegram", chat_id="7", chat_type="dm", user_id="7", user_name="Zoé",
                gateway_session_key="agent:main:telegram:dm:7")
GROUP = dict(platform="telegram", chat_id="-100", chat_name="Famille", chat_type="group",
             gateway_session_key="agent:main:telegram:group:-100")


class FakeEmbeddings:
    available = True
    provider_name = "fake"

    def __init__(self, model="fake-concepts", dim=384):
        self.model = model
        self.dim = dim
        self.native_dim = dim
        self.calls = 0

    @property
    def key(self):
        return f"fake:{self.model}:{self.dim}"

    def _vec(self, text):
        # Un mot sans concept compte pour lui-même : deux textes sans rapport sont éloignés.
        vec = [0.0] * self.dim
        for word in text.lower().replace("?", " ").replace(".", " ").split():
            concept = CONCEPTS.get(word, word)
            slot = int(hashlib.md5(concept.encode()).hexdigest(), 16) % self.dim
            vec[slot] += 3.0 if word in CONCEPTS else 1.0
        norm = math.sqrt(sum(x * x for x in vec)) or 1.0
        return [x / norm for x in vec]

    def embed_query(self, text):
        return self._vec(text)

    def embed_passages(self, texts):
        self.calls += len(texts)
        return [self._vec(t) for t in texts]


@pytest.fixture
def fake(monkeypatch, plugin):
    emb = FakeEmbeddings()
    module = sys.modules[plugin.WhooshMemoryProvider.__module__]
    monkeypatch.setattr(module, "_shared_embeddings", lambda config, home, build: emb)
    return emb


@pytest.fixture
def make(tmp_path, plugin):
    created = []

    def _make(**kw):
        p = plugin.WhooshMemoryProvider()
        home = tmp_path
        (home / "whoosh-memory").mkdir(exist_ok=True)
        (home / "whoosh-memory" / "config.json").write_text(
            json.dumps({"embedding_provider": "fastembed", **kw.pop("config", {})}))
        p.initialize(kw.pop("session", "s"), hermes_home=str(home), **kw)
        created.append(p)
        return p

    yield _make
    for p in created:
        p.shutdown()


def _call(p, tool, **args):
    return json.loads(p.handle_tool_call(tool, args))


def _ready(p, timeout=20.0):
    """Attend que tous les vecteurs soient calculés (machine chargée : délai, pas un compte)."""
    import time

    end = time.monotonic() + timeout
    status = p.vectors_status()
    while time.monotonic() < end:
        p._flush()
        status = p.vectors_status()
        if status.get("error") or (status.get("active")
                                   and status.get("done") == status.get("total")):
            break
        time.sleep(0.05)
    return status


def test_vectors_are_computed_in_background_then_hybrid_finds_paraphrases(make, fake):
    p = make(platform="cli")
    _call(p, "whoosh_add", content="La voiture a été réparée au garage hier.")
    for i in range(20):
        _call(p, "whoosh_add", content=f"Le chat mange ses croquettes numéro {i}.")
    status = _ready(p)
    assert status["active"] and status["done"] == status["total"] == 21
    assert status["key"] == fake.key and not status["error"]
    hits = _call(p, "whoosh_search", query="automobile mécanicien")["results"]
    assert hits and "voiture" in hits[0]["snippet"]


def test_bm25_until_every_vector_is_ready(make, fake):
    p = make(platform="cli")
    _call(p, "whoosh_add", content="La voiture a été réparée au garage hier.")
    _ready(p)  # la vectorisation lancée par l'ajout ne doit pas repasser ready après nous
    p._vectors.update(ready=False)
    assert p._hybrid_kwargs() == {}  # jamais d'hybride sur un index à moitié vectorisé
    p._schedule_vectors()
    _ready(p)
    assert p._hybrid_kwargs()["mode"] == "hybrid"


def test_model_change_revectorizes_and_never_mixes(make, fake):
    p = make(platform="cli")
    _call(p, "whoosh_add", content="La voiture a été réparée au garage hier.")
    _ready(p)
    fake.model = "fake-v2"  # nouveau modèle : nouvelle clé
    assert p._hybrid_kwargs() == {}
    p._schedule_vectors()
    status = _ready(p)
    assert status["key"].endswith("fake-v2:384") and status["active"]


def test_dimension_mismatch_is_reported_not_mixed(make, fake):
    fake.dim = fake.native_dim = 768
    p = make(platform="cli")
    _call(p, "whoosh_add", content="La voiture a été réparée.")
    p._flush()
    p._flush()
    status = p.vectors_status()
    assert not status["active"] and "dimension" in status["error"]


def test_hybrid_respects_visibility(make, fake):
    other = make(**DM_OTHER)
    _call(other, "whoosh_add", content="Ma bagnole est chez le mécanicien.")
    _ready(other)
    other.shutdown()
    group = make(**GROUP)
    _call(group, "whoosh_add", content="Le minou mange sa nourriture.")
    _ready(group)
    hits = _call(group, "whoosh_search", query="automobile garage")["results"]
    assert all("bagnole" not in h["snippet"] for h in hits)
    assert "bagnole" not in group.prefetch("automobile garage réparer", session_id="autre")


def test_prefetch_passes_close_meaning_below_word_threshold(make, fake):
    p = make(platform="cli", config={"prefetch_min_similarity": 0.6})
    _call(p, "whoosh_add", content="La voiture a été réparée au garage hier.")
    for i in range(10):
        _call(p, "whoosh_add", content=f"Le chat mange ses croquettes numéro {i}.")
    _ready(p)
    context = p.prefetch("automobile mécanicien ?", session_id="autre")
    assert "voiture" in context  # aucun mot commun, même sens
    assert "croquettes" not in p.prefetch("automobile mécanicien ?", session_id="autre2")


def test_existing_word_only_index_gets_vectors_without_write_errors(make, fake, plugin, tmp_path,
                                                                    caplog):
    """Index existant sans vecteurs : whoosh-ng ne fusionne pas des documents avec et sans
    vecteur ; le plugin donne d'abord un vecteur nul à tous, puis les vrais."""
    old = plugin.WhooshMemoryProvider()
    old.initialize("s0", hermes_home=str(tmp_path), platform="cli")
    for i in range(15):
        _call(old, "whoosh_add", content=f"Ancien souvenir {i} sur le chat et ses croquettes.")
    old.shutdown()
    p = make(platform="cli")
    for i in range(15):
        _call(p, "whoosh_add", content=f"Nouveau souvenir {i} : la voiture au garage.")
    status = _ready(p)
    assert status["done"] == status["total"] == 30 and not status["error"]
    assert "Packed vector size" not in caplog.text
