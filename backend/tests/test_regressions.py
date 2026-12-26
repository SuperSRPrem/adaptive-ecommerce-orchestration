import csv
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from evaluator import Evaluator
from experiment_store import ExperimentStore
from search_engine import SearchEngine


class SearchRegressions(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.engine = SearchEngine()

    def test_price_and_non_price_numbers(self):
        engine = self.engine
        for query, price in [
            ("phone under Rs 50000", 50000),
            ("phone under Rs. 50,000", 50000),
            ("phone under INR 1,20,000", 120000),
            ("phone under ₹50,000.", 50000),
            ("laptop under 1.2 lakh", 120000),
            ("5-in-1 fridge for 2-3 people under 78000", 78000),
        ]:
            with self.subTest(query=query):
                self.assertEqual(engine.parse_query(query).get("max_price"), price)
        self.assertEqual(engine.parse_query("phone between ₹20,000 and Rs. 60,000"), {"min_price": 20000, "max_price": 60000})
        parsed = engine.parse_query("at least 8 GB RAM with 5.5-6.7 inch display")
        self.assertEqual(parsed, {"min_ram_gb": 8, "min_screen_size": 5.5, "max_screen_size": 6.7})
        self.assertNotIn("brand", engine.parse_query("watch with storage"))
        self.assertEqual(engine.parse_query("rose gold watch")["color"], "rose gold")

    def test_measurement_ranges_and_capacity_limits(self):
        engine = self.engine
        for query in (
            "5.5 to 6.7 inch phone", "5.5 inch to 6.7 inch phone",
            "5.5–6.7 inches phone", "between 5.5 and 6.7 inches",
        ):
            with self.subTest(query=query):
                self.assertEqual(engine.parse_query(query, "phone"),
                                 {"min_screen_size": 5.5, "max_screen_size": 6.7})
        for query in ("3 to 4.5 cu ft", "3 cu. ft. - 4.5 cu. ft.",
                      "between 3 and 4.5 cubic feet"):
            with self.subTest(query=query):
                self.assertEqual(engine.parse_query(query, "refrigerator"),
                                 {"min_capacity_cu_ft": 3, "max_capacity_cu_ft": 4.5})
        self.assertEqual(engine.parse_query("up to 2.5 cu ft fridge", "refrigerator"),
                         {"max_capacity_cu_ft": 2.5})
        self.assertEqual(engine.parse_query("5 cu ft fridge", "refrigerator"),
                         {"min_capacity_cu_ft": 5})
        parsed = engine.parse_query("phone between Rs 20000 and Rs 60000 with 5.5 to 6.7 inch", "phone")
        self.assertEqual(parsed, {"min_price": 20000, "max_price": 60000,
                                  "min_screen_size": 5.5, "max_screen_size": 6.7})

    def test_attribute_extraction(self):
        for text in [
            '16GB RAM 512GB SSD 15.6-inch',
            'RAM: 16 GB Storage: 512 GB 15.6-inch',
            'RAM 16GB storage 512GB 15.6-inch',
            '16GB DDR4 RAM 512GB NVMe SSD 15.6-inch',
        ]:
            with self.subTest(text=text):
                self.assertEqual(self.engine._extract_measurements(text.lower()), {"ram_gb": 16, "storage_gb": 512, "screen_inches": 15.6})
        self.assertEqual(self.engine._extract_measurements("8gb ram 128gb phone", phone=True)["storage_gb"], 128)
        self.assertEqual(self.engine._extract_measurements("4GB RAM 32GB eMMC Storage".lower())["storage_gb"], 32)

    def test_constraints_use_catalog_attributes_and_actual_bounds(self):
        e = self.engine
        watch = {"product_title": "Basic watch compatible with Apple phones", "product_brand": "Other", "product_color": "Black", "category": "watch", "price": 5000}
        self.assertEqual(e._constraint_score(watch, {"category": "watch", "max_price": 6000, "feature": "gps"}), 0.5)
        self.assertEqual(e._constraint_score(watch, {"brand": "apple"}), 0)
        self.assertEqual(e._constraint_score({**watch, "product_bullet_point": "Built-in GPS"}, {"feature": "gps"}), 1)
        laptop = {"product_title": "14.8-inch laptop", "category": "laptop", "price": 50000}
        self.assertLess(e._constraint_score(laptop, {"min_screen_size": 15, "max_screen_size": 17.5}), 1)
        fridge = {"product_title": "3.2 cubic feet refrigerator", "category": "refrigerator", "price": 50000}
        self.assertLess(e._constraint_score(fridge, {"max_capacity_cu_ft": 2.5}), 1)
        self.assertEqual(e._constraint_score(fridge, {"min_capacity_cu_ft": 3, "max_capacity_cu_ft": 4.5}), 1)
        self.assertEqual(e._constraint_score(fridge, {"category": "refrigerator"}), 1)

    def test_partner_price_and_empty_queries(self):
        e = self.engine
        query = "NUU Mobile G3 Plus Unlocked Cell Phone 64GB 4GB RAM Onyx Black under Rs. 46530"
        response = e.search(query, "orchestrated", "phone", "general", 5)
        self.assertEqual(response["results"][0]["product_id"], "B07KCHYJ8H")
        self.assertEqual(response["results"][0]["final_price"], 46530)
        self.assertEqual(response["results"][0]["source"], "partner")
        self.assertTrue(response["orchestration_triggered"])
        for mode in ("baseline", "optimized", "orchestrated"):
            self.assertEqual(e.search("blargzzzzzzzz", mode, "laptop", "specific", 5)["results"], [])

    def test_restored_scenarios(self):
        data = json.loads((Path(__file__).resolve().parents[1] / "data" / "scenarios.json").read_text())
        self.assertEqual(len(data["specific"]), 24)
        self.assertEqual(len(data["general"]), 8)
        e = self.engine
        for scenario in data["specific"]:
            with self.subTest(scenario=scenario["id"]):
                r = e.search(scenario["reference_query"], "orchestrated", scenario["category"], "specific", 5)
                outcome = Evaluator(e).evaluate_specific(scenario["target_product_id"], r["results"])
                kind = scenario["scenario_type"]
                self.assertEqual(r["orchestration_triggered"], kind != "normal")
                self.assertEqual(outcome["target_success"], kind != "substitute_only")
                if kind == "partner_recovery":
                    self.assertEqual(outcome["target_rank"], 1)
                if kind == "normal":
                    optimized = e.search(scenario["reference_query"], "optimized", scenario["category"], "specific", 5)
                    self.assertEqual([r["product_id"] for r in optimized["results"]], [r["product_id"] for r in r["results"]])
        for scenario in data["general"]:
            with self.subTest(scenario=scenario["id"]):
                r = e.search(scenario["reference_query"], "optimized", scenario["category"], "general", 5)
                self.assertTrue(Evaluator(e).evaluate_general(scenario["target_constraints"], r["results"])["target_success"])


class StoreRegressions(unittest.TestCase):
    def test_consent_and_task_deduplication(self):
        with tempfile.TemporaryDirectory() as temp:
            store = ExperimentStore(os.path.join(temp, "test.db"))
            task = {"session_id": "test-session", "task_number": 1, "scenario_id": "test", "search_type": "specific", "category": "phone", "query": "phone"}
            with self.assertRaises(ValueError):
                store.record_task(task)
            with self.assertRaises(ValueError):
                store.record_submission({"session_id": "test-session"})
            store.upsert_session("test-session", True)
            self.assertEqual(store.record_task(task)["task_id"], store.record_task(task)["task_id"])
            self.assertEqual(store.get_summary()["total_tasks_logged"], 1)
            self.assertEqual(store.get_summary()["condition_evaluation_summary"]["baseline"]["evaluated_tasks"], 0)
            with self.assertRaises(ValueError):
                store.record_task({**task, "query": "other"})
            ratings = {key: 4 for key in ("overall_satisfaction", "perceived_relevance", "ease_of_finding", "perceived_usefulness", "perceived_diversity", "product_confidence", "purchase_intention", "return_intention", "repeat_purchase_intention")}
            ratings.update(target_retrieval_outcome="exact", preferred_condition="baseline")
            ratings["condition_ratings"] = {m: {"overallSatisfaction": 4, "repeatPurchaseIntention": 5, "targetRetrievalOutcome": "exact"} for m in ("baseline", "optimized", "orchestrated")}
            payload = {**task, "questionnaire": ratings,
                       "assignment": {"columns": [{"conditionId": m} for m in ("orchestrated", "baseline", "optimized")]},
                       "evaluations": {m: {"target_success": True, "target_rank": 1, "reciprocal_rank": 1} for m in ("baseline", "optimized", "orchestrated")}}
            store.record_submission(payload)
            self.assertEqual(store.get_summary()["condition_evaluation_summary"]["baseline"]["evaluated_tasks"], 1)
            exported = next(csv.DictReader(io.StringIO(store.export_csv())))
            self.assertEqual(exported["system_a_mode"], "orchestrated")
            self.assertEqual(exported["baseline_repeatPurchaseIntention"], "5")
            self.assertEqual(exported["baseline_targetRetrievalOutcome"], "exact")
            self.assertEqual(exported["study_version"], "2")
            with self.assertRaises(ValueError):
                store.record_submission(payload)


if __name__ == "__main__":
    unittest.main()
