"""Métadonnées des souvenirs : migration des anciens index, filtres, confidentialité."""

from __future__ import annotations

import json
import time

import pytest

from whoosh_memory import search, tools

memory_provider = pytest.importorskip("agent.memory_provider")


def test_old_index_is_migrated_and_kept(tmp_path):
    from whoosh.fields import ID, TEXT, Schema
    from whoosh.index import create_in

    old = Schema(doc_id=ID(stored=True, unique=True), path=ID(stored=True),
                 title=TEXT(stored=True), content=TEXT(stored=True), type=ID(stored=True))
    ix = create_in(str(tmp_path), old)
    w = ix.writer()
    w.add_document(doc_id="old", path="p", title="T", content="souvenir ancien castor", type="x")
    w.commit()

    tools.whoosh_add(tmp_path, id="new", path="p", title="T", content="souvenir castor neuf",
                     meta={"platform": "telegram", "created_at": int(time.time())})
    assert {h.doc_id for h in search.whoosh_search(tmp_path, "castor")} == {"old", "new"}
    only_tg = search.whoosh_search(tmp_path, "castor", filters={"eq": {"platform": "telegram"}})
    assert [h.doc_id for h in only_tg] == ["new"]


# -- fournisseur -------------------------------------------------------------------


@pytest.fixture
def make(tmp_path, plugin):
    created = []

    def _make(**kw):
        p = plugin.WhooshMemoryProvider()
        p.initialize(kw.pop("session", "s"), hermes_home=str(tmp_path), **kw)
        created.append(p)
        return p

    yield _make
    for p in created:
        p.shutdown()


def _call(p, tool, **args):
    return json.loads(p.handle_tool_call(tool, args))


GROUP = dict(platform="telegram", chat_id="-100", chat_name="Famille", chat_type="group",
             gateway_session_key="agent:main:telegram:group:-100")
DM_DAVID = dict(platform="telegram", chat_id="42", chat_type="dm", user_id="42",
                user_name="David", gateway_session_key="agent:main:telegram:dm:42")
DM_PAUL = dict(platform="telegram", chat_id="77", chat_type="dm", user_id="77",
               user_name="Paul", gateway_session_key="agent:main:telegram:dm:77")


def test_turns_carry_platform_chat_author_and_date(make):
    group = make(**GROUP)
    group.on_turn_start(1, "x", author_id="77", author_name="Paul")
    group.sync_turn("Le barbecue est samedi chez Paul", "Noté",
                    turn_author={"id": "77", "name": "Paul", "is_bot": False})
    group.on_session_end([])
    hit = _call(group, "whoosh_search", query="barbecue")["results"][0]
    assert hit["platform"] == "telegram" and hit["chat"] == "Famille" and hit["author"] == "Paul"
    assert hit["date"] == time.strftime("%Y-%m-%d", time.gmtime())
    assert hit["title"] == "Famille — Paul"
    # Depuis une autre conversation (la conversation en cours n'est jamais rappelée).
    recalled = group.prefetch("quand est le barbecue ?", session_id="autre")
    assert "(" in recalled and "said" in recalled  # libellé date · chat · auteur


def test_group_never_sees_private_conversations(make):
    dm = make(session="dm", **DM_DAVID)
    dm.sync_turn("Mon code de portail est 4521", "Noté", turn_author={"id": "42", "name": "David"})
    dm.on_session_end([])
    group = make(session="g", **GROUP)
    group.save_config({"admin_user_ids": "42"}, group._hermes_home)
    group.on_turn_start(1, "x", author_id="42", author_name="David")  # même l'admin
    assert "4521" not in group.prefetch("quel est le code du portail ?")
    assert _call(group, "whoosh_search", query="portail")["results"] == []
    doc_id = _call(dm, "whoosh_search", query="portail")["results"][0]["doc_id"]
    assert "error" in _call(group, "whoosh_open", id=doc_id)
    assert "error" in _call(group, "whoosh_forget", id=doc_id)


