"""Mesure de récupération sur LongMemEval (S, version nettoyée), comme le plugin l'utilise.

Pour chaque question : un profil Hermes jetable ; chaque échange (message de l'utilisateur et
réponse) des ~50 sessions de l'historique est donné à ``sync_turn`` avec l'identifiant de sa
session, exactement comme Hermes le fait ; puis ``whoosh_search`` avec la question. Mesure au
niveau des sessions (comme l'article de LongMemEval) : la ou les sessions qui contiennent la
réponse sont-elles dans les k premières sessions trouvées ? Les questions d'abstention (``_abs``,
sans réponse dans l'historique) sont exclues. Aucun appel à un modèle de langage : c'est la
récupération qui est mesurée, pas la réponse.

Les dates de l'historique ne sont pas rejouées (les échanges sont datés du moment de la mesure) :
les questions temporelles sont mesurées sans l'aide des filtres de date.

Données : https://huggingface.co/datasets/xiaowu0162/longmemeval-cleaned (licence MIT),
fichier ``longmemeval_s_cleaned.json`` à télécharger et passer avec ``--data``.

Exemple :
    HERMES_CONTRACT_DIR=... python scripts/bench_longmemeval.py --data longmemeval_s_cleaned.json \\
        --per-type 10 --out bench/results-longmemeval.json
"""

from __future__ import annotations

import argparse
import json
import math
import shutil
import sys
import tempfile
import time
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from bench import _Ctx, _load_plugin, _pct  # noqa: E402

KS = (1, 3, 5, 10)


def _pairs(session: list[dict]) -> list[tuple[str, str]]:
    """Échanges ``(utilisateur, assistant)`` d'une session, dans l'ordre."""
    out, pending = [], None
    for msg in session:
        role, text = msg.get("role"), str(msg.get("content") or "")
        if role == "user":
            if pending is not None:
                out.append((pending, ""))
            pending = text
        elif role == "assistant":
            out.append((pending or "", text))
            pending = None
    if pending is not None:
        out.append((pending, ""))
    return out


def _select(data: list[dict], per_type: int, limit: int) -> list[dict]:
    items = [q for q in data if not str(q["question_id"]).endswith("_abs")]
    items.sort(key=lambda q: str(q["question_id"]))
    if per_type:
        seen: dict[str, int] = defaultdict(int)
        picked = []
        for q in items:
            if seen[q["question_type"]] < per_type:
                picked.append(q)
                seen[q["question_type"]] += 1
        items = picked
    return items[:limit] if limit else items


