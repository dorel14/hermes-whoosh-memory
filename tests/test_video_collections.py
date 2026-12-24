"""Collections de vidéos (``media: videos``) et outil MCP propre à une collection."""

from __future__ import annotations

import json

import pytest

from whoosh_memory import photo_index, photo_jobs, vision
from whoosh_memory.collections import CollectionError, Collections, describe_variant

SCHEMA = {"action": "ce qui se passe", "description_courte": "une phrase"}


@pytest.fixture
def videos(tmp_path):
    root = tmp_path / "allowed" / "lina-videos"
    root.mkdir(parents=True)
    (root / "danse.mp4").write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"x" * 100)
    (root / "salut.gif").write_bytes(b"GIF89a" + b"y" * 100)
    (root / "photo.jpg").write_bytes(b"\xff\xd8" + b"z" * 100)
    return root


@pytest.fixture
def colls(tmp_path):
    return Collections(tmp_path / "store", allowed_roots=[tmp_path / "allowed"])


def test_video_collection_defaults_and_tool(colls, videos):
    entry = colls.create("lina-videos", description="Vidéos de Lina", paths=[str(videos)],
                         kind="photos", schema=SCHEMA, media="videos",
                         vision_tool="analyze_animation_json")
    assert entry["media"] == "videos" and entry["vision_tool"] == "analyze_animation_json"
    assert ".mp4" in entry["extensions"] and ".jpg" not in entry["extensions"]
    files = sorted(p.rsplit("/", 1)[-1] for p, _ in colls._iter_files(colls.get("lina-videos")))
    assert files == ["danse.mp4", "salut.gif"]


def test_update_tool_changes_variant_and_can_reset(colls, videos):
    colls.create("lina", description="Photos", paths=[str(videos)], kind="photos", schema=SCHEMA)
    before = describe_variant(colls.get("lina"))
    entry = colls.update("lina", vision_tool="analyze_animation_json", media="videos")
    assert describe_variant(entry) != before  # changer d'outil relance les descriptions
    entry = colls.update("lina", vision_tool="")
    assert "vision_tool" not in entry and describe_variant(entry) == before
    with pytest.raises(CollectionError):
        colls.update("lina", media="films")


def test_media_rejected_outside_photos(colls, videos):
    colls.create("docs", description="Docs", paths=[str(videos)])
    with pytest.raises(CollectionError):
        colls.update("docs", vision_tool="x")


def test_load_video_sends_raw_bytes_and_caps_size(videos):
    raw, mime = vision.load_video(videos / "danse.mp4")
    assert raw == (videos / "danse.mp4").read_bytes() and mime == "video/mp4"
    assert vision.load_video(videos / "salut.gif")[1] == "image/gif"
    with pytest.raises(vision.VisionError, match="trop lourde"):
        vision.load_video(videos / "danse.mp4", max_mb=0.00001)
    with pytest.raises(vision.VisionError):
        vision.load_video(videos / "photo.jpg")


class FakeBackend:
    name = "mcp"
    accepts_prompt = True

    def __init__(self):
        self.calls = []

    def describe_raw(self, image, mime, *, prompt, json_schema=None, path=""):
        self.calls.append((mime, len(image), path))
        return {"action": "danse", "description_courte": "Lina danse"}, "fake"


def test_describer_uses_collection_tool_and_raw_video(monkeypatch, videos):
    backend = FakeBackend()
    seen = {}

    def build(config, home):
        seen.update(config)
        return backend

    monkeypatch.setattr(vision, "build_backend", build)
    config = {"vision_backend": "mcp", "vision_mcp_tool": "analyze_image_json",
              "vision_mcp_image_arg": "image_base64"}
    entry = {"media": "videos", "vision_tool": "analyze_animation_json", "prompt": ""}
    describe, notes = photo_jobs.make_describer(config, None, entry)
    assert describe is not None and notes == []
    # Outil de la collection ; argument image redétecté (video_base64), pas celui des réglages.
    assert seen["vision_mcp_tool"] == "analyze_animation_json"
    assert seen["vision_mcp_image_arg"] == ""
    payload, _model = describe(str(videos / "danse.mp4"), [])
    assert backend.calls[0][0] == "video/mp4"
    assert backend.calls[0][1] == (videos / "danse.mp4").stat().st_size
    assert json.dumps(payload)


def test_videos_need_an_mcp_backend(monkeypatch):
    class Hermes:
        name = "hermes"

    monkeypatch.setattr(vision, "build_backend", lambda config, home: Hermes())
    describe, notes = photo_jobs.make_describer({"vision_backend": "hermes"}, None,
                                                {"media": "videos"})
    assert describe is None and "serveur MCP" in notes[0]
    describe, notes = photo_jobs.make_describer({"vision_backend": "hermes"}, None,
                                                {"vision_tool": "x"})
    assert describe is not None and "ignoré" in notes[0]


def test_default_extensions_by_media():
    assert photo_index.default_extensions("videos") == sorted(photo_index.VIDEO_EXTENSIONS)
    assert ".jpg" in photo_index.default_extensions()


def test_video_collection_scan_indexes_videos(colls, videos):
    colls.create("lina-videos", description="Vidéos de Lina", paths=[str(videos)],
                 kind="photos", schema=SCHEMA, media="videos")
    seen = []

    def describe(path, fields):
        seen.append(path.rsplit("/", 1)[-1])
        return json.dumps({"action": "danse", "description_courte": "Lina danse"}), "fake"

    colls.scan("lina-videos", describe=describe)
    assert sorted(seen) == ["danse.mp4", "salut.gif"]
    hits = colls.search("danse", names=["lina-videos"])
    assert "danse.mp4" in json.dumps(hits) and "salut.gif" in json.dumps(hits)
