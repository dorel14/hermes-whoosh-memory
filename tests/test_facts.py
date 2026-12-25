"""Faits extraits et datés (étape 2) avec un modèle auxiliaire simulé."""

from __future__ import annotations

import json

import pytest

from whoosh_memory.facts import FactStore, extract_session, fact_document

pytest.importorskip("agent.memory_provider")

DM = dict(platform="telegram", chat_id="42", chat_type="dm", user_id="42", user_name="David",
          gateway_session_key="agent:main:telegram:dm:42")
GROUP = dict(platform="telegram", chat_id="-100", chat_name="Famille", chat_type="group",
             gateway_session_key="agent:main:telegram:group:-100")


class FakeLlm:
    """Renvoie, conversation après conversation, les faits prévus ; garde les consignes."""

    def __init__(self, *batches):
        self.batches = list(batches)
        self.calls = []

    def __call__(self, instructions, text):
        self.calls.append((instructions, text))
        facts = self.batches.pop(0) if self.batches else []
        return {"facts": facts}, "fake-model"


def fact(text, attribute="langage préféré", subject="user", kind="preference",
         certainty="stated", valid_from=None):
    return {"text": text, "kind": kind, "subject": subject, "attribute": attribute,
            "certainty": certainty, "valid_from": valid_from}


def _turns(n=3, session="s1", meta=None):
    meta = {"session_id": session, "scope": "cli:s1", **(meta or {})}
    return [{"id": f"turn:{session}:{i}", "text": f"échange {i}", "meta":
             {**meta, "created_at": 1700000000 + i}} for i in range(n)]


def test_new_value_replaces_old_and_keeps_history(tmp_path):
    store = FactStore(tmp_path / "facts.db")
    llm = FakeLlm([fact("David préfère Python.")], [fact("David préfère Rust pour ses "
                                                         "nouveaux projets.",
                                                         valid_from="2026-12-20")])
    first = extract_session(store, "s1", _turns(session="s1"), llm=llm)
    assert first["added"] == 1 and not first["error"]
    second = extract_session(store, "s2", _turns(session="s2"), llm=llm)
    assert second["replaced"] == 1 and second["retired"] == [first["facts"][0]["id"]]
    history = store.history("user", "langage préféré")
    assert [f["status"] for f in history] == ["active", "superseded"]
    assert history[1]["valid_to"] == "2026-12-20" and history[1]["superseded_by"] == \
        history[0]["id"]
    assert "Rust" in history[0]["text"]
    # Les clés connues sont données au modèle pour qu'il les réutilise.
    assert "user / langage préféré" in llm.calls[1][0]


def test_same_fact_again_is_confirmed_not_duplicated(tmp_path):
    store = FactStore(tmp_path / "facts.db")
    llm = FakeLlm([fact("David préfère Python.", certainty="inferred")],
                  [fact("David  préfère python.")])
    extract_session(store, "s1", _turns(session="s1"), llm=llm)
    again = extract_session(store, "s2", _turns(session="s2"), llm=llm)
    assert again["confirmed"] == 1 and len(store.active()) == 1
    active = store.active()[0]
    assert active["certainty"] == "stated" and len(active["sources"]) == 6


def test_secrets_and_junk_are_dropped(tmp_path):
    store = FactStore(tmp_path / "facts.db")
    llm = FakeLlm([fact("Le mot de passe : hunter2-secret", attribute="mot de passe"),
                   {"text": "court", "kind": "fact", "subject": "x", "attribute": "y",
                    "certainty": "stated"}, "pas un dict"])
    result = extract_session(store, "s1", _turns(), llm=llm)
    assert result["added"] == 0 and store.active() == []


def test_model_failure_leaves_session_pending(tmp_path):
    store = FactStore(tmp_path / "facts.db")

    def broken(instructions, text):
        raise TimeoutError("trop lent")

    result = extract_session(store, "s1", _turns(), llm=broken)
    assert "TimeoutError" in result["error"] and store.processed("s1") is None