def test_other_user_sees_only_his_own_history(make):
    david = make(session="d", **DM_DAVID)
    david.sync_turn("Le NAS s'appelle castor", "ok", turn_author={"id": "42", "name": "David"})
    david.on_session_end([])
    paul = make(session="p", **DM_PAUL)
    paul.sync_turn("Mon vélo est rouge", "ok", turn_author={"id": "77", "name": "Paul"})
    paul.on_session_end([])
    assert _call(paul, "whoosh_search", query="castor")["results"] == []
    assert _call(paul, "whoosh_search", query="vélo")["results"][0]["author"] == "Paul"
    # David, déclaré admin, retrouve tout en privé
    david.save_config({"admin_user_ids": "42"}, david._hermes_home)
    assert _call(david, "whoosh_search", query="vélo")["results"]


def test_recall_scope_all_disables_rules(make):
    dm = make(session="d", **DM_DAVID)
    dm.sync_turn("Le NAS s'appelle castor", "ok", turn_author={"id": "42", "name": "David"})
    dm.on_session_end([])
    paul = make(session="p", **DM_PAUL)
    assert _call(paul, "whoosh_search", query="castor")["results"] == []
    paul.save_config({"recall_scope": "all"}, paul._hermes_home)
    assert _call(paul, "whoosh_search", query="castor")["results"]


def test_search_filters_platform_author_dates_and_chat(make):
    cli = make(session="c", platform="cli")
    cli.sync_turn("réunion ERP lundi", "ok")
    cli.on_session_end([])
    group = make(session="g", **GROUP)
    group.sync_turn("réunion parents d'élèves", "ok", turn_author={"id": "77", "name": "Paul"})
    group.on_session_end([])
    assert len(_call(cli, "whoosh_search", query="réunion")["results"]) == 2  # admin local
    assert [r["platform"] for r in
            _call(cli, "whoosh_search", query="réunion", platform="telegram")["results"]] == [
        "telegram"]
    assert [r["author"] for r in
            _call(cli, "whoosh_search", query="réunion", author="paul")["results"]] == ["Paul"]
    today = time.strftime("%Y-%m-%d", time.gmtime())
    assert len(_call(cli, "whoosh_search", query="réunion", since=today)["results"]) == 2
    assert _call(cli, "whoosh_search", query="réunion", until="2020-01-01")["results"] == []
    assert len(_call(cli, "whoosh_search", query="réunion", this_chat=True)["results"]) == 1


def test_memory_entries_are_global(make):
    cli = make(platform="cli")
    cli.on_memory_write("add", "user", "Préfère le français")
    cli.on_session_end([])
    hit = _call(cli, "whoosh_search", query="français")["results"][0]
    assert hit["platform"] == "cli"
    doc = _call(cli, "whoosh_open", id=hit["doc_id"])
    assert doc["meta"]["scope"] == "global"


def test_author_by_hermes_hash_and_no_raw_id_shown(make, plugin):
    import hashlib

    def h(i):
        return "user_" + hashlib.sha256(i.encode()).hexdigest()[:12]

    david = make(session="d", **DM_DAVID)
    david.sync_turn("le vélo électrique est au garage", "ok")
    david.on_session_end([])
    paul = make(session="p", **{k: v for k, v in DM_PAUL.items() if k != "user_name"})
    paul.sync_turn("mon vélo de course est chez le réparateur", "ok")
    paul.on_session_end([])
    # Avec privacy.redact_pii, le modèle ne voit que user_<empreinte> : elle doit filtrer.
    mine = _call(david, "whoosh_search", query="vélo", author=h("42"))["results"]
    assert [r["author"] for r in mine] == ["David"]
    # L'empreinte d'un autre utilisateur ne passe pas la règle de visibilité.
    assert _call(david, "whoosh_search", query="vélo", author=h("77"))["results"] == []
    assert _call(david, "whoosh_search", query="vélo", author="user_000000000000")["results"] == []
    cli = make(session="c", platform="cli")  # admin local : voit tout
    got = _call(cli, "whoosh_search", query="vélo", author=h("77"))["results"]
    assert len(got) == 1
    assert got[0]["author"] == h("77")  # sans nom : l'empreinte, jamais « 77 »
    assert "77" not in json.dumps(got[0]["author"])
