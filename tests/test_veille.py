"""Index de veille : URL canonique, mise à jour, fraîcheur, filtres, purge, concurrence."""

from __future__ import annotations

import threading
import time

import pytest

from whoosh_memory.veille_index import VeilleIndex, normalize_url, parse_date

DAY = 86400
NOW = 1_795_000_000  # horodatage fixe (novembre 2026)


@pytest.fixture
def ix(tmp_path):
    return VeilleIndex(tmp_path / "veille", half_life_days=30)


def _add(ix, url, title, summary="", *, now=NOW, **kw):
    return ix.add(url=url, title=title, summary=summary or title, now=now, **kw)


def test_normalize_url():
    assert (
        normalize_url("HTTPS://www.Example.com/a/?utm_source=x&b=2&fbclid=1#top")
        == "https://example.com/a?b=2"
    )
    assert normalize_url("example.com") == "https://example.com/"
    with pytest.raises(ValueError):
        normalize_url("ftp://x")
    with pytest.raises(ValueError):
        normalize_url("")


def test_parse_date():
    assert parse_date("2026-11-20") == parse_date("2026-11-20T00:00:00Z")
    assert parse_date("") is None and parse_date("n'importe quoi") is None
    assert parse_date(123) == 123.0


def test_same_url_updates_and_counts(ix):
    first = _add(ix, "https://ex.com/a", "LLM sur Raspberry Pi", topics=["IA"])
    again = ix.add(
        url="https://www.ex.com/a/?utm_medium=rss", title="", summary="",
        key_points=["4 bits", "llama.cpp"], topics="edge", now=NOW + DAY,
    )
    assert first["created"] and not again["created"]
    assert again["id"] == first["id"] and again["seen_count"] == 2
    item = ix.get(url="https://ex.com/a")
    assert item["title"] == "LLM sur Raspberry Pi"
    assert item["topics"] == ["ia", "edge"] and item["key_points"] == ["4 bits", "llama.cpp"]
    assert ix.stats()["documents"] == 1


def test_title_or_summary_required(ix):
    with pytest.raises(ValueError):
        ix.add(url="https://ex.com/x", title="", summary="", now=NOW)


def test_fresh_items_rank_first(ix):
    _add(ix, "https://old.com/a", "Modèles quantifiés : ancien article",
         published_at=NOW - 200 * DAY, now=NOW - 150 * DAY)
    _add(ix, "https://new.com/a", "Modèles quantifiés sur ARM", published_at=NOW - 2 * DAY)
    results = ix.search("modèles quantifiés", now=NOW)
    assert [r["source"] for r in results] == ["new.com", "old.com"]
    assert results[0]["score"] > 10 * results[1]["score"]


def test_filters_and_recent_listing(ix):
    _add(ix, "https://a.com/1", "ERP et IA", topics=["erp", "ia"], now=NOW - 40 * DAY)
    _add(ix, "https://b.com/2", "Pi 5 et NPU", topics=["raspberry"], now=NOW - 1 * DAY)
    assert [r["source"] for r in ix.search(topics=["erp"], now=NOW)] == ["a.com"]
    assert [r["source"] for r in ix.search("erp ia npu", since_days=7, now=NOW)] == ["b.com"]
    assert [r["source"] for r in ix.search(now=NOW)] == ["b.com", "a.com"]  # plus récent d'abord


def test_accents_and_snippet(ix):
    _add(ix, "https://c.com/1", "Sécurité des agents", "La sécurité des agents IA évolue vite.")
    hit = ix.search("securite", now=NOW)[0]
    assert hit["source"] == "c.com" and "agents" in hit["snippet"]


def test_purge_and_delete(ix):
    _add(ix, "https://old.com/a", "Vieux", now=NOW - 400 * DAY)
    _add(ix, "https://new.com/a", "Neuf")
    assert ix.purge(180, now=NOW) == 1
    assert ix.purge(0, now=NOW) == 0
    assert ix.delete(url="https://new.com/a") == 1
    assert ix.stats()["documents"] == 0


def test_two_writers_wait_for_the_lock(tmp_path):
    a = VeilleIndex(tmp_path / "veille")
    b = VeilleIndex(tmp_path / "veille")  # 2e instance (ex. cron et session principale)
    writer = a._ix.writer()
    released = threading.Event()

    def release():
        time.sleep(0.3)
        writer.commit()
        released.set()

    threading.Thread(target=release).start()
    assert b.add(url="https://x.com", title="Concurrence", summary="ok", now=NOW)["created"]
    assert released.is_set()


# -- collections de veille (0.12) ------------------------------------------------


