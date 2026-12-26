"""Gouvernance (étape 3) : export / import, explorateur, épinglage, oubli complet, conservation."""

from __future__ import annotations

import json
import time

import pytest

from whoosh_memory import governance
from whoosh_memory.facts import FactStore
from whoosh_memory.feedback import FeedbackStore
from whoosh_memory.tools import whoosh_add, whoosh_open

pytest.importorskip("whoosh")


def _seed(data_dir):
    index = str(data_dir / "index")
    now = int(time.time())
    whoosh_add(index, id="turn:s1:a", path="session:s1", title="cli", type="session_turn",
               content="Le serveur Proxmox a 32 Go.",
               meta={"session_id": "s1", "scope": "cli:s1", "created_at": now - 100 * 86400})
    whoosh_add(index, id="explicit:n1", path="explicit:n1", title="Note", type="explicit",
               content="Rappeler Zoé jeudi.", meta={"created_at": now})
    store = FactStore(data_dir / "facts.db")
    store.upsert({"text": "Le serveur Proxmox a 32 Go de mémoire.", "kind": "fact",
                  "subject": "proxmox", "attribute": "mémoire", "certainty": "stated"},
                 sources=["turn:s1:a"], meta={"scope": "cli:s1"})
    FeedbackStore(data_dir / "feedback.json").set_pinned("explicit:n1", True)


def test_export_then_import_roundtrip(tmp_path):
    src, dst = tmp_path / "src", tmp_path / "dst"
    _seed(src)
    lines = list(governance.export_lines(src, plugin_version="9.9.9"))
    header = json.loads(lines[0])
    assert header["format"] == governance.FORMAT and header["version"] == governance.VERSION
    kinds = [json.loads(line)["record"] for line in lines[1:]]
    assert kinds.count("doc") == 2 and kinds.count("fact") == 1 and kinds.count("feedback") == 1
    counts = governance.import_lines(dst, lines)
    assert counts == {"docs": 2, "facts": 1, "entities": 0, "feedback": 1,
                      "skipped": 0}
    assert whoosh_open(str(dst / "index"), id="turn:s1:a")["meta"]["session_id"] == "s1"
    imported = FactStore(dst / "facts.db").active()[0]
    assert imported["sources"] == ["turn:s1:a"] and imported["kind"] == "fact"
    assert FeedbackStore(dst / "feedback.json").pinned() == {"explicit:n1"}
    # Importer deux fois ne double rien.
    governance.import_lines(dst, lines)
    assert governance.list_docs(dst)["total"] == 2
    assert len(FactStore(dst / "facts.db").active()) == 1


def test_import_refuses_other_formats(tmp_path):
    with pytest.raises(ValueError):
        governance.import_lines(tmp_path, ['{"format": "autre"}'])
    with pytest.raises(ValueError):
        governance.import_lines(tmp_path, [json.dumps({"format": governance.FORMAT,
                                                       "version": 99})])


def test_explorer_filters_and_pages(tmp_path):
    _seed(tmp_path)
    page = governance.list_docs(tmp_path, pinned={"explicit:n1"})
    assert page["total"] == 2 and page["docs"][0]["id"] == "explicit:n1"  # plus récent d'abord
    assert page["docs"][0]["pinned"] and page["types"] == {"session_turn": 1, "explicit": 1}
    assert governance.list_docs(tmp_path, query="proxmox")["total"] == 1
    assert governance.list_docs(tmp_path, doc_type="explicit")["docs"][0]["text"].startswith("Rapp")


def test_retention_spares_pinned_and_recent(tmp_path):
    _seed(tmp_path)
    assert governance.purge_older_turns(tmp_path, 30, keep={"turn:s1:a"}) == 0
    assert governance.purge_older_turns(tmp_path, 30) == 1
    assert governance.list_docs(tmp_path)["total"] == 1
    # Le fait reste, même si son tour source a été purgé.
    assert len(FactStore(tmp_path / "facts.db").active()) == 1


def test_pin_boosts_ranking():
    class H:
        def __init__(self, doc_id, score):
            self.doc_id, self.score = doc_id, score

    import tempfile
    from pathlib import Path

    store = FeedbackStore(Path(tempfile.mkdtemp()) / "feedback.json")
    store.set_pinned("b", True)
    assert [h.doc_id for h in store.apply([H("a", 1.0), H("b", 0.8)])] == ["b", "a"]
    store.set_pinned("b", False)
    assert [h.doc_id for h in store.apply([H("a", 1.0), H("b", 0.8)])] == ["a", "b"]
