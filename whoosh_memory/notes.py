"""Notes en cours de travail : la mémoire parle pendant que l'agent travaille.

Inspiré de « Thoughts » (Hindsight 1.4). Le rappel automatique ne cherche qu'une fois, au message
de l'utilisateur. Les notes suivent aussi le travail de l'agent : à certains **moments**, une
recherche tourne en arrière-plan ; si un souvenir pertinent et nouveau apparaît, une **note** est
ajoutée au résultat de l'outil suivant (hook ``transform_tool_result`` de Hermes), ou au prochain
rappel si le tour est fini.

- **Moments :** un nouveau message de l'utilisateur, puis chaque lot de travail : 5 actions, ou un
  outil en échec. Un seul contrôle tourne par session ; un moment plus récent remplace celui qui
  attend.
- **Contrôle, sans appel à un modèle :** le rappel unifié (mêmes filtres de visibilité, mêmes
  collections privées, mêmes synonymes) sur une requête faite de la demande et du travail récent
  (arguments d'outils, erreurs). Un souvenir n'est retenu que s'il partage au moins deux mots
  significatifs avec la requête, s'il est en tête de sa source, s'il n'a pas déjà été envoyé ni
  injecté par le rappel, et s'il n'a pas été déclaré périmé.
- **Note :** « whoosh note #N », la phrase la plus proche citée, l'id du souvenir pour vérifier.
- **Verdict :** l'agent répond ``note #N: used | known | clear | outdated``. ``used`` et
  ``outdated`` alimentent le score de confiance (``feedback.py``) ; une note périmée n'est plus
  jamais renvoyée dans la session.
- **Journal :** ``whoosh-memory/notes.jsonl`` (notes et verdicts), lu par le dashboard.
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time
import weakref
from pathlib import Path
from typing import Any, Optional

try:  # contrat Hermes : tout travail de fond d'un fournisseur passe par spawn_context_thread
    from agent.memory_provider import spawn_context_thread as _spawn
except ImportError:  # hors de Hermes (outils, tests sans contrat)

    def _spawn(target, *, name: str) -> threading.Thread:  # type: ignore[misc]
        return threading.Thread(target=target, name=name, daemon=True)


logger = logging.getLogger(__name__)

__all__ = ["VERDICTS", "WorkNotes", "attach", "detach", "read_log", "transform_tool_result"]

VERDICTS = ("used", "known", "clear", "outdated")
WORK_BATCH = 5
_VERDICT_RE = re.compile(r"note\s*#\s*(\d+)\s*[:\-–—]\s*(used|known|clear|outdated)\b", re.I)
_WORD_RE = re.compile(r"[\w][\w\-./]{3,}", re.U)
_STOP = frozenset(
    "avec dans pour sans plus mais donc alors cette celui celle sont être avoir fait faire "
    "that this with from have what when where which there their about would could should "
    "true false null none json path file name args result error value type text query".split()
)

# session_id → notes de la session (le hook de Hermes est global au processus).
_ACTIVE: "weakref.WeakValueDictionary[str, WorkNotes]" = weakref.WeakValueDictionary()
_ACTIVE_LOCK = threading.Lock()


def _words(text: str) -> set[str]:
    return {w.lower().strip("./-") for w in _WORD_RE.findall(text or "")
            if w.lower() not in _STOP and not w.isdigit()}


def _quote(text: str, terms: set[str], limit: int = 220) -> str:
    """Phrase du souvenir qui partage le plus de mots avec la requête."""
    body = re.sub(r"<[^>]*>?", "", text or "")  # surlignage des extraits
    body = re.sub(r"^\s*-\s*(\[[^\]]*\]\s*)*(\([^)]*\)\s*)?", "", body)
    sentences = [s.strip() for s in re.split(r"(?<=[.!?»])\s+|\n+", body) if s.strip()]
    if not sentences:
        return body[:limit]
    best = max(sentences, key=lambda s: len(_words(s) & terms))
    return best if len(best) <= limit else best[: limit - 1] + "…"


def _summarize_args(args: Any, limit: int = 160) -> str:
    if isinstance(args, dict):
        parts = [str(v) for v in args.values() if isinstance(v, (str, int, float)) and str(v)]
        text = " ".join(parts)
    else:
        text = str(args or "")
    return text[:limit]


class WorkNotes:
    """État des notes d'une session. ``search(query) -> [{id, source, text, raw_score,
    rank_in_source}]`` est le rappel du fournisseur ; ``feedback(id, verdict)`` son score de
    confiance ; ``log_path`` le journal."""

    def __init__(self, *, session_id: str, search: Any, feedback: Any, log_path: Path,
                 max_per_turn: int = 2, min_shared_words: int = 2) -> None:
        self.session_id = session_id
        self._search = search
        self._feedback = feedback
        self.log_path = Path(log_path)
        self.max_per_turn = max(1, int(max_per_turn))
        self.min_shared = max(1, int(min_shared_words))
        self._lock = threading.Lock()
        self._request = ""
        self._actions: list[str] = []
        self._failed = False
        self._pending_moment: Optional[tuple[str, str]] = None
        self._running = False
        self._ready: list[dict[str, Any]] = []
        self._sent: dict[int, dict[str, Any]] = {}
        self._seen_ids: set[str] = set()
        self._outdated: set[str] = set()
        self._recalled_text = ""
        self._turn_count = 0
        self._counter = 0

    # -- moments -----------------------------------------------------------------

    def on_request(self, message: str, recalled_block: str = "") -> None:
        """Nouveau message de l'utilisateur : le travail repart de zéro."""
        with self._lock:
            self._request = (message or "")[:500]
            self._actions = []
            self._failed = False
            self._turn_count = 0
            self._recalled_text = recalled_block or ""
        self._schedule("request", self._request)

    def note_recalled(self, block: str) -> None:
        """Bloc injecté par le rappel automatique : ses souvenirs ne sont pas renvoyés."""
        with self._lock:
            self._recalled_text = block or ""

    def on_tool(self, tool_name: str, args: Any, status: str = "", error: str = "") -> None:
        if str(tool_name).startswith("whoosh_"):
            return  # l'agent consulte déjà la mémoire
        failed = status not in ("", "ok", "success") or bool(error)
        with self._lock:
            self._actions.append(f"{tool_name} {_summarize_args(args)} {error[:200]}".strip())
            self._failed = self._failed or failed
            due = failed or len(self._actions) >= WORK_BATCH
            if not due:
                return
            query = " ".join([self._request[:200], *self._actions[-WORK_BATCH:]])
            self._actions = []
            self._failed = False
        self._schedule("work", query)

    # -- contrôle en arrière-plan ---------------------------------------------------

    def _schedule(self, moment: str, query: str) -> None:
        if not query.strip():
            return
        with self._lock:
            self._pending_moment = (moment, query)
            if self._running:
                return  # le contrôle en cours prendra le plus récent ensuite
            self._running = True
        # Contrat Hermes : le thread hérite des contextvars de l'agent (HERMES_HOME, secrets).
        _spawn(self._run, name="whoosh-notes").start()

    def _run(self) -> None:
        while True:
            with self._lock:
                job = self._pending_moment
                self._pending_moment = None
                if job is None:
                    self._running = False
                    return
            try:
                self._check(*job)
            except Exception as exc:  # une note ratée ne doit jamais gêner l'agent
                logger.debug("whoosh-memory: contrôle des notes échoué: %s", exc)

    def check_now(self, moment: str, query: str) -> list[dict[str, Any]]:
        """Contrôle synchrone (tests, dashboard)."""
        return self._check(moment, query)

    def _check(self, moment: str, query: str) -> list[dict[str, Any]]:
        terms = _words(query)
        if len(terms) < self.min_shared:
            return []
        candidates = self._search(query)
        best_by_source: dict[str, float] = {}
        for c in candidates:
            best_by_source[c["source"]] = max(best_by_source.get(c["source"], 0.0),
                                              float(c.get("raw_score") or 0.0))
        out: list[dict[str, Any]] = []
        with self._lock:
            budget = self.max_per_turn - self._turn_count - len(self._ready)
            recalled = self._recalled_text
        for c in candidates:
            if budget <= 0:
                break
            doc_id = str(c.get("id") or "")
            if not doc_id or doc_id in self._seen_ids or doc_id in self._outdated:
                continue
            if f"[{doc_id}]" in recalled or doc_id in recalled:
                continue  # déjà dans le bloc du rappel
            if int(c.get("rank_in_source") or 1) > 2:
                continue
            best = best_by_source.get(c["source"], 0.0)
            if best and float(c.get("raw_score") or 0.0) < 0.5 * best:
                continue
            shared = _words(c.get("text") or "") & terms
            if len(shared) < self.min_shared:
                continue
            with self._lock:
                self._counter += 1
                note = {
                    "n": self._counter, "id": doc_id, "source": c["source"], "moment": moment,
                    "quote": _quote(c.get("text") or "", terms), "shared": sorted(shared)[:6],
                    "query": query[:200], "at": int(time.time()), "session": self.session_id,
                }
                self._seen_ids.add(doc_id)
                self._ready.append(note)
            out.append(note)
            budget -= 1
        for note in out:
            self._log({"type": "note", **note})
        return out

    # -- livraison ------------------------------------------------------------------

    def take_ready(self) -> str:
        """Notes prêtes, formatées ; vide s'il n'y en a pas. Elles sont alors « envoyées »."""
        with self._lock:
            ready, self._ready = self._ready, []
            for note in ready:
                self._sent[note["n"]] = note
            self._turn_count += len(ready)
        if not ready:
            return ""
        lines = [
            f"[whoosh note #{n['n']}] From memory ({n['source']}, id {n['id']}): "
            f"« {n['quote']} »" for n in ready
        ]
        return ("\n\n" + "\n".join(lines) + "\n(Check it with whoosh_open if it matters; in your "
                "reply add one line per note: note #N: used | known | clear | outdated.)")

    # -- verdicts -------------------------------------------------------------------

    def read_verdicts(self, text: str) -> list[tuple[int, str]]:
        found: list[tuple[int, str]] = []
        for m in _VERDICT_RE.finditer(text or ""):
            n, verdict = int(m.group(1)), m.group(2).lower()
            with self._lock:
                note = self._sent.get(n)
                if note is None or note.get("verdict"):
                    continue
                note["verdict"] = verdict
                if verdict == "outdated":
                    self._outdated.add(note["id"])
            found.append((n, verdict))
            self._log({"type": "verdict", "session": self.session_id, "n": n,
                       "id": note["id"], "verdict": verdict, "at": int(time.time())})
            if verdict in ("used", "outdated") and self._feedback is not None:
                try:
                    self._feedback(note["id"], verdict)
                except Exception as exc:
                    logger.debug("whoosh-memory: verdict non enregistré: %s", exc)
        return found

    def _log(self, record: dict[str, Any]) -> None:
        try:
            self.log_path.parent.mkdir(parents=True, exist_ok=True)
            with self.log_path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(record, ensure_ascii=False) + "\n")
        except OSError as exc:
            logger.debug("whoosh-memory: journal des notes non écrit: %s", exc)


