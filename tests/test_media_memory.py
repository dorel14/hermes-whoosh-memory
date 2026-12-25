"""Mémoire visuelle : médias reçus par l'agent."""

from __future__ import annotations

import json

import pytest

from whoosh_memory import media

pytest.importorskip("agent.memory_provider")


def _home(tmp_path):
    cache = tmp_path / "cache" / "images"
    cache.mkdir(parents=True)
    (tmp_path / "cache" / "videos").mkdir()
    (tmp_path / "whoosh-memory").mkdir()
    return cache


def test_received_only_takes_existing_files_from_hermes_cache(tmp_path):
    cache = _home(tmp_path)
    (cache / "img_1.jpg").write_bytes(b"\xff\xd8plage")
    outside = tmp_path / "secret.jpg"
    outside.write_bytes(b"x")
    text = (f"regarde [image: {cache / 'img_1.jpg'}] et {outside} et "
            f"{cache / 'absente.png'} et {cache / '..' / '..' / 'secret.jpg'}")
    assert media.received(text, tmp_path) == [(cache / "img_1.jpg").resolve()]


def test_copy_is_deduplicated_and_removable(tmp_path):
    cache = _home(tmp_path)
    src = cache / "a.gif"
    src.write_bytes(b"GIF89a")
    one = media.store_copy(src, tmp_path / "data", max_video_mb=9)
    two = media.store_copy(src, tmp_path / "data", max_video_mb=9)
    assert one["id"] == two["id"] and one["kind"] == "video" and one["path"].exists()
    assert media.remove_copy(one["id"], tmp_path / "data") == 1 and not one["path"].exists()
    assert media.remove_copy("media:../../etc", tmp_path / "data") == 0


@pytest.fixture
def make(tmp_path, plugin):
    made = []

    def build(mode="auto", **kw):
        exists = (tmp_path / "cache").exists()
        cache = tmp_path / "cache" / "images" if exists else _home(tmp_path)
        (tmp_path / "whoosh-memory" / "config.json").write_text(json.dumps({"media_memory": mode}))
        p = plugin.WhooshMemoryProvider()
        p.initialize("s1", hermes_home=str(tmp_path), **kw)
        p._media_describer = lambda path, fields: (json.dumps({
            "description": "Une plage au coucher du soleil", "personnes": "deux enfants",
            "lieu": "Granville", "texte_visible": "", "mots_cles": ["plage", "été"]}), "fake-vlm")
        made.append(p)
        return p, cache

    yield build
    for p in made:
        p.shutdown()


def _search(p, q):
    return json.loads(p.handle_tool_call("whoosh_search", {"query": q}))["results"]


def test_auto_mode_keeps_and_describes_with_conversation_visibility(make, tmp_path):
    p, cache = make("auto", platform="telegram", chat_type="group", chat_id="-100",
                    chat_name="Famille", user_id="42", user_name="Marie")
    photo = cache / "img_9.jpg"
    photo.write_bytes(b"\xff\xd8 plage")
    p.sync_turn(f"Regarde ! [image: {photo}]", "Superbe.", session_id="s1",
                turn_author={"id": "42", "name": "Marie"})
    p._flush()
    hits = _search(p, "plage coucher soleil Granville")
    assert hits and hits[0]["doc_id"].startswith("media:")
    doc = json.loads(p.handle_tool_call("whoosh_open", {"id": hits[0]["doc_id"]}))
    assert "Marie" in doc["content"] and "Famille" in doc["content"]
    copy = next((tmp_path / "whoosh-memory" / "media").glob("*.jpg"))
    photo.unlink()  # Hermes vide son cache : la copie reste
    assert copy.exists()
    # Une autre conversation ne le voit pas.
    other, _ = make("auto", platform="telegram", chat_type="group", chat_id="-200",
                    chat_name="Autre", user_id="42", user_name="Marie")
    assert not any(h["doc_id"].startswith("media:") for h in _search(other, "plage Granville"))
    # Oublier supprime aussi la copie.
    assert json.loads(p.handle_tool_call("whoosh_forget", {"id": hits[0]["doc_id"]}))["removed"]
    assert not copy.exists()


def test_tool_mode_keeps_only_on_request(make):
    p, cache = make("tool", platform="cli")
    clip = cache.parent / "videos" / "clip.mp4"
    clip.write_bytes(b"\x00\x00\x00 ftypmp4")
    p.prefetch(f"voici une vidéo {clip}")
    p.sync_turn(f"voici une vidéo {clip}", "ok", session_id="s1")
    p._flush()
    assert not any(h["doc_id"].startswith("media:") for h in _search(p, "vidéo"))
    assert "whoosh_media_keep" in {t["name"] for t in p.get_tool_schemas()}
    out = json.loads(p.handle_tool_call("whoosh_media_keep", {"note": "anniversaire de Léo"}))
    assert out["kept"][0]["kind"] == "video"
    assert any(h["doc_id"].startswith("media:") for h in _search(p, "anniversaire Léo"))


def test_off_by_default(tmp_path, plugin):
    p = plugin.WhooshMemoryProvider()
    p.initialize("s", hermes_home=str(tmp_path), platform="cli")
    try:
        assert "whoosh_media_keep" not in {t["name"] for t in p.get_tool_schemas()}
    finally:
        p.shutdown()
