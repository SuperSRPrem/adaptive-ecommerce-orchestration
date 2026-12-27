import json
import sys
import unittest
from collections import Counter
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
from search_engine import SearchEngine


class TaskSetupTests(unittest.TestCase):
    def test_assigned_tasks_match_catalog(self):
        tasks = json.loads((BACKEND / "data/study_tasks.json").read_text())
        self.assertEqual(len(tasks["specific"]), 24)
        self.assertEqual(len(tasks["general"]), 8)
        all_tasks = tasks["specific"] + tasks["general"]
        self.assertEqual(len({s["id"] for s in all_tasks}), 32)
        self.assertEqual(set(Counter((s["category"], s["scenario_type"]) for s in all_tasks).values()), {2})
        paths = [BACKEND / "data/products.csv"]
        expanded = BACKEND / "data/expanded/products.csv"
        if expanded.exists():
            paths.append(expanded)
        for path in paths:
            engine = SearchEngine(str(path))
            catalog = engine.products.set_index("product_id")
            for s in tasks["specific"]:
                row = catalog.loc[s["target_product_id"]]
                self.assertEqual(row["category"], s["category"])
                group = "normal" if row["internal_stock"] else "partner_recovery" if row["partner_available"] else "substitute_only"
                self.assertEqual(group, s["scenario_type"])
                self.assertEqual(row["product_title"], s["target_product_title"])
                for price in (row["price"], row["partner_price"]):
                    self.assertLessEqual(s["task_budget"]["min_price"], price)
                    self.assertGreaterEqual(s["task_budget"]["max_price"], price)
                self.assertNotIn("renewed", s["task_title"].lower())
                self.assertNotEqual(s["reference_query"], row["product_title"])
                self.assertLess(len(s["task_title"]), 70)
            for s in tasks["general"]:
                self.assertNotIn("target_product_id", s)
                self.assertEqual(s["category"], s["target_constraints"]["category"])
                candidates = engine.products[(engine.products.category == s["category"]) & (engine.products.internal_stock == 1)]
                self.assertTrue(any(engine._constraint_score(row, s["target_constraints"]) == 1 for _, row in candidates.iterrows()), s["id"])


if __name__ == "__main__":
    unittest.main()
