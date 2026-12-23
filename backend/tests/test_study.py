import csv
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from fastapi.testclient import TestClient
import api
from experiment_store import ExperimentStore, MODES


class StudyTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = ExperimentStore(os.path.join(self.temp.name, "study.db"))
        self.patcher = patch.object(api, "store", self.store)
        self.patcher.start()
        self.phase = patch.object(api, "STUDY_PHASE", "pilot")
        self.phase.start()
        self.token = patch.dict(os.environ, {"RESEARCHER_ACCESS_TOKEN": "test-only-access-key"})
        self.token.start()
        self.client = TestClient(api.app)
        self.auth = {"Authorization": "Bearer test-only-access-key"}

    def tearDown(self):
        self.client.close()
        self.token.stop()
        self.phase.stop()
        self.patcher.stop()
        self.temp.cleanup()

    def consent(self, index):
        sid = f"test-study-session-{index:05d}"
        response = self.client.post("/experiments/session", json={"session_id": sid, "consent_given": True, "adult_confirmed": True})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def test_balanced_and_stable_allocations(self):
        from collections import Counter
        allocations = [self.consent(i) for i in range(24)]
        self.assertEqual(Counter(a["group"] for a in allocations), {"normal": 6, "partner_recovery": 6, "substitute_only": 6, "general": 6})
        for group in {a["group"] for a in allocations}:
            self.assertEqual(len({tuple(c["conditionId"] for c in a["assignment"]["columns"]) for a in allocations if a["group"] == group}), 6)
        self.assertEqual(self.consent(0), allocations[0])
        self.assertEqual(self.client.post("/experiments/session", json={"session_id": "test-study-session-minor", "consent_given": True, "adult_confirmed": False}).status_code, 422)

    def test_recorded_results_choices_and_export(self):
        allocations = [self.consent(i) for i in range(4)]
        for a in allocations:
            sc = a["scenario"]
            req = {"session_id": a["session_id"], "query": sc["reference_query"] if sc else "black laptop under 80000",
                   "category": sc["category"] if sc else "laptop", "target_constraints": None if sc else {"category":"laptop","max_price":80000,"color":"black"}}
            res = self.client.post("/experiments/run", json=req)
            self.assertEqual(res.status_code, 200, res.text)
            results = res.json()
            ratings = {}
            for mode in MODES:
                products = results["byCondition"][mode]["results"]
                ratings[mode] = {k: 4 for k in ("overallSatisfaction","perceivedRelevance","perceivedDiversity","easeOfFinding","purchaseIntention","returnIntention","repeatPurchaseIntention")}
                ratings[mode].update(targetRetrievalOutcome="alternative", selectedProductId=products[0]["product_id"] if products else None)
            ratings["baseline"]["selectedProductId"] = None
            q = {"preferred_condition":"optimized", "condition_ratings":ratings, "background":{"age_group":"18-20","shopping_frequency":"monthly","electronics_experience":"yes","search_familiarity":"very"}}
            payload = {"session_id":a["session_id"],"task_id":results["task_id"],"questionnaire":q}
            with patch.dict(ratings["baseline"], {"selectedProductId":"fake-product"}):
                self.assertEqual(self.client.post("/experiments/submit", json=payload).status_code, 409)
            self.assertEqual(self.client.post("/experiments/submit", json={**payload,"task_id":99999}).status_code, 409)
            first = self.client.post("/experiments/submit", json=payload)
            self.assertEqual(first.status_code, 200, first.text)
            self.assertEqual(first.json(), self.client.post("/experiments/submit", json=payload).json())
        for endpoint in ("/experiments/summary", "/experiments/export.csv"):
            self.assertEqual(self.client.get(endpoint).status_code, 401)
            self.assertEqual(self.client.get(endpoint, headers={"Authorization":"Bearer wrong"}).status_code, 401)
        with patch.dict(os.environ, {"RESEARCHER_ACCESS_TOKEN": ""}):
            self.assertEqual(self.client.get("/experiments/summary", headers=self.auth).status_code, 503)
        summary = self.client.get("/experiments/summary", headers=self.auth).json()
        self.assertEqual(summary["total_submissions"], 4)
        self.assertEqual(summary["condition_choice_counts"]["baseline"], {"selected":0,"none":4})
        self.assertEqual(summary["condition_rating_means"]["optimized"]["purchaseIntention"], 4)
        self.assertEqual(summary["questionnaire_means"]["purchase_intention"], None)
        self.assertEqual(self.client.get("/experiments/summary?phase=main",headers=self.auth).json()["total_submissions"], 0)
        rows = list(csv.DictReader(io.StringIO(self.client.get("/experiments/export.csv", headers=self.auth).text)))
        self.assertEqual(len(rows), 4)
        for row in rows:
            self.assertEqual(row["study_version"], "3")
            self.assertEqual(row["study_phase"], "pilot")
            self.assertEqual(row["baseline_selected"], "False")
            self.assertEqual(row["optimized_purchaseIntention"], "4")
            self.assertEqual(row["purchase_intention"], "")
            self.assertEqual(row["age_group"], "18-20")
            self.assertNotIn(None, row)
            if row["search_type"] == "general":
                self.assertEqual(row["optimized_reciprocal_rank"], "")
                self.assertNotEqual(row["optimized_constraint_match_percent"], "")
            else:
                self.assertNotEqual(row["optimized_reciprocal_rank"], "")
                self.assertEqual(row["optimized_constraint_match_percent"], "")

if __name__ == "__main__":
    unittest.main()
