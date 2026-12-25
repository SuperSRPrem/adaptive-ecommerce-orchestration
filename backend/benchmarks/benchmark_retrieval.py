"""Compare retrieval methods on the same frozen ESCI query set and inventory."""
import argparse
import hashlib
import platform
import sklearn
import json
import re
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
from search_engine import SearchEngine
from retrieval import RETRIEVAL_MODELS, MINILM_MODEL


def eligible_queries(engine, ground, split):
    catalog = engine.products
    catalog_by_category = {
        category: set(rows.product_id.astype(str))
        for category, rows in catalog.groupby("category")
    }
    internal = set(catalog.loc[catalog.internal_stock == 1, "product_id"].astype(str))
    for query_id, rows in ground[ground.split == split].groupby("query_id"):
        query = str(rows["query"].iloc[0]).strip()
        category = str(rows["category"].iloc[0])
        if not (5 <= len(query) <= 100 and len(query.split()) >= 2
                and len(re.findall(r"[A-Za-z]", query)) / len(query) >= 0.65):
            continue
        judged = set(rows.product_id.astype(str)) & catalog_by_category.get(category, set())
        exact = set(rows.loc[rows.esci_label.str.upper() == "E", "product_id"].astype(str)) & judged
        if exact:
            yield query_id, query, category, exact, judged, bool(exact & internal)


def metrics(results, exact, judged, k):
    ids = [str(row["product_id"]) for row in results[:k]]
    rank = next((i for i, pid in enumerate(ids, 1) if pid in exact), None)
    return {
        "hit_at_k": int(rank is not None),
        "reciprocal_rank": 1 / rank if rank else 0.0,
        "judged_at_k": sum(pid in judged for pid in ids) / k,
        "recall_known_exact_at_k": len(set(ids) & exact) / len(exact),
        "returned": len(ids),
    }


def data_provenance(data_dir=BACKEND / "data"):
    return {
        "catalog_sha256": hashlib.sha256((data_dir / "products.csv").read_bytes()).hexdigest(),
        "labels_sha256": hashlib.sha256((data_dir / "query_products.csv").read_bytes()).hexdigest(),
        "python": platform.python_version(), "numpy": np.__version__,
        "pandas": pd.__version__, "scikit_learn": sklearn.__version__,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--models", nargs="+", choices=RETRIEVAL_MODELS,
                        default=["tfidf", "bm25", "lsa", "hybrid"])
    parser.add_argument("--split", choices=["train", "test"], default="test")
    parser.add_argument("--modes", nargs="+", choices=["baseline", "optimized", "orchestrated"],
                        default=["baseline", "optimized", "orchestrated"])
    parser.add_argument("--k", type=int, default=5)
    parser.add_argument("--embedding-model", default=MINILM_MODEL)
    parser.add_argument("--allow-model-download", action="store_true")
    parser.add_argument("--data-dir", type=Path, default=BACKEND / "data")
    parser.add_argument("--output-dir", type=Path)
    args = parser.parse_args()
    args.data_dir = args.data_dir.resolve()
    default_output = args.data_dir / "retrieval_benchmarks"
    args.output_dir = (args.output_dir or default_output).resolve()
    if any("minilm" in name for name in args.models) and args.output_dir == default_output:
        parser.error("Use a separate --output-dir for MiniLM runs to preserve the existing benchmark.")
    if not 1 <= args.k <= 20:
        parser.error("--k must be 1–20")
    if len(set(args.models)) != len(args.models) or len(set(args.modes)) != len(args.modes):
        parser.error("Duplicate model or mode")
    ground = pd.read_csv(args.data_dir / "query_products.csv", dtype={"product_id": str})
    if ground.groupby("query_id")["split"].nunique().max() != 1:
        raise ValueError("A query ID occurs in both train and test splits.")
    # Reject identical query strings shared across splits (case-insensitive).
    grouped = ground.assign(query_key=ground["query"].str.strip().str.lower()).groupby("query_key")
    overlap = set(grouped["split"].nunique().loc[lambda n: n > 1].index)
    ground = ground[~ground["query"].str.strip().str.lower().isin(overlap)]
    reference = SearchEngine(path=str(args.data_dir / "products.csv"))
    cases = list(eligible_queries(reference, ground, args.split))
    if not cases:
        raise ValueError("No eligible queries")
    print(f"{args.split}: {len(cases)} eligible queries; {len(overlap)} cross-split query strings excluded.", flush=True)

    rows = []
    initialization = {}
    for model in args.models:
        started = time.perf_counter()
        engine = SearchEngine(path=str(args.data_dir / "products.csv"), retrieval_model=model, embedding_model=args.embedding_model,
                              local_files_only=not args.allow_model_download)
        initialization[model] = time.perf_counter() - started
        # Warm-up outside timed runs; no relevance labels used.
        engine._semantic_relevance("phone")
        for mode in args.modes:
            for query_id, query, category, exact, judged, internal in cases:
                start = time.perf_counter()
                result = engine.search(query, mode, category, "specific", args.k)
                elapsed = 1000 * (time.perf_counter() - start)
                rows.append({"split": args.split, "model": model, "mode": mode,
                             "query_id": query_id, "category": category,
                             "internal_exact_available": internal,
                             "latency_ms": elapsed, **metrics(result["results"], exact, judged, args.k)})
            print(f"Completed {model}/{mode}", flush=True)
    frame = pd.DataFrame(rows)
    summary = frame.groupby(["model", "mode"], sort=False).agg(
        queries=("query_id", "size"),
        hit_at_k=("hit_at_k", "mean"),
        mrr_at_k=("reciprocal_rank", "mean"),
        known_exact_recall_at_k=("recall_known_exact_at_k", "mean"),
        judged_at_k=("judged_at_k", "mean"),
        latency_ms=("latency_ms", "mean"),
        p95_latency_ms=("latency_ms", lambda times: np.percentile(times, 95)),
    ).reset_index()
    args.output_dir.mkdir(parents=True, exist_ok=True)
    prefix = f"{args.split}_k{args.k}"
    frame.to_csv(args.output_dir / f"{prefix}_per_query.csv", index=False)
    summary.to_csv(args.output_dir / f"{prefix}_summary.csv", index=False, float_format="%.6f")
    manifest = {"split": args.split, "k": args.k, "models": args.models, "modes": args.modes,
                "eligible_queries": len(cases), "excluded_cross_split_query_strings": len(overlap),
                "initialization_seconds": initialization,
                "embedding_model": args.embedding_model if any("minilm" in name for name in args.models) else None,
                **data_provenance(args.data_dir),
                "note": "Incomplete ESCI judgments: unjudged items are not counted as known exact matches; "
                        "judged_at_k reports coverage. Catalog and simulated inventory fixed; no tuning."}
    (args.output_dir / f"{prefix}_manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    print(summary.to_string(index=False, float_format=lambda x: f"{x:.4f}"))


if __name__ == "__main__":
    main()
