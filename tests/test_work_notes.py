"""Notes en cours de travail (façon Hindsight Thoughts)."""

from __future__ import annotations

import json
import time

from whoosh_memory import notes
from whoosh_memory.notes import WorkNotes, read_log


def _fake_search(items):
    return lambda query: items


ITEMS = [
    {"id": "explicit:a", "source": "memory", "rank_in_source": 1, "raw_score": 3.0,
     "text": "- [memory] Le serveur proxmox se sauvegarde sur le NAS Synology. Fin."},
    {"id": "explicit:b", "source": "memory", "rank_in_source": 2, "raw_score": 1.0,
     "text": "- [memory] proxmox mentionné en passant."},
    {"id": "faq:1", "source": "faq", "rank_in_source": 1, "raw_score": 2.0,
     "text": "- [faq] Recette de crêpes."},
]


def test_check_picks_relevant_new_memories(tmp_path):
    votes = []
    wn = WorkNotes(session_id="s", search=_fake_search(ITEMS),
                   feedback=lambda i, v: votes.append((i, v)), log_path=tmp_path / "n.jsonl")
    found = wn.check_now("request", "sauvegarde du serveur proxmox sur le NAS")
    assert [n["id"] for n in found] == ["explicit:a"]  # b : trop faible ; faq : hors sujet
    assert "NAS Synology" in found[0]["quote"]
    text = wn.take_ready()
    assert "[whoosh note #1]" in text and "explicit:a" in text
    assert wn.take_ready() == ""
    assert wn.check_now("work", "sauvegarde serveur proxmox NAS") == []  # jamais deux fois
    assert wn.read_verdicts("Fait.\nnote #1: used") == [(1, "used")]
    assert votes == [("explicit:a", "used")]
    log = read_log(tmp_path / "n.jsonl")
    assert log[0]["verdict"] == "used" and log[0]["moment"] == "request"


def test_recalled_and_outdated_are_skipped(tmp_path):
    wn = WorkNotes(session_id="s", search=_fake_search(ITEMS), feedback=None,
                   log_path=tmp_path / "n.jsonl")
    wn.note_recalled("Notes...\n- [explicit:a] déjà là")
    assert wn.check_now("request", "sauvegarde serveur proxmox NAS Synology") == []
    wn2 = WorkNotes(session_id="t", search=_fake_search(ITEMS), feedback=None,
                    log_path=tmp_path / "n.jsonl")
    wn2.check_now("request", "sauvegarde serveur proxmox NAS")
    wn2.take_ready()
    wn2.read_verdicts("note #1 — outdated")
    assert "explicit:a" in wn2._outdated


def test_budget_per_turn(tmp_path):
    many = [{"id": f"m:{i}", "source": f"s{i}", "rank_in_source": 1, "raw_score": 1.0,
             "text": "serveur proxmox sauvegarde NAS"} for i in range(5)]
    wn = WorkNotes(session_id="s", search=_fake_search(many), feedback=None,
                   log_path=tmp_path / "n.jsonl", max_per_turn=2)
    assert len(wn.check_now("request", "serveur proxmox sauvegarde")) == 2
    wn.take_ready()
    assert wn.check_now("work", "serveur proxmox sauvegarde") == []  # budget du tour épuisé
    wn.on_request("nouvelle demande")
    assert len(wn.check_now("request", "serveur proxmox sauvegarde")) == 2


def test_hook_appends_notes_after_work_batch(tmp_path):
    wn = WorkNotes(session_id="sess-1", search=_fake_search(ITEMS), feedback=None,
                   log_path=tmp_path / "n.jsonl")
    notes.attach("sess-1", wn)
    try:
        assert notes.transform_tool_result("terminal", {"cmd": "ls"}, "ok", "autre") is None
        for _ in range(4):
            assert notes.transform_tool_result("terminal", {"cmd": "vzdump proxmox NAS"},
                                               "out", "sess-1") is None
        fifth = notes.transform_tool_result("terminal", {"cmd": "vzdump serveur proxmox NAS"},
                                            "out", "sess-1")  # 5e action : un contrôle part
        for _ in range(50):
            if wn._ready or fifth:
                break
            time.sleep(0.02)
        out = fifth or notes.transform_tool_result("read_file", {"path": "/x"}, "contenu", "sess-1")
        assert out.startswith(("out", "contenu")) and "[whoosh note #1]" in out
        assert notes.transform_tool_result("whoosh_search", {}, "r", "sess-1") is None
    finally:
        notes.detach("sess-1")


def test_provider_notes_end_to_end(tmp_path, plugin):
    p = plugin.WhooshMemoryProvider()
    p.initialize("s1", hermes_home=str(tmp_path), platform="cli")
    p._flush()
    p.handle_tool_call("whoosh_add", {"content": "Le serveur proxmox se sauvegarde chaque nuit "
                                                 "sur le NAS Synology du garage."})
    p.save_config({"work_notes": True}, p._hermes_home)
    p.shutdown()
    p = plugin.WhooshMemoryProvider()
    p.initialize("s2", hermes_home=str(tmp_path), platform="cli")
    assert "whoosh note #N" in p.system_prompt_block()
    p.on_turn_start(1, "configure la sauvegarde du serveur proxmox vers le NAS")
    for _ in range(100):
        if p._notes._ready:
            break
        time.sleep(0.02)
    import sys

    hook = sys.modules[type(p._notes).__module__]  # le module tel que Hermes l'a chargé
    out = hook.transform_tool_result("terminal", {"cmd": "ls"}, "{}", "s2")
    assert out and "Synology" in out and "<b" not in out
    p.sync_turn("configure…", "C'est fait.\nnote #1: used", session_id="s2")
    assert p._feedback.weight(p._notes._sent[1]["id"]) == 1.05
    log = json.loads((tmp_path / "whoosh-memory" / "notes.jsonl").read_text().splitlines()[-1])
    assert log["type"] == "verdict" and log["verdict"] == "used"
    p.shutdown()
    assert hook._ACTIVE.get("s2") is None
