#!/usr/bin/env python3
"""Mesures reproductibles de la mémoire whoosh-memory : rappel, rappel automatique, coût.

Même méthode que les mesures publiées d'ATLAS Memory (corpus anglais repris tel quel), plus
une version française du même corpus. Le plugin est chargé comme Hermes le charge, sur un
profil jetable ; les faits sont ajoutés par l'outil ``whoosh_add`` et cherchés par
``whoosh_search``, comme le ferait l'agent.

    HERMES_CONTRACT_DIR=/chemin/vers/hermes-agent python scripts/bench.py --corpus en
    python scripts/bench.py --corpus fr --distractors 10000 --out bench/results-fr-10k.json
    python scripts/bench.py --corpus fr --embedding-provider fastembed \
        --embedding-model multilingual-e5-small --out bench/results-fr-e5.json

Mesures :

- recherche : Recall@1, Recall@5, MRR (rang du fait attendu dans les 5 premiers), par classe de
  requête (lexicale, paraphrase, identifiant), selon le réglage ``query_expansion`` ;
- référence sans requête : les 5 derniers faits ajoutés ;
- rappel automatique (``prefetch``, réglages par défaut) : 20 questions liées à un fait et
  20 questions sans rapport ; un bloc injecté ou non, le bon fait dedans, sa taille ;
- coût : durée d'indexation, latence des recherches (médiane, p95), taille de l'index ;
- avec ``--embedding-provider`` : les mêmes mesures en recherche hybride (vecteurs calculés en
  arrière-plan par le plugin, comme chez l'utilisateur), plus la durée de vectorisation.
"""

from __future__ import annotations

import argparse
import importlib
import importlib.util
import json
import os
import platform
import shutil
import statistics
import sys
import tempfile
import time
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MODES = ("off", "synonyms", "synonyms+prf")
LABELS = {"off": "BM25 seul", "synonyms": "BM25 + synonymes (défaut)",
          "synonyms+prf": "BM25 + synonymes + PRF"}


def _load_plugin():
    contract = os.environ.get("HERMES_CONTRACT_DIR") or str(ROOT / ".hermes-contract")
    if not Path(contract, "agent", "memory_provider.py").is_file():
        sys.exit("contrat Hermes introuvable : HERMES_CONTRACT_DIR=<dossier contenant agent/>")
    sys.path.insert(0, contract)
    sys.modules.setdefault("hermes_user_plugins", types.ModuleType("hermes_user_plugins"))
    sys.modules["hermes_user_plugins"].__path__ = []
    name = "hermes_user_plugins.whoosh_memory_bench"
    spec = importlib.util.spec_from_file_location(
        name, ROOT / "__init__.py", submodule_search_locations=[str(ROOT)])
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


class _Ctx:
    def __init__(self) -> None:
        self.providers: list = []

    def register_memory_provider(self, provider) -> None:
        self.providers.append(provider)

    def register_hook(self, *args, **kwargs) -> None:
        pass

    def __getattr__(self, name):  # autres enregistrements de Hermes : sans objet ici
        return lambda *a, **k: None


def _corpus(name: str):
    sys.path.insert(0, str(ROOT / "bench"))
    return importlib.import_module(f"corpus_{name}")


def _pct(values: list[float], q: float) -> float:
    values = sorted(values)
    return values[min(len(values) - 1, int(round(q * (len(values) - 1))))]


