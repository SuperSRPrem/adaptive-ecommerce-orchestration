"""Aggregate the frozen v3 main-study export; do not publish participant rows."""
import argparse
import csv
import json
from collections import Counter
from pathlib import Path
from statistics import median

from scipy.stats import binomtest

MODES = ("baseline", "optimized", "orchestrated")
GROUPS = ("normal", "partner_recovery", "substitute_only", "general")
PRIMARY = "repeatPurchaseIntention"
SECONDARY = ("condition_satisfaction", "purchaseIntention", "perceivedRelevance",
             "perceivedDiversity", "easeOfFinding", "returnIntention")
METRICS = (PRIMARY, *SECONDARY)


def validate(rows):
    if not rows:
        raise ValueError("Empty export; no main-study results.")
    seen = set()
    for i, row in enumerate(rows, 2):
        if row.get("study_version") != "3" or row.get("study_phase") != "main":
            raise ValueError(f"Row {i}: expected v3 main study only.")
        sid = row.get("session_id", "").strip()
        if not sid or sid in seen:
            raise ValueError(f"Row {i}: missing or duplicate session ID.")
        seen.add(sid)
        if row.get("scenario_group") not in GROUPS:
            raise ValueError(f"Row {i}: invalid scenario group.")
        if set(row.get(f"system_{col}_mode") for col in "abc") != set(MODES):
            raise ValueError(f"Row {i}: invalid condition assignment.")
        for mode in MODES:
            for metric in METRICS:
                if row.get(f"{mode}_{metric}") not in {"1", "2", "3", "4", "5"}:
                    raise ValueError(f"Row {i}: missing or invalid {mode}_{metric}.")
            if row.get(f"{mode}_selected") not in {"True", "False"}:
                raise ValueError(f"Row {i}: missing or invalid selection for {mode}.")
    return rows


def compare(rows, metric, first="orchestrated", second="optimized", infer=True):
    a = [int(r[f"{first}_{metric}"]) for r in rows]
    b = [int(r[f"{second}_{metric}"]) for r in rows]
    d = [x-y for x, y in zip(a,b)]
    wins, losses = sum(x>0 for x in d), sum(x<0 for x in d)
    n = len(d)
    result = {"metric": metric, "first": first, "second": second, "n": n,
              "positive": wins, "negative": losses, "ties": n-wins-losses,
              "median_first": median(a) if n else None,
              "median_second": median(b) if n else None,
              "median_paired_difference": median(d) if n else None,
              "proportion_positive_among_non_ties": wins/(wins+losses) if wins+losses else None}
    if infer:
        result.update(p_value=None, exact_95_ci=None)
        if wins+losses:
            test = binomtest(wins, wins+losses, .5, alternative="two-sided")
            ci = test.proportion_ci(confidence_level=.95, method="exact")
            result.update(p_value=test.pvalue, exact_95_ci=[ci.low, ci.high])
        elif n:
            result["p_value"] = 1.0
    return result


def analyze(rows):
    validate(rows)
    groups = {g: [r for r in rows if r["scenario_group"] == g] for g in GROUPS}
    recovery = groups["partner_recovery"]
    primary = compare(recovery, PRIMARY)
    secondary = [compare(recovery, m) for m in SECONDARY]
    # Holm adjustment across the six planned secondary tests only.
    ordered = sorted((r for r in secondary if r["p_value"] is not None), key=lambda r:r["p_value"])
    running = 0
    for i, result in enumerate(ordered):
        running = max(running, min(1.0, (len(SECONDARY)-i)*result["p_value"]))
        result["holm_p_value"] = running
    descriptive = []
    for name, group in groups.items():
        for mode in MODES:
            descriptive.append({"group":name, "mode":mode, "n":len(group),
                "selected_count":sum(r[f"{mode}_selected"]=="True" for r in group),
                "rating_counts":{m: dict(sorted(Counter(r[f"{mode}_{m}"] for r in group).items())) for m in METRICS}})
    orders = {g: dict(Counter(" / ".join(r[f"system_{c}_mode"] for c in "abc") for r in group)) for g, group in groups.items()}
    return {"study_version":"3", "study_phase":"main", "n":len(rows),
            "group_counts":{g:len(v) for g,v in groups.items()}, "column_orders":orders,
            "primary":primary, "secondary_exploratory":secondary,
            "descriptive_by_group":descriptive}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--input", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    args = p.parse_args()
    with args.input.open(newline="", encoding="utf-8-sig") as f:
        summary = analyze(list(csv.DictReader(f)))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(summary, indent=2)+"\n", encoding="utf-8")
    print(f"Analyzed {summary['n']} main-study sessions; primary group n={summary['primary']['n']}.")


if __name__ == "__main__":
    main()