def test_veille_collection_lifecycle(tmp_path):
    from whoosh_memory.collections import CollectionError, Collections

    colls = Collections(tmp_path / "store", allowed_roots=[tmp_path])
    entry = colls.create("tendances", description="Tendances IA", kind="veille",
                         settings={"max_age_days": 1, "prefetch": "oui"})
    assert entry["kind"] == "veille" and entry["recall"] is False
    assert entry["settings"]["prefetch"] is True and entry["settings"]["half_life_days"] == 30.0
    with pytest.raises(CollectionError, match="dossier"):
        colls.create("autre", description="d", kind="veille", paths=[str(tmp_path)])
    with pytest.raises(CollectionError, match="inconnu"):
        colls.update("tendances", settings={"couleur": 1})
    with pytest.raises(CollectionError, match="whoosh_veille_add"):
        colls.add("tendances", title="t", content="c")
    veille = colls.veille("tendances")
    veille.add(url="https://ex.com/vieux", title="Ancien", summary="Vieille annonce.",
               published_at="2020-01-01")
    veille.add(url="https://ex.com/neuf", title="Moondream 3", summary="Modèle de vision léger.")
    hits = colls.search("vision", names=["tendances"])
    assert hits[0]["kind"] == "veille" and hits[0]["url"] == "https://ex.com/neuf"
    stats = colls.scan("tendances")  # purge : fiches non revues depuis max_age_days
    assert stats["purged"] == 0 and stats["documents"] == 2
    import time as _time

    assert colls.veille("tendances").purge(1, now=_time.time() + 3 * 86400) == 2
    summary = colls.summary("tendances")
    assert summary["documents"] == 0 and summary["kind"] == "veille"
    colls.update("tendances", settings={"half_life_days": 7})
    assert colls.get("tendances")["settings"]["half_life_days"] == 7.0
    assert colls.veille("tendances").half_life_days == 7.0
    with pytest.raises(CollectionError, match="veille"):
        colls.update("tendances", add_paths=[str(tmp_path)])


def test_legacy_veille_index_is_adopted(plugin, tmp_path):
    """Avant 0.12 : <données>/veille + réglages veille_* → collection « veille »."""
    import json as _json

    from whoosh_memory.veille_index import VeilleIndex

    data = tmp_path / "whoosh-memory"
    VeilleIndex(data / "veille").add(url="https://ex.com/a", title="Proxmox 9",
                                     summary="Nouveau noyau.")
    (data / "config.json").write_text(_json.dumps({"veille_prefetch": True,
                                                   "veille_half_life_days": 10}))
    p = plugin.WhooshMemoryProvider()
    p.initialize("s", hermes_home=str(tmp_path), platform="cli")
    entry = p._collections.get("veille")
    assert entry["kind"] == "veille" and entry["settings"]["prefetch"] is True
    assert entry["settings"]["half_life_days"] == 10.0
    assert not (data / "veille").exists()
    res = _json.loads(p.handle_tool_call("whoosh_veille_search", {"query": "proxmox"}))
    assert res["results"][0]["title"] == "Proxmox 9"
    p.shutdown()


def test_veille_target_rules(plugin, tmp_path):
    import json as _json

    def call(p, tool, **args):
        return _json.loads(p.handle_tool_call(tool, args))

    tg = plugin.WhooshMemoryProvider()
    tg.initialize("t", hermes_home=str(tmp_path), platform="telegram")
    refused = call(tg, "whoosh_veille_add", url="https://ex.com/a", title="t", summary="s")
    assert "aucune collection de veille" in refused["error"]  # pas d'admin : pas de création
    tg.shutdown()
    cli = plugin.WhooshMemoryProvider()
    cli.initialize("c", hermes_home=str(tmp_path), platform="cli")
    call(cli, "whoosh_collections", action="create", name="ia", description="IA", kind="veille")
    call(cli, "whoosh_collections", action="create", name="erp", description="ERP", kind="veille")
    ambiguous = call(cli, "whoosh_veille_add", url="https://ex.com/a", title="t", summary="s")
    assert "plusieurs" in ambiguous["error"]
    ok = call(cli, "whoosh_veille_add", url="https://ex.com/a", title="Nouvel ERP",
              summary="Sortie.", collection="erp")
    assert ok["collection"] == "erp"
    res = call(cli, "whoosh_veille_search", query="erp", collections=["erp"])
    assert res["results"][0]["collection"] == "erp"
    assert "inconnue" in call(cli, "whoosh_veille_search", collections=["x"])["error"]
    cli.shutdown()