def test_group_fact_never_replaces_a_private_one(tmp_path):
    store = FactStore(tmp_path / "facts.db")
    llm = FakeLlm([fact("David préfère Python.")], [fact("David préfère Go.")])
    extract_session(store, "dm", _turns(session="dm", meta={"chat_type": "dm",
                                                             "author_id": "42"}), llm=llm)
    extract_session(store, "grp", _turns(session="grp", meta={
        "chat_type": "group", "scope": "agent:main:telegram:group:-100"}), llm=llm)
    assert len(store.active()) == 2  # deux contextes, deux faits


def test_dropping_the_only_source_retracts_the_fact(tmp_path):
    store = FactStore(tmp_path / "facts.db")
    extract_session(store, "s1", _turns(n=2), llm=FakeLlm([fact("David préfère Python.")]))
    assert store.drop_source("turn:s1:0") == []
    retracted = store.drop_source("turn:s1:1")
    assert len(retracted) == 1 and store.active() == []


def test_fact_document_marks_inferred_and_date(tmp_path):
    store = FactStore(tmp_path / "facts.db")
    extract_session(store, "s1", _turns(), llm=FakeLlm(
        [fact("David semble préférer le thé.", certainty="inferred", valid_from="2026-12-01")]))
    doc = fact_document(store.active()[0])
    assert "(supposé)" in doc["content"] and "2026-12-01" in doc["content"]
    assert doc["type"] == "fact" and "session_id" not in doc["meta"]


# -- avec le fournisseur ---------------------------------------------------------


@pytest.fixture
def make(tmp_path, plugin):
    created = []

    def _make(llm, **kw):
        home = tmp_path
        (home / "whoosh-memory").mkdir(exist_ok=True)
        (home / "whoosh-memory" / "config.json").write_text(
            json.dumps({"facts_extraction": True}))
        p = plugin.WhooshMemoryProvider()
        p._facts_llm = llm
        p.initialize(kw.pop("session", "s1"), hermes_home=str(home), **kw)
        p._facts_llm = llm
        created.append(p)
        return p

    yield _make
    for p in created:
        p.shutdown()


def _call(p, tool, **args):
    return json.loads(p.handle_tool_call(tool, args))


def _talk(p, n=3):
    for i in range(n):
        p.sync_turn(f"question {i} sur mon langage", f"réponse {i}")
    p._flush()


def test_session_end_extracts_indexes_and_recalls(make):
    llm = FakeLlm([fact("David préfère Rust pour ses nouveaux projets.")])
    p = make(llm, platform="cli")
    _talk(p)
    p.on_session_end([])
    p._flush()
    listed = _call(p, "whoosh_facts", action="list")
    assert listed["count"] == 1 and "Rust" in listed["facts"][0]["text"]
    assert len(listed["facts"][0]["sources"]) == 3
    # Le fait est un souvenir comme un autre : trouvé par la recherche et le rappel.
    hits = _call(p, "whoosh_search", query="Rust nouveaux projets")["results"]
    assert hits and hits[0]["doc_id"].startswith("fact:")
    assert "Rust" in p.prefetch("quel langage pour mes nouveaux projets Rust ?",
                                session_id="autre")
    # Une deuxième fin de conversation sans nouveau tour ne rappelle pas le modèle.
    p.on_session_end([])
    p._flush()
    assert len(llm.calls) == 1


def test_forgetting_the_turns_retracts_the_fact(make):
    p = make(FakeLlm([fact("David préfère Rust.")]), platform="cli")
    _talk(p, n=2)
    p.on_session_end([])
    p._flush()
    out = _call(p, "whoosh_forget", path="session:s1")
    assert out["removed"] == 2 and len(out["facts_retracted"]) == 1
    assert _call(p, "whoosh_facts", action="list")["count"] == 0
    assert not _call(p, "whoosh_search", query="Rust")["results"]


def test_history_and_retract_through_the_tool(make):
    llm = FakeLlm([fact("David préfère Python.")], [fact("David préfère Rust.")])
    p = make(llm, platform="cli", session="s1")
    _talk(p)
    p.on_session_switch("s2", reset=True)
    p._flush()
    _talk(p)
    p.on_session_end([])
    p._flush()
    history = _call(p, "whoosh_facts", action="history", subject="user",
                    attribute="langage préféré")["facts"]
    assert [f["status"] for f in history] == ["active", "superseded"]
    assert _call(p, "whoosh_facts", action="retract", id=history[0]["id"])["ok"]
    assert _call(p, "whoosh_facts", action="list")["count"] == 0


