"""Paired policy comparison on frozen ESCI queries and counterfactual inventory."""
import argparse
import hashlib
import json
import platform
import sys
import time
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pandas as pd
import sklearn

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
from benchmark_retrieval import eligible_queries, data_provenance
from orchestration import POLICIES, prepare_routes, select_routes
from retrieval import RETRIEVAL_MODELS
from search_engine import SearchEngine

CONDITIONS = ("natural", "in_stock", "partner_low_cost", "partner_high_cost", "no_partner")
MODIFIED = ["internal_stock", "partner_available", "partner_price", "partner_delivery_days"]
PRIMARY = ("internal_only", "legacy", "exact_first", "federated", "adaptive")
ALL_POLICIES = (*PRIMARY, *[p for p in POLICIES if p not in PRIMARY])


def intervention(condition, original):
    p = original["price"]
    if condition == "natural":
        return {}
    if condition == "in_stock":
        return {"internal_stock": 1}
    if condition == "no_partner":
        return {"internal_stock": 0, "partner_available": 0}
    high = condition == "partner_high_cost"
    return {"internal_stock": 0, "partner_available": 1,
            "partner_price": round(p * (1.35 if high else 1.02)),
            "partner_delivery_days": 7 if high else 2}


def outcome(result, target, exact, substitutes, judged, k, target_price):
    if len(result):
        ids = result.product_id.astype(str).tolist()[:k]
        first = result.iloc[0]
        partner = first.source == "partner"
        partner_count = int(result.source.eq("partner").sum())
        first_price = float(first.final_price)
        days = float(first.partner_delivery_days) if partner else np.nan
        premium = first_price / target_price - 1
        target_partner = int(((result.product_id.astype(str) == target) & result.source.eq("partner")).any())
    else:
        ids, partner, partner_count, first_price, days, premium, target_partner = [], False, 0, np.nan, np.nan, np.nan, 0
    exact_rank = next((i for i, pid in enumerate(ids, 1) if pid in exact), None)
    sub_rank = next((i for i, pid in enumerate(ids, 1) if pid in substitutes), None)
    return {"target_hit_at_k": int(target in ids), "target_top1": int(bool(ids) and ids[0] == target),
            "target_partner_recovered": target_partner,
            "exact_hit_at_k": int(exact_rank is not None), "exact_mrr": 1 / exact_rank if exact_rank else 0,
            "substitute_hit_at_k": int(sub_rank is not None),
            "acceptable_hit_at_k": int(bool(set(ids) & (exact | substitutes))),
            "judged_at_k": len(set(ids) & judged) / k,
            "returned": len(ids), "no_result": int(not ids), "top1_partner": int(partner),
            "partner_count": partner_count, "top1_price": first_price,
            "top1_price_delta_relative": premium, "top1_partner_days": days}


METRICS = ["target_hit_at_k", "target_top1", "target_partner_recovered", "exact_hit_at_k",
           "exact_mrr", "substitute_hit_at_k", "acceptable_hit_at_k", "judged_at_k",
           "returned", "no_result", "top1_partner", "partner_count", "top1_price",
           "top1_price_delta_relative", "top1_partner_days", "routing_ms"]