def attach(session_id: str, notes: WorkNotes) -> None:
    with _ACTIVE_LOCK:
        _ACTIVE[session_id] = notes


def detach(session_id: str) -> None:
    with _ACTIVE_LOCK:
        _ACTIVE.pop(session_id, None)


def transform_tool_result(tool_name: str = "", args: Any = None, result: Any = None,
                          session_id: str = "", status: str = "", error_message: str = "",
                          **_: Any) -> Optional[str]:
    """Hook ``transform_tool_result`` de Hermes : enregistre l'action, et ajoute au résultat les
    notes prêtes de la session. ``None`` laisse le résultat tel quel."""
    with _ACTIVE_LOCK:
        notes = _ACTIVE.get(session_id or "")
    if notes is None:
        return None
    try:
        notes.on_tool(tool_name, args, status=str(status or ""), error=str(error_message or ""))
        extra = notes.take_ready()
    except Exception as exc:
        logger.debug("whoosh-memory: notes non ajoutées: %s", exc)
        return None
    if not extra or not isinstance(result, str):
        return None
    return result + extra


def read_log(path: Path, limit: int = 200) -> list[dict[str, Any]]:
    """Dernières notes du journal, avec leur verdict, la plus récente d'abord."""
    notes: dict[tuple[str, int], dict[str, Any]] = {}
    try:
        lines = Path(path).read_text(encoding="utf-8").splitlines()[-5000:]
    except OSError:
        return []
    for line in lines:
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        key = (str(rec.get("session")), int(rec.get("n") or 0))
        if rec.get("type") == "note":
            notes[key] = {k: v for k, v in rec.items() if k != "type"}
        elif rec.get("type") == "verdict" and key in notes:
            notes[key]["verdict"] = rec.get("verdict")
    return sorted(notes.values(), key=lambda r: r.get("at", 0), reverse=True)[:limit]