def _dir_size(path: Path) -> int:
    return sum(f.stat().st_size for f in path.rglob("*") if f.is_file())


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--corpus", choices=("en", "fr"), default="en")
    ap.add_argument("--distractors", type=int, default=300)
    ap.add_argument("--limit", type=int, default=5)
    ap.add_argument("--out", default="")
    ap.add_argument("--embedding-provider", default="none",
                    help="libembedding | fastembed | sentence-transformers | ollama")
    ap.add_argument("--embedding-model", default="multilingual-e5-small")
    ap.add_argument("--embedding-dim", type=int, default=384)
    ap.add_argument("--rerank-model", default="",
                    help="cross-encoder libembedding-ng (ex. BAAI/bge-reranker-v2-m3)")
    ap.add_argument("--sparse-model", default="",
                    help="modèle creux libembedding-ng (ex. dorel14/opensearch-neural-sparse-"
                         "encoding-multilingual-v1-int8) : ajoute la 3e liste de la fusion RRF")
    args = ap.parse_args()

    c = _corpus(args.corpus)
    plugin = _load_plugin()
    home = Path(tempfile.mkdtemp(prefix="whoosh-bench-"))
    lang = "fr" if args.corpus == "fr" else "en"
    (home / "config.yaml").write_text(f"display:\n  language: {lang}\n", encoding="utf-8")
    use_vectors = args.embedding_provider not in ("", "none")
    settings: dict = {}
    if use_vectors:
        settings.update(embedding_provider=args.embedding_provider,
                        embedding_model=args.embedding_model, embedding_dim=args.embedding_dim)
    if args.rerank_model:
        settings["rerank_model"] = args.rerank_model
    if args.sparse_model and use_vectors:
        settings["sparse_model"] = args.sparse_model
    if settings:
        (home / "whoosh-memory").mkdir(parents=True, exist_ok=True)
        (home / "whoosh-memory" / "config.json").write_text(json.dumps(settings),
                                                            encoding="utf-8")
    ctx = _Ctx()
    plugin.register(ctx)
    p = ctx.providers[0]
    p.initialize("bench-setup", hermes_home=str(home), platform="cli", agent_context="primary")

    def call(tool: str, **kw):
        return json.loads(p.handle_tool_call(tool, kw))

    ids: dict[str, str] = {}
    start = time.perf_counter()
    for fact, _lex, _para in c.GOLD:
        ids[fact] = call("whoosh_add", content=fact)["id"]
    noise = c.distractors(args.distractors)
    last_ids: list[str] = []
    for text in noise:
        last_ids.append(call("whoosh_add", content=text)["id"])
    for fact, _ident in c.ID_GOLD:  # en dernier, comme le corpus d'ATLAS
        ids[fact] = call("whoosh_add", content=fact)["id"]
        last_ids.append(ids[fact])
    index_s = time.perf_counter() - start
    n_docs = len(c.GOLD) + len(c.ID_GOLD) + len(noise)
    vectors_s = None
    if use_vectors:
        start = time.perf_counter()
        status: dict = {}
        while time.perf_counter() - start < 3600:
            p._flush()
            status = p.vectors_status()
            sparse_ok = not args.sparse_model or status.get("sparse_active")
            if status.get("error") or (status.get("active") and sparse_ok
                                       and status.get("done") == n_docs):
                break
            time.sleep(0.2)
        vectors_s = round(time.perf_counter() - start, 2)
        if not status.get("active"):
            sys.exit(f"vecteurs indisponibles : {status.get('error') or status}")
        print(f"vecteurs : {status['done']}/{n_docs} en {vectors_s} s ({status.get('key')})")

    queries = []
    for fact, lex, para in c.GOLD:
        queries.append(("lexicale", lex, ids[fact]))
        queries.append(("paraphrase", para, ids[fact]))
    for fact, ident in c.ID_GOLD:
        queries.append(("identifiant", ident, ids[fact]))

    def score(ranked: list[list[str]]) -> dict:
        r1 = r5 = 0
        rr = 0.0
        kinds: dict[str, dict] = {}
        for (kind, _q, gold), got in zip(queries, ranked):
            k = kinds.setdefault(kind, {"n": 0, "r1": 0, "r5": 0, "rr": 0.0})
            k["n"] += 1
            if gold in got:
                rank = got.index(gold) + 1
                rr += 1 / rank
                k["rr"] += 1 / rank
                r1 += rank == 1
                k["r1"] += rank == 1
                r5 += rank <= 5
                k["r5"] += rank <= 5
        n = len(queries)
        return {"recall@1": round(r1 / n, 3), "recall@5": round(r5 / n, 3),
                "mrr": round(rr / n, 3),
                "by_kind": {k: {"recall@1": round(v["r1"] / v["n"], 3),
                                "recall@5": round(v["r5"] / v["n"], 3),
                                "mrr": round(v["rr"] / v["n"], 3)} for k, v in kinds.items()}}

    rows = []
    runs = [(mode, mode, LABELS[mode], "false") for mode in MODES]
    if use_vectors:
        runs += [("hybrid-rrf", "synonyms", "Hybride RRF + synonymes (défaut)", "auto"),
                 ("hybrid-weighted", "synonyms", "Hybride pondéré (α 0,65) + synonymes",
                  "weighted")]
    if args.sparse_model and use_vectors:  # même index, avec puis sans la troisième liste
        runs += [("hybrid-rrf-sparse", "synonyms", "Hybride RRF + synonymes + creux", "auto"),
                 ("hybrid-rrf-sparse-off", "off", "Hybride RRF + creux, sans synonymes", "auto")]
    for mode, expansion, label, hybrid in runs:
        if args.sparse_model and use_vectors:
            p._config["sparse_model"] = args.sparse_model if "sparse" in mode else ""
        p._config["query_expansion"] = expansion
        p._config["hybrid_enabled"] = "false" if hybrid == "false" else "auto"
        p._config["hybrid_method"] = "weighted" if hybrid == "weighted" else "rrf"
        ranked, times = [], []
        for _kind, q, _gold in queries:
            t0 = time.perf_counter()
            hits = call("whoosh_search", query=q, limit=args.limit)["results"]
            times.append((time.perf_counter() - t0) * 1000)
            ranked.append([h["doc_id"] for h in hits])
        row = {"mode": mode, "label": label, **score(ranked),
               "latency_ms": {"p50": round(statistics.median(times), 2),
                              "p95": round(_pct(times, 0.95), 2)}}
        rows.append(row)
        kinds = " ".join(f"{k}:R1={v['recall@1']:.2f}" for k, v in row["by_kind"].items())
        print(f"{label:36s} R@1={row['recall@1']:.3f} R@5={row['recall@5']:.3f} "
              f"MRR={row['mrr']:.3f} | {kinds} | p50={row['latency_ms']['p50']} ms")
    recent = list(reversed(last_ids[-args.limit:]))
    base = {"mode": "recency", "label": "Référence : 5 derniers ajouts",
            **score([recent for _ in queries])}
    base.pop("by_kind")
    rows.append(base)
    print(f"{base['label']:36s} R@1={base['recall@1']:.3f} R@5={base['recall@5']:.3f} "
          f"MRR={base['mrr']:.3f}")

    # Rappel automatique : réglages par défaut, une conversation distincte par question. Un
    # fait est « livré » si son identifiant figure dans le bloc injecté.
    p._config["query_expansion"] = "synonyms"
    p._config["hybrid_enabled"] = "auto"
    p._config["hybrid_method"] = "rrf"
    sizes: list[int] = []
    counter = iter(range(10**6))

    def prefetch(q: str) -> str:
        block = p.prefetch(q, session_id=f"bench-{next(counter)}") or ""
        if block.strip():
            sizes.append(len(block))
        return block

    auto: dict = {}
    for label, pairs in (("paraphrase", [(para, ids[f]) for f, _l, para in c.GOLD]),
                         ("lexicale", [(lex, ids[f]) for f, lex, _p in c.GOLD])):
        blocks = [(prefetch(q), gold) for q, gold in pairs]
        auto[label] = {"questions": len(pairs),
                       "with_block": sum(1 for b, _g in blocks if b.strip()),
                       "with_right_fact": sum(1 for b, g in blocks if f"[{g}]" in b)}
    off_topic = [prefetch(q) for q in c.IRRELEVANT]
    auto["hors_sujet"] = {"questions": len(off_topic),
                          "with_block": sum(1 for b in off_topic if b.strip())}
    auto["block_chars_median"] = int(statistics.median(sizes)) if sizes else 0
    auto["block_tokens_estimate_median"] = auto["block_chars_median"] // 4
    print("\nrappel automatique (réglages par défaut) :")
    for label in ("paraphrase", "lexicale"):
        a = auto[label]
        print(f"  questions liées ({label}) : bloc {a['with_block']}/{a['questions']}, "
              f"bon fait dedans {a['with_right_fact']}/{a['questions']}")
    print(f"  questions hors sujet : bloc {auto['hors_sujet']['with_block']}/"
          f"{auto['hors_sujet']['questions']} ; bloc médian {auto['block_chars_median']} car. "
          f"(≈ {auto['block_tokens_estimate_median']} jetons)")

    p.on_session_end([])
    index_dir = home / "whoosh-memory"
    cost = {"documents": n_docs, "index_seconds": round(index_s, 2),
            "index_ms_per_doc": round(index_s * 1000 / n_docs, 2),
            "index_bytes": _dir_size(index_dir) if index_dir.exists() else _dir_size(home),
            "vectorize_seconds": vectors_s}
    print(f"coût : {n_docs} documents indexés en {cost['index_seconds']} s "
          f"({cost['index_ms_per_doc']} ms/doc), index {cost['index_bytes'] / 1024:.0f} Kio")

    import re

    import whoosh

    found = re.search(r"^version:\s*['\"]?([^'\"\s]+)",
                      (ROOT / "plugin.yaml").read_text(encoding="utf-8"), re.M)
    version = found.group(1) if found else ""
    summary = {
        "corpus": args.corpus, "distractors": len(noise), "documents": n_docs,
        "embeddings": ({"provider": args.embedding_provider, "model": args.embedding_model,
                        "dim": args.embedding_dim} if use_vectors else None),
        "rerank_model": args.rerank_model or None,
        "queries": len(queries), "limit": args.limit,
        "retrieval": rows, "prefetch": auto, "cost": cost,
        "env": {"plugin": version or getattr(plugin, "__version__", ""),
                "whoosh_ng": getattr(whoosh, "versionstring", lambda: "")(),
                "python": platform.python_version(), "machine": platform.machine(),
                "cpu_count": os.cpu_count()},
    }
    p.shutdown()
    shutil.rmtree(home, ignore_errors=True)
    if args.out:
        Path(args.out).write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n",
                                  encoding="utf-8")
        print("écrit :", args.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
