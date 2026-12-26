"""Isolated study acceptance check; produces synthetic test records, never participant data."""
import argparse
import csv
import hashlib
import io
import json
import os
from pathlib import Path
import random
import sys
import tempfile
from collections import Counter
from unittest.mock import patch

import pandas as pd
from fastapi.testclient import TestClient

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
from evaluator import Evaluator
from experiment_store import ExperimentStore, MODES
from orchestration import RoutingWeights
from search_engine import SearchEngine

# Four UI default configurations and four less restrictive alternatives.
GENERAL_TASKS = [
    ("phone_default", "phone between Rs 20000 and Rs 60000 at least 4GB RAM at least 64GB storage 5.5 to 6.7 inch",
     dict(category="phone", min_price=20000,max_price=60000,min_ram_gb=4,min_storage_gb=64,min_screen_size=5.5,max_screen_size=6.7)),
    ("laptop_default", "black laptop between Rs 40000 and Rs 80000 16GB RAM 512GB storage 15 to 17.5 inch",
     dict(category="laptop",min_price=40000,max_price=80000,min_ram_gb=16,min_storage_gb=512,min_screen_size=15,max_screen_size=17.5,color="black")),
    ("watch_default","black GPS watch between Rs 5000 and Rs 35000",
     dict(category="watch",min_price=5000,max_price=35000,color="black",feature="gps")),
    ("refrigerator_default","black refrigerator between Rs 25000 and Rs 80000 3 to 4.5 cu ft",
     dict(category="refrigerator",min_price=25000,max_price=80000,color="black",min_capacity_cu_ft=3,max_capacity_cu_ft=4.5)),
    ("phone_relaxed","phone under Rs 60000 with 128GB storage",dict(category="phone",max_price=60000,min_storage_gb=128)),
    ("laptop_relaxed","laptop under Rs 100000 with 8GB RAM",dict(category="laptop",max_price=100000,min_ram_gb=8)),
    ("watch_relaxed","watch under Rs 35000",dict(category="watch",max_price=35000)),
    ("refrigerator_relaxed","refrigerator under Rs 80000",dict(category="refrigerator",max_price=80000)),
]
RATINGS = ("overallSatisfaction","perceivedRelevance","perceivedDiversity","easeOfFinding",
           "purchaseIntention","returnIntention","repeatPurchaseIntention")


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def general_diagnostics(engine):
    records=[]
    for case,query,requirements in GENERAL_TASKS:
        parsed=engine.parse_query(query,requirements["category"])
        range_keys=("min_screen_size","max_screen_size","min_capacity_cu_ft","max_capacity_cu_ft")
        missing=[k for k in range_keys if k in requirements and parsed.get(k)!=requirements[k]]
        counts=[0,0]
        for _,row in engine.products[engine.products.category==requirements["category"]].iterrows():
            if row.internal_stock and engine._constraint_score(row,requirements)==1:
                counts[0]+=1
            elif not row.internal_stock and row.partner_available:
                row=row.copy()
                row["final_price"]=row.partner_price
                if engine._constraint_score(row,requirements)==1:
                    counts[1]+=1
        records.append(dict(task=case,query=query,requirements=json.dumps(requirements,sort_keys=True),
                            parsed=json.dumps(parsed,sort_keys=True),internal_full_matches=counts[0],
                            partner_full_matches=counts[1],range_mismatches=";".join(missing)))
    return pd.DataFrame(records)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--data-dir", type=Path, required=True)
    p.add_argument("--output-dir", type=Path, required=True)
    p.add_argument("--config", type=Path, default=BACKEND/"benchmarks/calibration_results/hybrid_minilm/frozen_config.json")
    p.add_argument("--smoke-bm25", action="store_true", help="Test API plumbing only without MiniLM; not selected-model validation.")
    args=p.parse_args()
    config=json.loads(args.config.read_text())
    decision=json.loads(args.config.with_name("decision.json").read_text())
    assert config["model"]=="hybrid_minilm" and config["candidate"]==decision["candidate"]
    assert decision["calibration_eligible"] and decision["validation_eligible"] and decision["recommended_policy"]=="calibrated"
    assert digest(args.data_dir/"products.csv")==config["catalog_sha256"]
    assert digest(args.data_dir/"query_products.csv")==config["labels_sha256"]
    model="bm25" if args.smoke_bm25 else config["model"]
    engine=SearchEngine(str((args.data_dir/"products.csv").resolve()),retrieval_model=model,
                        orchestration_policy="calibrated",routing_weights=RoutingWeights(**config["weights"]),
                        embedding_model=os.environ.get("STUDY_PREFLIGHT_MODEL_PATH", "sentence-transformers/all-MiniLM-L6-v2"))
    catalog=engine.products.set_index("product_id")
    assert catalog.index.is_unique
    scenarios=json.loads((BACKEND/"data/scenarios.json").read_text())
    spec=scenarios["specific"]
    sizes=Counter(s["scenario_type"] for s in spec)
    assert sizes=={"normal":8,"partner_recovery":8,"substitute_only":8}
    for s in spec:
        row=catalog.loc[s["target_product_id"]]
        assert row.category==s["category"]
        assert row.product_title==s["target_product_title"]
        assert int(row.internal_stock)==int(s["internal_stock"])
        assert int(row.partner_available)==int(s["partner_available"])
    rows=[]; blockers=[]; general_index=0; seen=set(); assignments=Counter()
    # API import itself creates a store; set its path BEFORE import. Nothing is
    # written to any live, default or user-specified study database.
    with tempfile.TemporaryDirectory(prefix="study-preflight-") as temp, patch.dict(os.environ,{
        "EXPERIMENT_DB_PATH":str(Path(temp)/"synthetic.db"),"EXPERIMENT_PHASE":"pilot",
        "EXPERIMENT_MODEL":"legacy",
        "RESEARCHER_ACCESS_TOKEN":"preflight-test-token"}):
        import api
        store=ExperimentStore(str(Path(temp)/"synthetic.db"))
        random.seed(20261226)
        with patch.multiple(api,engine=engine,evaluator=Evaluator(engine),store=store,STUDY_PHASE="pilot"), TestClient(api.app) as client:
            def request(method,path,**kwargs):
                response=client.request(method,path,**kwargs)
                assert response.status_code==200, f"{path}: {response.status_code} {response.text}"
                return response.json()
            auth={"Authorization":"Bearer preflight-test-token"}
            assert request("GET","/health")["products"]==len(catalog)
            assert client.get("/experiments/export.csv").status_code==401
            assert client.get("/experiments/summary").status_code==401
            for i in range(32):
                sid=f"synthetic-preflight-{i:05d}"
                consent={"session_id":sid,"consent_given":True,"adult_confirmed":True}
                a=request("POST","/experiments/session",json=consent)
                assert a==request("POST","/experiments/session",json=consent)
                sc=a["scenario"]; group=a["group"]; assignments[group]+=1
                if sc:
                    task=sc["id"]; query=sc["reference_query"]; category=sc["category"]
                    constraints=None; target=sc["target_product_id"]
                else:
                    task,query,constraints=GENERAL_TASKS[general_index];general_index+=1
                    category=constraints["category"]; target=None
                assert task not in seen;seen.add(task)
                result=request("POST","/experiments/run",json={"session_id":sid,"query":query,"category":category,"target_constraints":constraints})
                assert result["category"]==category
                assert result["search_type"]==("specific" if sc else "general")
                assert [x["conditionId"] for x in result["orderedColumns"]]==[x["conditionId"] for x in a["assignment"]["columns"]]
                assert set(result["byCondition"])==set(MODES)
                ratings={}
                for mode in MODES:
                    data=result["byCondition"][mode];items=data["results"]; ev=data["evaluation"]
                    ids=[x["product_id"] for x in items]
                    assert len(ids)==len(set(ids))<=5
                    assert [x["rank"] for x in items]==list(range(1,len(ids)+1))
                    for item in items:
                        prod=catalog.loc[item["product_id"]]
                        assert item["category"]==prod.category==category
                        if item["source"]=="partner":
                            assert mode=="orchestrated" and prod.partner_available==1 and prod.internal_stock==0
                            assert item["final_price"]==prod.partner_price and item["partner_delivery_days"]==prod.partner_delivery_days
                        else:
                            assert item["source"]=="internal" and prod.internal_stock==1
                            assert item["final_price"]==prod.price and item["partner_delivery_days"] is None
                    if target:
                        expected_rank=ids.index(target)+1 if target in ids else None
                        assert ev["target_rank"]==expected_rank and ev["target_success"]==(expected_rank is not None)
                        if group=="normal" and target not in ids: blockers.append(f"{task}/{mode}: in-stock target missing")
                        if group=="partner_recovery":
                            if mode!="orchestrated": assert target not in ids
                            elif not any(x["product_id"]==target and x["source"]=="partner" for x in items):
                                blockers.append(f"{task}: partner target not recovered")
                            elif not data["orchestration_triggered"]: blockers.append(f"{task}: recovery trigger not reported")
                        if group=="substitute_only": assert target not in ids
                    else:
                        assert set(ev["product_match_percent"])==set(ids)
                        # Direct check of the participant-selected requirements, not the query parser.
                        expected=api.evaluator.evaluate_general(constraints,items)
                        assert all(ev[k]==v for k,v in expected.items())
                    ratings[mode]={key:4 for key in RATINGS}
                    ratings[mode].update(targetRetrievalOutcome="alternative" if items else "none",selectedProductId=ids[0] if items else None)
                    rows.append(dict(task=task,category=category,group=group,mode=mode,returned=len(items),
                                     target_success=ev["target_success"],target_rank=ev.get("target_rank"),
                                     best_match_percent=ev.get("best_match_percent"),
                                     orchestration_triggered=data["orchestration_triggered"]))
                q={"preferred_condition":"no_preference","condition_ratings":ratings,
                   "background":{"age_group":"prefer_not_to_say","shopping_frequency":"prefer_not_to_say",
                                 "electronics_experience":"prefer_not_to_say","search_familiarity":"prefer_not_to_say"},
                   "comments":"SYNTHETIC PREFLIGHT ONLY"}
                payload={"session_id":sid,"task_id":result["task_id"],"questionnaire":q}
                with patch.dict(ratings["baseline"],{"selectedProductId":"not-a-returned-product"}):
                    assert client.post("/experiments/submit",json=payload).status_code==409
                first=request("POST","/experiments/submit",json=payload)
                assert first==request("POST","/experiments/submit",json=payload)
                print(f"{i+1}/32 {task}",flush=True)
            assert len(seen)==32 and assignments=={"normal":8,"partner_recovery":8,"substitute_only":8,"general":8}
            assert request("GET","/experiments/summary",headers=auth)["total_submissions"]==32
            assert request("GET","/experiments/summary?phase=main",headers=auth)["total_submissions"]==0
            export=client.get("/experiments/export.csv",headers=auth)
            assert export.status_code==200
            exported=list(csv.DictReader(io.StringIO(export.text)))
            assert len(exported)==32 and all(x["study_phase"]=="pilot" and x["study_version"]=="3" for x in exported)
    frame=pd.DataFrame(rows)
    args.output_dir.mkdir(parents=True,exist_ok=True)
    frame.to_csv(args.output_dir/"scenario_checks.csv",index=False)
    diagnostics=general_diagnostics(engine)
    diagnostics.to_csv(args.output_dir/"general_diagnostics.csv",index=False)
    report={"synthetic_only":True,"model":model,"candidate":config["candidate"],"selected_model_run":not args.smoke_bm25,
            "catalog_sha256":config["catalog_sha256"],"products":len(catalog),"sessions":32,"mode_checks":len(frame),
            "api_and_export_checks_passed":True,"scenario_blockers":blockers,
            "scenario_gate_passed":not blockers,
            "query_range_issues":diagnostics.loc[diagnostics.range_mismatches.ne(""),"task"].tolist(),
            "participant_collection_approved":False}
    (args.output_dir/"preflight.json").write_text(json.dumps(report,indent=2)+"\n")
    print(json.dumps(report,indent=2))
    # Diagnose the two observed misses without changing the model, targets or queries.
    details = []
    for case in spec:
        if case["id"] not in ("laptop_partner_recovery_2", "phone_normal_1"):
            continue
        q, cat, target = case["reference_query"], case["category"], case["target_product_id"]
        lexical = engine.retrieval_index.bm25.score(q)
        dense = engine.retrieval_index.dense.score(q)
        scores = 0.5 * lexical + 0.5 * dense
        ranked = engine.products.assign(lexical=lexical, dense=dense, score=scores)
        ranked = ranked[ranked.category.eq(cat)].sort_values(["score", "product_id"], ascending=[False, True])
        fields = ["product_id", "product_title", "internal_stock", "partner_available", "lexical", "dense", "score"]
        target_ranking = ranked.reset_index(drop=True)
        global_rank = int(target_ranking.index[target_ranking.product_id.eq(target)][0]) + 1
        item = ranked[ranked.product_id.eq(target)].iloc[0][fields].to_dict()
        internal = ranked[ranked.internal_stock.eq(1)].reset_index(drop=True)
        internal_rank = int(internal.index[internal.product_id.eq(target)][0]) + 1 if target in set(internal.product_id) else None
        results = {}
        for mode in MODES:
            result = engine.search(q, mode, category=cat, search_type="specific", k=5)
            results[mode] = {"triggered":result["orchestration_triggered"], "decision_trace":result["decision_trace"], "results":result["results"]}
        details.append(dict(case=case["id"], query=q, target=item, category_rank=global_rank,
                            internal_rank=internal_rank, top_category=ranked.head(10)[fields].to_dict("records"),
                            top_internal=internal.head(10)[fields].to_dict("records"), results=results))
    (args.output_dir/"miss_diagnostics.json").write_text(json.dumps(details, indent=2)+"\n")
    print("MISS_DIAGNOSTICS", json.dumps(details), flush=True)
    if blockers or report["query_range_issues"]: sys.exit(2)


if __name__=="__main__":
    main()
