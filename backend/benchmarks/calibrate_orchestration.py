"""Development-only calibration with a locked validation subset and reused test audit."""
import argparse
from collections import Counter
from dataclasses import asdict
import hashlib
import itertools
import json
from pathlib import Path
import sys
import time
from unittest.mock import patch

import numpy as np
import pandas as pd
from scipy.stats import binomtest

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
from benchmark_retrieval import eligible_queries, data_provenance
from benchmark_orchestration import CONDITIONS, MODIFIED, intervention, outcome, METRICS
from orchestration import RoutingWeights, prepare_routes, select_routes
from retrieval import RETRIEVAL_MODELS
from search_engine import SearchEngine

SEED = 20261226
GRID = {f"p{p:.2f}_d{d:.2f}": RoutingWeights(p, d)
        for p, d in itertools.product((0., .02, .04, .08), (0., .02, .04))}
HIT_MARGIN = .02
MRR_MARGIN = .02
NO_RESULT_MARGIN = .01
STOCKOUTS = ("partner_low_cost", "partner_high_cost", "no_partner")


def partition(train, prior_ids, prior_queries, per_category=40):
    """Select validation first, outside known prior evaluation IDs/texts.
    Split normalized query text groups, not only query IDs.
    """
    rng = np.random.default_rng(SEED)
    cal, val, used = [], [], set()
    def pick(pool, count):
        chosen = []
        for i in rng.permutation(len(pool)):
            item = pool[i]
            key = item[1].strip().lower()
            if key in used:
                continue
            chosen.append(item)
            used.add(key)
            if len(chosen) == count:
                break
        return chosen
    for cat in sorted({x[2] for x in train}):
        available = [x for x in train if x[2] == cat and str(x[0]) not in prior_ids
                     and x[1].strip().lower() not in prior_queries]
        val.extend(pick(available, per_category))
    for cat in sorted({x[2] for x in train}):
        available = [x for x in train if x[2] == cat]
        cal.extend(pick(available, per_category))
    return cal, val


def evaluate(engine, ground, cases, configs, split):
    rows = []
    labels = ground.groupby("query_id")
    for i, (qid, query, cat, exact, judged, _) in enumerate(cases, 1):
        scores = engine._semantic_relevance(query)
        catalog = engine.products
        mask = catalog.category.eq(cat)
        ranked = catalog[mask].assign(relevance=scores[mask.to_numpy()])
        ranked = ranked[ranked.relevance > 0].sort_values(["relevance","product_id"], ascending=[False,True])
        idx = ranked.index[0] if len(ranked) else None
        original = catalog.loc[idx].copy() if idx is not None else None
        target = str(original.product_id) if original is not None else None
        target_price = float(original.price) if original is not None else np.nan
        group = labels.get_group(qid)
        substitutes = set(group.loc[group.esci_label.eq("S"),"product_id"]) & judged
        for condition in CONDITIONS:
            try:
                if original is not None:
                    for field, value in intervention(condition, original).items():
                        catalog.at[idx,field] = value
                t = time.perf_counter()
                prepared = prepare_routes(engine, scores, cat)
                prep = (time.perf_counter()-t)*1000
                # Calibrated grid is identical when the preferred internal route is feasible.
                shared = None
                for name, weights in configs.items():
                    start = time.perf_counter()
                    if name == "legacy":
                        with patch.object(engine, "_semantic_relevance", return_value=scores):
                            result, triggered, trace = engine.orchestrated(query, cat, 5)
                    elif name == "adaptive":
                        result, triggered, trace = select_routes(engine, prepared, "adaptive", 5)
                    elif shared is not None:
                        result, triggered, trace, elapsed = shared
                        rows.append({"split":split,"query_id":qid,"category":cat,"condition":condition,"policy":name,
                                     "target_known_exact":int(target in exact),"routing_ms":elapsed,
                                     "triggered":int(triggered),**outcome(result,target,exact,substitutes,judged,5,target_price)})
                        continue
                    else:
                        result, triggered, trace = select_routes(engine, prepared, "calibrated", 5, weights)
                    elapsed = (time.perf_counter()-start)*1000 + (0 if name=="legacy" else prep)
                    if weights is not None and not triggered:
                        shared = (result,triggered,trace,elapsed)
                    rows.append({"split":split,"query_id":qid,"category":cat,"condition":condition,"policy":name,
                                 "target_known_exact":int(target in exact),"routing_ms":elapsed,
                                 "triggered":int(triggered),**outcome(result,target,exact,substitutes,judged,5,target_price)})
            finally:
                if original is not None:
                    for field in MODIFIED:
                        catalog.at[idx,field] = original[field]
        if i%25 == 0 or i==len(cases):
            print(f"{split}: {i}/{len(cases)}",flush=True)
    frame = pd.DataFrame(rows)
    assert len(frame) == len(cases)*len(CONDITIONS)*len(configs)
    assert not frame.duplicated(["query_id","condition","policy"]).any()
    return frame