def test_catch_up_on_start_extracts_pending_sessions(make, plugin, tmp_path):
    first = plugin.WhooshMemoryProvider()
    first.initialize("old", hermes_home=str(tmp_path), platform="cli")
    _talk(first)
    first.shutdown()  # arrêt sans extraction (faits désactivés à ce moment)
    llm = FakeLlm([fact("David préfère Rust.")])
    p = make(llm, platform="cli", session="new")
    p._flush()
    assert len(llm.calls) == 1 and _call(p, "whoosh_facts", action="list")["count"] == 1


def test_tool_hidden_when_disabled(plugin, tmp_path):
    p = plugin.WhooshMemoryProvider()
    p.initialize("s", hermes_home=str(tmp_path), platform="cli")
    try:
        assert "whoosh_facts" not in {t["name"] for t in p.get_tool_schemas()}
    finally:
        p.shutdown()


def test_prefetch_does_not_repeat_the_source_turns_of_a_fact(make):
    p = make(FakeLlm([fact("David préfère Rust pour ses nouveaux projets.")]), platform="cli")
    p.sync_turn("je préfère Rust pour mes nouveaux projets", "noté")
    p.sync_turn("et toujours Rust pour les nouveaux projets", "d'accord")
    p._flush()
    p.on_session_end([])
    p._flush()
    context = p.prefetch("Rust nouveaux projets ?", session_id="autre")
    assert "Fait" in context and "noté" not in context


def test_values_at_a_date_and_threshold_consolidation(tmp_path):
    import time as _t

    from whoosh_memory import consolidation
    from whoosh_memory.facts import FactStore, values_at

    store = FactStore(tmp_path / "f.db")
    meta = {"author_id": "42"}
    store.upsert({"text": "David habite à Caen.", "kind": "fact", "subject": "user",
                  "attribute": "ville", "certainty": "stated", "valid_from": "2025-01-10"},
                 sources=["t1"], meta=meta)
    store.upsert({"text": "David habite à Vire.", "kind": "fact", "subject": "user",
                  "attribute": "ville", "certainty": "stated", "valid_from": "2026-06-01"},
                 sources=["t2"], meta=meta)
    assert [f["text"] for f in values_at(store, "user", "2026-03-01")] == ["David habite à Caen."]
    assert [f["text"] for f in values_at(store, "user", "2026-07-01")] == ["David habite à Vire."]
    assert values_at(store, "user", "2024-01-01") == []
    now = int(_t.time())
    store.set_state("last_consolidation", str(now - 7200))
    assert not consolidation.due(store, 24, now=now, min_new=3)
    assert consolidation.due(store, 24, now=now, min_new=2)
    store.set_state("last_consolidation", str(now - 60))
    assert not consolidation.due(store, 24, now=now, min_new=1)  # pas deux passages par heure


def test_facts_tool_at_and_history_by_id(tmp_path, plugin):
    import json as _j

    (tmp_path / "whoosh-memory").mkdir()
    (tmp_path / "whoosh-memory" / "config.json").write_text(_j.dumps({"facts_extraction": True}))
    p = plugin.WhooshMemoryProvider()
    p.initialize("s", hermes_home=str(tmp_path), platform="cli")
    try:
        meta = p._meta()
        old = p._facts.upsert({"text": "Le NAS est un DS218.", "kind": "fact", "subject": "nas",
                               "attribute": "modèle", "certainty": "stated",
                               "valid_from": "2025-02-01"}, sources=["t1"], meta=meta)["fact"]
        p._facts.upsert({"text": "Le NAS est un DS920.", "kind": "fact", "subject": "nas",
                         "attribute": "modèle", "certainty": "stated",
                         "valid_from": "2026-05-01"}, sources=["t2"], meta=meta)

        def call(**a):
            return _j.loads(p.handle_tool_call("whoosh_facts", a))

        assert call(action="at", subject="nas", date="2025-12-25")["facts"][0]["text"] == \
            "Le NAS est un DS218."
        assert len(call(action="history", id=old["id"])["facts"]) == 2
        assert "error" in call(action="at", subject="nas", date="hier")
    finally:
        p.shutdown()
