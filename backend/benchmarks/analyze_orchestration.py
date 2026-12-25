"""Exact paired tests for the predeclared adaptive-versus-legacy Hit@5 comparisons."""
import argparse
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import binomtest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("results_dir", type=Path)
    parser.add_argument("--exclude-query-ids", type=Path, help="Optional frozen prior-test query IDs for a separate sensitivity summary.")
    args = parser.parse_args()
    frame = pd.read_csv(args.results_dir / "per_query.csv")
    suffix = ""
    if args.exclude_query_ids:
        ids = pd.read_csv(args.exclude_query_ids, dtype={"query_id": str}).query_id
        frame = frame[~frame.query_id.astype(str).isin(ids)]
        suffix = "_excluding_prior_test"
        from benchmark_orchestration import METRICS
        frame.groupby(["condition", "policy"]).agg(
            queries=("query_id", "size"), **{m: (m, "mean") for m in METRICS}
        ).to_csv(args.results_dir / f"summary{suffix}.csv", float_format="%.6f")
    rows = []
    for condition, part in frame.groupby("condition"):
        scores = part.pivot(index="query_id", columns="policy", values="exact_hit_at_k")
        a, b = scores.adaptive, scores.legacy
        improved = int(((a == 1) & (b == 0)).sum())
        worsened = int(((a == 0) & (b == 1)).sum())
        discordant = improved + worsened
        p = binomtest(improved, discordant, 0.5).pvalue if discordant else 1.0
        rows.append(dict(condition=condition, queries=len(scores), improved=improved,
                         worsened=worsened, hit_rate_difference=(a-b).mean(), p_value=p))
    result = pd.DataFrame(rows)
    # Holm familywise correction across five inventory conditions.
    order = np.argsort(result.p_value.to_numpy())
    adjusted = np.maximum.accumulate(result.p_value.to_numpy()[order] * (len(order)-np.arange(len(order))))
    result["holm_p_value"] = 1.0
    result.loc[order, "holm_p_value"] = np.minimum(adjusted, 1.0)
    result.to_csv(args.results_dir / f"paired_exact_tests{suffix}.csv", index=False, float_format="%.6f")
    print(result.to_string(index=False))


if __name__ == "__main__":
    main()