def score_candidates(frame):
    """Select minimum paired mean price difference among candidates satisfying
    per-condition relevance/coverage tolerances and recovery invariants.
    Margins are engineering screening rules, NOT formal noninferiority tests.
    """
    rows=[]
    legacy=frame[frame.policy.eq("legacy")].set_index(["query_id","condition"])
    for name in sorted(set(frame.policy)-{"legacy","adaptive"}):
        a=frame[frame.policy.eq(name)].set_index(["query_id","condition"])
        diff=a[["exact_hit_at_k","exact_mrr","no_result","top1_price_delta_relative"]]-legacy[["exact_hit_at_k","exact_mrr","no_result","top1_price_delta_relative"]]
        mean=diff.groupby("condition").mean()
        worst_hit=float(mean.exact_hit_at_k.min())
        worst_mrr=float(mean.exact_mrr.min())
        worst_empty=float(mean.no_result.max())
        price=float(mean.loc[list(STOCKOUTS),"top1_price_delta_relative"].mean())
        high=float(mean.loc["partner_high_cost","top1_price_delta_relative"])
        eligible_target=a.reset_index().condition.isin(["partner_low_cost","partner_high_cost"])
        target_rate=float(a.reset_index().loc[eligible_target,"target_hit_at_k"].mean())
        # Only compare finite paired price deltas; coverage guards prevent gains by hiding results.
        recovery_ok=target_rate>=1-1e-9
        violation=(max(0,-HIT_MARGIN-worst_hit)+max(0,-MRR_MARGIN-worst_mrr)
                   +max(0,worst_empty-NO_RESULT_MARGIN)+max(0,price)+max(0,high)
                   +max(0,1-target_rate))
        passes=(worst_hit>=-HIT_MARGIN-1e-9 and worst_mrr>=-MRR_MARGIN-1e-9
                and worst_empty<=NO_RESULT_MARGIN+1e-9 and np.isfinite(price)
                and price<=0 and high<=0 and recovery_ok)
        rows.append(dict(policy=name,worst_hit_delta=worst_hit,worst_mrr_delta=worst_mrr,
                         worst_no_result_delta=worst_empty,mean_stockout_price_delta=price,
                         high_cost_price_delta=high,target_recovery_rate=target_rate,
                         passes=passes,violation=violation))
    return pd.DataFrame(rows).sort_values(["passes","violation","mean_stockout_price_delta","policy"],
                                         ascending=[False,True,True,True])