def compare(frame, output, seed=20261225, bootstrap=2000):
    # Query is the independent resampling unit; all modes paired within a condition.
    rng = np.random.default_rng(seed)
    records = []
    metrics = ("exact_hit_at_k", "exact_mrr", "acceptable_hit_at_k",
               "target_hit_at_k", "top1_partner", "top1_price_delta_relative")
    for condition, part in frame.groupby("condition"):
        for comparator in ALL_POLICIES:
            if comparator == "adaptive":
                continue
            for metric in metrics:
                table = part.pivot(index="query_id", columns="policy", values=metric)
                delta = (table["adaptive"] - table[comparator]).dropna().to_numpy(dtype=float)
                if not len(delta):
                    continue
                samples = delta[rng.integers(0, len(delta), size=(bootstrap, len(delta)))].mean(axis=1)
                lo, hi = np.quantile(samples, [0.025, 0.975])
                records.append({"condition": condition, "comparator": comparator, "metric": metric,
                                "paired_queries": len(delta), "adaptive_minus_comparator": delta.mean(),
                                "ci95_low": lo, "ci95_high": hi})
    pd.DataFrame(records).to_csv(output, index=False, float_format="%.6f")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--data-dir", type=Path, required=True)
    p.add_argument("--output-dir", type=Path, required=True)
    p.add_argument("--model", choices=RETRIEVAL_MODELS, default="bm25")
    p.add_argument("--split", choices=["train", "test"], default="test")
    p.add_argument("--development-per-category", type=int, default=0,
                   help="Optional fixed seed stratified development sample; 0 means all queries.")
    p.add_argument("--k", type=int, default=5)
    args = p.parse_args()
    if not 1 <= args.k <= 20 or args.development_per_category < 0:
        p.error("Invalid k or development sample size")
    if args.split == "test" and args.development_per_category:
        p.error("The test set must not be sampled.")
    engine = SearchEngine(str(args.data_dir / "products.csv"), retrieval_model=args.model)
    ground = pd.read_csv(args.data_dir / "query_products.csv", dtype={"product_id": str})
    strings = ground["query"].str.strip().str.lower()
    overlap = set(ground.assign(key=strings).groupby("key").split.nunique().loc[lambda n: n > 1].index)
    ground = ground[~strings.isin(overlap)]
    cases = list(eligible_queries(engine, ground, args.split))
    if args.development_per_category:
        rng = np.random.default_rng(20261225)
        chosen = []
        for cat in sorted({c[2] for c in cases}):
            pool = [c for c in cases if c[2] == cat]
            sampled = rng.choice(len(pool), min(len(pool), args.development_per_category), replace=False)
            chosen.extend(pool[i] for i in sorted(sampled))
        cases = chosen
    labels = ground.groupby("query_id")
    rows = []
    print(f"{args.split}: {len(cases)} queries; {args.model}; {len(CONDITIONS)} inventory conditions; {len(ALL_POLICIES)} policies", flush=True)
    for i, (query_id, query, category, exact, judged, _) in enumerate(cases, 1):
        scores = engine._semantic_relevance(query)
        catalog = engine.products
        subset = catalog.loc[catalog.category.eq(category)].assign(relevance=scores[catalog.category.eq(category).to_numpy()])
        subset = subset[subset.relevance > 0].sort_values(["relevance", "product_id"], ascending=[False, True])
        if subset.empty:
            # Keep all eligible queries, including retrieval failures, without an invented target.
            idx, target, original = None, None, None
            target_price = np.nan
        else:
            idx = subset.index[0]
            original = catalog.loc[idx].copy()
            target = str(original.product_id)
            target_price = float(original.price)
        group = labels.get_group(query_id)
        substitutes = set(group.loc[group.esci_label.eq("S"), "product_id"]) & judged
        for condition in CONDITIONS:
            try:
                if idx is not None:
                    for field, value in intervention(condition, original).items():
                        catalog.at[idx, field] = value
                started = time.perf_counter()
                prepared = prepare_routes(engine, scores, category)
                prep_ms = (time.perf_counter() - started) * 1e3
                for policy in ALL_POLICIES:
                    started = time.perf_counter()
                    if policy == "legacy":
                        # Reuse the same precomputed relevance vector; measure routing only.
                        with patch.object(engine, "_semantic_relevance", return_value=scores):
                            result, triggered, trace = engine.orchestrated(query, category, args.k)
                    else:
                        result, triggered, trace = select_routes(engine, prepared, policy, args.k)
                    elapsed = (time.perf_counter() - started) * 1e3
                    rows.append({"query_id": query_id, "category": category,
                                 "condition": condition, "policy": policy,
                                 "target_id": target, "target_known_exact": int(target in exact),
                                 "triggered": int(triggered), "action": trace["selected_action"],
                                 "routing_ms": elapsed + (0 if policy == "legacy" else prep_ms),
                                 **outcome(result, target, exact, substitutes, judged, args.k, target_price)})
            finally:
                if idx is not None:
                    for field in MODIFIED:
                        catalog.at[idx, field] = original[field]
        if i % 25 == 0 or i == len(cases):
            print(f"Completed {i}/{len(cases)}", flush=True)
    frame = pd.DataFrame(rows)
    assert len(frame) == len(cases) * len(CONDITIONS) * len(ALL_POLICIES)
    dest = args.output_dir / args.model / args.split
    dest.mkdir(parents=True, exist_ok=True)
    frame.to_csv(dest / "per_query.csv", index=False, float_format="%.8f")
    summary = frame.groupby(["condition", "policy"]).agg(
        queries=("query_id", "size"), **{m: (m, "mean") for m in METRICS})
    summary.to_csv(dest / "summary.csv", float_format="%.6f")
    frame[frame.target_known_exact.eq(1)].groupby(["condition", "policy"]).agg(
        queries=("query_id", "size"), **{m: (m, "mean") for m in METRICS}
    ).to_csv(dest / "known_exact_target_summary.csv", float_format="%.6f")
    frame.groupby(["category", "condition", "policy"]).agg(
        queries=("query_id", "size"), **{m: (m, "mean") for m in METRICS}
    ).to_csv(dest / "by_category.csv", float_format="%.6f")
    compare(frame, dest / "paired_bootstrap.csv")
    manifest = {"split": args.split, "model": args.model, "k": args.k,
                "eligible_queries": len(cases), "queries_with_known_exact_target": int(frame.groupby("query_id").target_known_exact.first().sum()),
                "conditions": list(CONDITIONS), "policies": list(ALL_POLICIES),
                "development_per_category": args.development_per_category,
                "cross_split_strings_excluded": len(overlap), "bootstrap_replicates": 2000,
                "bootstrap_seed": 20261225, "bootstrap_note": "Paired query bootstrap, pointwise 95% intervals; not corrected for multiple comparisons.",
                "latency_note": "Routing time only; semantic scores shared, preparation cost included for new policies. Host-dependent.",
                "target_rule": "Top positive relevance product before inventory, deterministic tie by product ID. Not necessarily exact.",
                "interventions": {"natural": "unchanged", "in_stock": "target stock=1",
                                  "partner_low_cost": "stock=0; partner=1; 2% premium; 2 days",
                                  "partner_high_cost": "stock=0; partner=1; 35% premium; 7 days",
                                  "no_partner": "stock=0; partner=0"},
                "note": "Synthetic prices and stock, incomplete relevance labels. No tuning on test; explicit hard constraints are unit tested, not included in ESCI specific queries.",
                **data_provenance(args.data_dir)}
    (dest / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    print(summary[["queries", "exact_hit_at_k", "exact_mrr", "target_hit_at_k", "top1_partner"]].to_string())


if __name__ == "__main__":
    main()
