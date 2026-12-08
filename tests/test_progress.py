"""Avancement des indexations (fichiers progress/*.json lus par le dashboard)."""

from __future__ import annotations

import json
import time

from whoosh_memory.progress import STALE_AFTER, Progress, read_all


def test_progress_lifecycle(tmp_path):
    p = Progress(tmp_path, "collection-Lina Photos", "Collection lina")
    assert p.path.name == "collection-lina-photos.json"
    p.start(3, unit="photos")
    p.step(current="a.jpg")
    p.step(current="b.jpg")
    state = json.loads(p.path.read_text())
    assert state["state"] == "running" and state["total"] == 3
    p.finish({"described": 2})
    [job] = read_all(tmp_path)
    assert job["state"] == "done" and job["done"] == 2 and job["result"] == {"described": 2}


def test_stale_and_order(tmp_path):
    old = Progress(tmp_path, "old", "Ancienne")
    old.start(10)
    Progress(tmp_path, "done", "Finie").start(1).finish({})
    jobs = read_all(tmp_path, now=time.time() + STALE_AFTER + 1)
    assert [j["job"] for j in jobs] == ["old", "done"] and jobs[0]["state"] == "stale"
    Progress(None, "x", "rien").start(1)  # sans dossier : aucune écriture, aucune erreur
    assert read_all(tmp_path / "absent") == []


def test_scans_report_progress(tmp_path):
    from whoosh_memory.collections import Collections

    docs = tmp_path / "allowed" / "docs"
    docs.mkdir(parents=True)
    for n in range(3):
        (docs / f"{n}.md").write_text(f"note {n}", encoding="utf-8")
    colls = Collections(tmp_path / "store", allowed_roots=[tmp_path / "allowed"])
    colls.create("docs", description="d", paths=[str(docs)])
    colls.scan("docs", progress=Progress(tmp_path, "collection-docs", "Collection docs"))
    [job] = read_all(tmp_path)
    assert job["state"] == "done" and job["done"] == 3 and job["result"]["indexed"] == 3


def test_skills_scan_reports_progress(tmp_path):
    from whoosh_memory.skills_index import SkillsIndex

    root = tmp_path / "skills" / "demo"
    root.mkdir(parents=True)
    (root / "SKILL.md").write_text("---\nname: demo\ndescription: d\n---\n# Demo\ntexte\n",
                                   encoding="utf-8")
    index = SkillsIndex(tmp_path / "idx", lambda: [tmp_path / "skills"], disabled=lambda: set())
    index.scan(progress=Progress(tmp_path, "skills", "Index des skills"))
    [job] = read_all(tmp_path)
    assert job["state"] == "done" and job["total"] == 1 and job["result"]["indexed"] == 1


def test_progress_is_broadcast_to_connected_clients(tmp_path, monkeypatch):
    import sys
    import types

    sent = []
    fake = types.ModuleType("hermes_cli.plugin_events")
    fake.broadcast_plugin_event = lambda plugin, event, payload=None: sent.append(
        (plugin, event, payload))
    pkg = sys.modules.get("hermes_cli") or types.ModuleType("hermes_cli")
    monkeypatch.setitem(sys.modules, "hermes_cli", pkg)
    monkeypatch.setitem(sys.modules, "hermes_cli.plugin_events", fake)
    p = Progress(tmp_path, "skills", "Index des skills").start(2)
    p.finish({"indexed": 2})
    assert [e[:2] for e in sent] == [("whoosh-memory", "progress")] * 2
    assert sent[-1][2] == {"job": "skills", "state": "done", "done": 0, "total": 2}