def summarize(frame, dest, candidate):
    dest.mkdir(parents=True, exist_ok=True)
    frame.to_csv(dest/"per_query.csv",index=False,float_format="%.8f")
    frame.groupby(["condition","policy"]).agg(queries=("query_id","size"),**{m:(m,"mean") for m in METRICS}).to_csv(dest/"summary.csv",float_format="%.6f")
    frame.groupby(["category","condition","policy"]).agg(queries=("query_id","size"),**{m:(m,"mean") for m in METRICS}).to_csv(dest/"by_category.csv",float_format="%.6f")
    if candidate is None or candidate not in set(frame.policy):
        return
    rng=np.random.default_rng(SEED)
    records=[]
    tests=[]
    for condition,part in frame.groupby("condition"):
        for metric in ("exact_hit_at_k","exact_mrr","top1_price_delta_relative","target_hit_at_k","acceptable_hit_at_k"):
            vals=part.pivot(index="query_id",columns="policy",values=metric)
            d=(vals[candidate]-vals.legacy).dropna().to_numpy(float)
            if not len(d): continue
            means=d[rng.integers(0,len(d),size=(2000,len(d)))].mean(axis=1)
            lo,hi=np.quantile(means,[.025,.975])
            records.append(dict(condition=condition,metric=metric,paired_queries=len(d),delta=d.mean(),ci95_low=lo,ci95_high=hi))
            if metric=="exact_hit_at_k":
                better=int((d>0).sum()); worse=int((d<0).sum())
                tests.append(dict(condition=condition,better=better,worse=worse,p_value=binomtest(better,better+worse,.5).pvalue if better+worse else 1.))
    pd.DataFrame(records).to_csv(dest/"paired_bootstrap.csv",index=False,float_format="%.6f")
    t=pd.DataFrame(tests)
    order=np.argsort(t.p_value.to_numpy())
    t["holm_p_value"]=1.
    t.loc[order,"holm_p_value"]=np.minimum(1,np.maximum.accumulate(t.p_value.to_numpy()[order]*(len(order)-np.arange(len(order)))))
    t.to_csv(dest/"paired_exact_tests.csv",index=False,float_format="%.6f")


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--data-dir",type=Path,required=True)
    p.add_argument("--output-dir",type=Path,required=True)
    p.add_argument("--model",choices=RETRIEVAL_MODELS,default="bm25")
    p.add_argument("--per-category",type=int,default=40)
    p.add_argument("--prior-dev",type=Path,default=BACKEND/"benchmarks/orchestration_results/bm25/train/per_query.csv.gz")
    args=p.parse_args()
    if args.per_category<1: p.error("per-category must be positive")
    dest=args.output_dir/args.model
    dest.mkdir(parents=True,exist_ok=True)
    engine=SearchEngine(str(args.data_dir/"products.csv"),retrieval_model=args.model)
    ground=pd.read_csv(args.data_dir/"query_products.csv",dtype={"product_id":str})
    key=ground["query"].str.strip().str.lower()
    overlap=set(ground.assign(key=key).groupby("key").split.nunique().loc[lambda n:n>1].index)
    ground=ground[~key.isin(overlap)]
    train=list(eligible_queries(engine,ground,"train"))
    old=pd.read_csv(BACKEND/"data/query_products.csv",usecols=["query_id","query"],dtype={"query_id":str})
    prior_dev=set(pd.read_csv(args.prior_dev,usecols=["query_id"],dtype={"query_id":str}).query_id)
    prior_ids=set(old.query_id)|prior_dev
    prior_text=set(old["query"].str.strip().str.lower())|set(ground.loc[ground.query_id.astype(str).isin(prior_dev),"query"].str.strip().str.lower())
    cal,val=partition(train,prior_ids,prior_text,args.per_category)
    assert set(x[0] for x in cal).isdisjoint(x[0] for x in val)
    assert set(x[1].strip().lower() for x in cal).isdisjoint(x[1].strip().lower() for x in val)
    pd.DataFrame([dict(query_id=x[0],category=x[2],partition=label) for label,cases in (("calibration",cal),("validation",val)) for x in cases]).to_csv(dest/"development_partition.csv",index=False)
    print("calibration",len(cal),Counter(x[2] for x in cal),"validation",len(val),Counter(x[2] for x in val),flush=True)
    configurations={"legacy":None,"adaptive":None,**GRID}
    frame=evaluate(engine,ground,cal,configurations,"calibration")
    rank=score_candidates(frame)
    rank.to_csv(dest/"grid_selection.csv",index=False,float_format="%.8f")
    best=rank.iloc[0]
    candidate=str(best.policy)
    frozen={"model":args.model,"candidate":candidate,"weights":asdict(GRID[candidate]),
            "calibration_eligible":bool(best.passes),"selection_if_no_pass":"legacy; evaluate least-violating exploratory candidate separately",
            "calibration_queries":len(cal),"validation_queries":len(val),"seed":SEED,
            "grid":{k:asdict(v) for k,v in GRID.items()},
            "margins":{"hit_at_5":HIT_MARGIN,"mrr":MRR_MARGIN,"no_result":NO_RESULT_MARGIN},
            "objective":"minimize average equal-condition paired relative top1 price delta on stockouts subject to per-condition relevance and coverage, nonpositive high-cost delta, full feasible-target retention",
            **data_provenance(args.data_dir)}
    (dest/"frozen_config.json").write_text(json.dumps(frozen,indent=2)+"\n")
    summarize(frame,dest/"calibration",candidate)
    print("Frozen",candidate,"eligible",bool(best.passes),flush=True)
    # The selected weights are fixed BEFORE any validation or test outcomes are evaluated.
    configs={"legacy":None,"adaptive":None,candidate:GRID[candidate]}
    vf=evaluate(engine,ground,val,configs,"validation")
    summarize(vf,dest/"validation",candidate)
    verdict=score_candidates(vf)
    verdict.to_csv(dest/"validation_gate.csv",index=False,float_format="%.8f")
    decision={"candidate":candidate,"calibration_eligible":bool(best.passes),
              "validation_eligible":bool(verdict.iloc[0].passes),
              "recommended_policy":"calibrated" if bool(best.passes and verdict.iloc[0].passes) else "legacy",
              "note":"Internal screening, not deployment approval; test has been examined in Phases 2–3."}
    (dest/"decision.json").write_text(json.dumps(decision,indent=2)+"\n")
    test=list(eligible_queries(engine,ground,"test"))
    tf=evaluate(engine,ground,test,configs,"reused_test")
    summarize(tf,dest/"reused_test",candidate)
    print(json.dumps(decision,indent=2),flush=True)


if __name__=="__main__":
    main()