def _ndcg(ranked: list[str], gold: set[str], k: int) -> float:
    dcg = sum(1 / math.log2(i + 2) for i, s in enumerate(ranked[:k]) if s in gold)
    ideal = sum(1 / math.log2(i + 2) for i in range(min(len(gold), k)))
    return dcg / ideal if ideal else 0.0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--per-type", type=int, default=0, help="questions par type (0 = toutes)")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--out", default="")
    ap.add_argument("--embedding-provider", default="none")
    ap.add_argument("--embedding-model", default="multilingual-e5-small")
    ap.add_argument("--embedding-dim", type=int, default=384)
    args = ap.parse_args()

    data = json.loads(Path(args.data).read_text(encoding="utf-8"))
    questions = _select(data, args.per_type, args.limit)
    plugin = _load_plugin()
    use_vectors = args.embedding_provider not in ("", "none")
    rows, latencies, index_ms = [], [], []
    started = time.perf_counter()
    for n, q in enumerate(questions, 1):
        home = Path(tempfile.mkdtemp(prefix="whoosh-lme-"))
        (home / "config.yaml").write_text("display:\n  language: en\n", encoding="utf-8")
        (home / "whoosh-memory").mkdir()
        config = {"index_actions": False}
        if use_vectors:
            # Un même dossier de cache pour toutes les questions : le modèle n'est chargé
            # qu'une fois par processus (clé du cache des embeddings).
            config.update(embedding_provider=args.embedding_provider,
                          embedding_model=args.embedding_model,
                          embedding_dim=args.embedding_dim,
                          embedding_cache_dir=str(Path(tempfile.gettempdir())
                                                  / "whoosh-lme-embeddings"))
        (home / "whoosh-memory" / "config.json").write_text(json.dumps(config), encoding="utf-8")
        ctx = _Ctx()
        plugin.register(ctx)
        p = ctx.providers[0]
        p.initialize("lme-question", hermes_home=str(home), platform="cli",
                     agent_context="primary")
        t0 = time.perf_counter()
        turns = 0
        for sid, session in zip(q["haystack_session_ids"], q["haystack_sessions"]):
            for user, assistant in _pairs(session):
                p.sync_turn(user, assistant, session_id=str(sid))
                turns += 1
        p._flush()
        if use_vectors:
            deadline = time.perf_counter() + 1800
            while time.perf_counter() < deadline:
                p._flush()
                status = p.vectors_status()
                if status.get("error") or (status.get("active")
                                           and status.get("done") == status.get("total")):
                    break
                time.sleep(0.2)
        index_ms.append((time.perf_counter() - t0) * 1000 / max(1, turns))
        t1 = time.perf_counter()
        hits = json.loads(p.handle_tool_call("whoosh_search",
                                             {"query": q["question"], "limit": 50}))["results"]
        latencies.append((time.perf_counter() - t1) * 1000)
        ranked: list[str] = []
        for h in hits:
            sid = str(h.get("path") or "").removeprefix("session:")
            if sid and sid not in ranked:
                ranked.append(sid)
        gold = {str(s) for s in q["answer_session_ids"]}
        row = {"id": q["question_id"], "type": q["question_type"], "turns": turns}
        for k in KS:
            top = set(ranked[:k])
            row[f"any@{k}"] = bool(gold & top)
            row[f"all@{k}"] = gold <= top
        row["ndcg@10"] = round(_ndcg(ranked, gold, 10), 4)
        rows.append(row)
        p.shutdown()
        shutil.rmtree(home, ignore_errors=True)
        if n % 10 == 0 or n == len(questions):
            done = sum(r["any@5"] for r in rows) / len(rows)
            print(f"{n}/{len(questions)} questions, any@5 = {done:.3f}, "
                  f"{time.perf_counter() - started:.0f} s", flush=True)

    def agg(items: list[dict]) -> dict:
        out = {f"{m}@{k}": round(sum(r[f"{m}@{k}"] for r in items) / len(items), 3)
               for m in ("any", "all") for k in KS}
        out["ndcg@10"] = round(sum(r["ndcg@10"] for r in items) / len(items), 3)
        out["n"] = len(items)
        return out

    by_type: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        by_type[r["type"]].append(r)
    result = {
        "dataset": "LongMemEval-S (cleaned), sans les questions d'abstention",
        "embeddings": f"{args.embedding_provider}:{args.embedding_model}" if use_vectors
        else None,
        "questions": len(rows), "overall": agg(rows),
        "by_type": {t: agg(v) for t, v in sorted(by_type.items())},
        "latency_ms": {"p50": round(_pct(latencies, 0.5), 1),
                       "p95": round(_pct(latencies, 0.95), 1)},
        "index_ms_per_turn": round(sum(index_ms) / len(index_ms), 2),
        "turns_per_question": round(sum(r["turns"] for r in rows) / len(rows), 1),
    }
    print(json.dumps({k: result[k] for k in ("questions", "overall", "latency_ms",
                                              "index_ms_per_turn")}, ensure_ascii=False))
    for t, v in result["by_type"].items():
        print(f"  {t:28s} n={v['n']:3d} any@5={v['any@5']:.3f} all@5={v['all@5']:.3f} "
              f"ndcg@10={v['ndcg@10']:.3f}")
    if args.out:
        result["rows"] = rows
        Path(args.out).write_text(json.dumps(result, ensure_ascii=False, indent=1),
                                  encoding="utf-8")
        print(f"écrit : {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
