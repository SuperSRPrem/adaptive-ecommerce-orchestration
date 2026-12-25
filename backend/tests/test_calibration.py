import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

BACKEND=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(BACKEND),str(BACKEND/"benchmarks"),str(BACKEND/"scripts")]
from orchestration import RoutingWeights, prepare_routes, select_routes
from search_engine import SearchEngine
from calibrate_orchestration import partition, score_candidates, CONDITIONS
from catalog_validation import generate, analyze


class CalibrationTests(unittest.TestCase):
    def test_partition_disjoint_and_exclusion(self):
        rows=[(str(i),f"query {i}","phone",set(),set(),True) for i in range(20)]
        rows.append(("21","QUERY 8","phone",set(),set(),True))
        a,b=partition(rows,{"1","2"},{"query 8"},4)
        self.assertEqual(len(a),4)
        self.assertEqual(len(b),4)
        self.assertTrue(set(x[0] for x in a).isdisjoint(x[0] for x in b))
        self.assertTrue({x[1].lower() for x in a}.isdisjoint(x[1].lower() for x in b))
        self.assertTrue({"1","2"}.isdisjoint(x[0] for x in b))
        self.assertNotIn("query 8",{x[1].lower() for x in b})
        self.assertEqual((a,b),partition(rows,{"1","2"},{"query 8"},4))

    def test_selector_rejects_cheaper_but_inaccurate(self):
        rows=[]
        for cond in CONDITIONS:
            for q in range(10):
                for policy in ("legacy","adaptive","good","bad"):
                    rows.append(dict(query_id=q,condition=cond,policy=policy,
                                     exact_hit_at_k=int(policy!="bad"),exact_mrr=1. if policy!="bad" else 0.,
                                     no_result=0,top1_price_delta_relative={"legacy":.4,"adaptive":.1,"good":.2,"bad":-.6}[policy],
                                     target_hit_at_k=1))
        result=score_candidates(pd.DataFrame(rows))
        self.assertEqual(result.iloc[0].policy,"good")
        self.assertTrue(result.iloc[0].passes)
        self.assertFalse(result.iloc[1].passes)

    def test_invalid_configuration(self):
        for bad in (-.01,2.,np.nan,np.inf):
            with self.assertRaises(ValueError): RoutingWeights(bad,.02)
        with self.assertRaises(ValueError): SearchEngine(orchestration_policy="calibrated")

    def test_calibrated_gate_and_constraints(self):
        with tempfile.TemporaryDirectory() as temp:
            rows=[{"product_id":i,"product_title":f"{i} phone","product_text":f"{i} phone",
                   "product_brand":i,"product_color":"black","category":"phone",
                   "internal_stock":stock,"partner_available":1,"price":price,
                   "partner_price":quote,"partner_delivery_days":days}
                  for i,stock,price,quote,days in (("A",1,100,120,7),("B",1,200,200,1),("C",0,80,80,1))]
            path=Path(temp)/"products.csv"
            pd.DataFrame(rows).to_csv(path,index=False)
            e=SearchEngine(str(path),orchestration_policy="calibrated",routing_weights=RoutingWeights(.08,.04))
            scores=np.array([1.,.99,.95])
            prepared=prepare_routes(e,scores,"phone")
            no_penalty,_,_=select_routes(e,prepared,"internal_only",2)
            got,trigger,_=select_routes(e,prepared,"calibrated",2,e.routing_weights)
            self.assertFalse(trigger)
            self.assertEqual(got.product_id.tolist(),no_penalty.product_id.tolist())
            self.assertEqual(got.product_id.tolist(),["A","B"])
            inv=e.products.copy()
            inv.loc[0,"internal_stock"]=0
            prepared=prepare_routes(e,scores,"phone",{"max_price":100,"max_delivery_days":2},inventory=inv)
            got,trigger,_=select_routes(e,prepared,"calibrated",2,e.routing_weights)
            self.assertTrue(trigger)
            self.assertEqual(got.product_id.tolist(),["C"])
            self.assertTrue(got.final_price.le(100).all())


class AuditTests(unittest.TestCase):
    def test_blinding_and_review_validation(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            raw=pd.DataFrame({"product_id":["a","b","c","d"],"product_title":["phone A","phone B","watch C","case D"]})
            raw.to_parquet(root/"raw.parquet",index=False)
            pd.DataFrame({"product_id":["a","c"],"category":["phone","watch"]}).to_csv(root/"catalog.csv",index=False)
            generate(root/"raw.parquet",root/"catalog.csv",root/"audit",1,2)
            key=pd.read_csv(root/"audit/audit_key.csv")
            template=pd.read_csv(root/"audit/review_template.csv")
            self.assertEqual(set(template.columns),{"audit_id","product_title","review_label","review_note"})
            self.assertEqual(len(template),4)
            with self.assertRaises(ValueError):
                analyze(root/"audit/audit_key.csv",root/"audit/review_template.csv",root/"audit/review_template.csv",root/"result")
            template["review_label"]=template.product_title.map({"phone A":"phone","phone B":"phone","watch C":"watch","case D":"other"})
            template.to_csv(root/"review_a.csv",index=False)
            template.to_csv(root/"review_b.csv",index=False)
            analyze(root/"audit/audit_key.csv",root/"review_a.csv",root/"review_b.csv",root/"result")
            output=pd.read_csv(root/"result/weighted_estimates.csv").iloc[0]
            self.assertAlmostEqual(output.candidate_weighted_accuracy,.75)
            self.assertAlmostEqual(output.accepted_weighted_precision,1)
            self.assertAlmostEqual(output.rejected_device_fraction,.5)


if __name__=="__main__":
    unittest.main()
