"""Small integration check of general-search constraints on the existing study scenarios."""
import argparse
import json
import sys
from pathlib import Path

import pandas as pd

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
from evaluator import Evaluator
from search_engine import SearchEngine
from orchestration import prepare_routes, RoutingWeights


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output-dir", type=Path, required=True)
    p.add_argument("--calibration-config", type=Path, help="Frozen calibration JSON; opt-in experimental policy")
    args = p.parse_args()
    engine = SearchEngine()
    policies = ["optimized_internal", "legacy", "adaptive"]
    if args.calibration_config:
        engine.routing_weights = RoutingWeights(**json.loads(args.calibration_config.read_text())["weights"])
        policies.append("calibrated")
    evaluator = Evaluator(engine)
    scenarios = json.loads((BACKEND / "data" / "scenarios.json").read_text())["general"]
    rows = []
    for scenario in scenarios:
        for condition in ("original", "two_day_limit", "partner_within_limit", "partner_exceeds_limit"):
            query = scenario["reference_query"] + (" within 2 days" if condition != "original" else "")
            constraints = engine.parse_query(query, scenario["category"])
            before = prepare_routes(engine, engine._semantic_relevance(query),
                                    scenario["category"], constraints, "general")
            target = before.target_id
            idxs = engine.products.index[engine.products.product_id.astype(str).eq(target)]
            idx = idxs[0] if len(idxs) else None
            fields = ["internal_stock", "partner_available", "partner_price", "partner_delivery_days"]
            original = engine.products.loc[idx, fields].copy() if idx is not None else None
            try:
                if condition.startswith("partner_") and idx is not None:
                    cap = constraints.get("max_price", engine.products.at[idx, "price"])
                    quote = min(engine.products.at[idx, "price"], cap)
                    engine.products.loc[idx, fields] = [0, 1, quote, 1 if condition == "partner_within_limit" else 7]
                for policy in policies:
                    engine.orchestration_policy = "legacy" if policy == "optimized_internal" else policy
                    response = engine.search(query, "optimized" if policy == "optimized_internal" else "orchestrated",
                                             scenario["category"], "general", 5)
                    constraints = response["parsed_constraints"]
                    results = response["results"]
                    evaluation = evaluator.evaluate_general(scenario["target_constraints"], results)
                    bad_price = sum(
                        (constraints.get("max_price", float("inf")) < r["final_price"]
                         or constraints.get("min_price", -float("inf")) > r["final_price"])
                        for r in results)
                    bad_delay = sum(
                        r["source"] == "partner" and "max_delivery_days" in constraints
                        and (r["partner_delivery_days"] is None or r["partner_delivery_days"] > constraints["max_delivery_days"])
                        for r in results)
                    rows.append({"scenario_id": scenario["id"], "category": scenario["category"],
                                 "condition": condition, "policy": policy, "returned": len(results),
                                 "full_match": int(evaluation["target_success"]), "best_match": evaluation["best_match"],
                                 "budget_violations": bad_price, "partner_deadline_violations": bad_delay,
                                 "target_partner_returned": int(any(r["source"] == "partner" and r["product_id"] == target for r in results)),
                                 "partner_results": sum(r["source"] == "partner" for r in results)})
            finally:
                if idx is not None:
                    engine.products.loc[idx, fields] = original
    frame = pd.DataFrame(rows)
    assert frame.loc[frame.policy.isin(["adaptive", "calibrated"]), ["budget_violations", "partner_deadline_violations"]].to_numpy().sum() == 0
    assert not frame.loc[frame.policy.isin(["adaptive", "calibrated"]) & (frame.condition == "partner_exceeds_limit"), "target_partner_returned"].any()
    args.output_dir.mkdir(parents=True, exist_ok=True)
    frame.to_csv(args.output_dir / "general_scenarios.csv", index=False)
    summary = frame.groupby(["condition", "policy"]).agg(
        cases=("scenario_id", "size"), full_match_rate=("full_match", "mean"),
        mean_best_match=("best_match", "mean"), budget_violations=("budget_violations", "sum"),
        partner_deadline_violations=("partner_deadline_violations", "sum"),
        partner_results=("partner_results", "sum"), target_partner_returned=("target_partner_returned", "sum")).reset_index()
    summary.to_csv(args.output_dir / "general_summary.csv", index=False)
    print(summary.to_string(index=False))


if __name__ == "__main__":
    main()
