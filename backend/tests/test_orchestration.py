import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from orchestration import POLICIES, prepare_routes, select_routes
from search_engine import SearchEngine


class OrchestrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        rows = []
        for pid, title, brand, stock, partner, price, quote, days, category in [
            ("A", "Alpha unlocked phone 8GB RAM", "Alpha", 0, 1, 10000, 10200, 2, "phone"),
            ("B", "Beta unlocked phone 8GB RAM", "Beta", 1, 0, 10000, 10000, 3, "phone"),
            ("C", "Gamma unlocked phone 4GB RAM", "Gamma", 0, 1, 9000, 9000, 2, "phone"),
            ("D", "Delta laptop Intel 16GB RAM", "Delta", 1, 1, 55000, 55000, 1, "laptop"),
            ("E", "Echo unlocked phone 8GB RAM", "Echo", 0, 0, 9500, 9500, 1, "phone"),
        ]:
            rows.append(dict(product_id=pid, product_title=title, product_text=title,
                             product_brand=brand, product_color="Black", category=category,
                             price=price, internal_stock=stock, partner_available=partner,
                             partner_price=quote, partner_delivery_days=days))
        path = Path(cls.temp.name) / "catalog.csv"
        pd.DataFrame(rows).to_csv(path, index=False)
        cls.engine = SearchEngine(str(path), orchestration_policy="adaptive")
        cls.scores = np.array([1., 0.93, 0.75, 0.99, 0.85])

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def routes(self, constraints=None, modifications=None, scores=None):
        inv = self.engine.products.copy()
        for idx, col, value in modifications or []:
            inv.at[idx, col] = value
        return prepare_routes(self.engine, self.scores if scores is None else scores,
                              "phone", constraints, inventory=inv)

    def select(self, routes, policy="adaptive", k=5):
        return select_routes(self.engine, routes, policy, k)

    def test_low_cost_top_product_recovered(self):
        r, triggered, trace = self.select(self.routes())
        self.assertTrue(triggered)
        self.assertEqual(r.iloc[0].product_id, "A")
        self.assertEqual(r.iloc[0].source, "partner")
        self.assertEqual(r.iloc[0].final_price, 10200)
        self.assertEqual(trace["selected_action"], "partner_top_ranked_recovery")

    def test_high_cost_and_delay_promote_internal(self):
        prepared = self.routes(modifications=[(0, "partner_price", 13500), (0, "partner_delivery_days", 7)])
        adaptive, _, _ = self.select(prepared)
        exact_first, _, _ = self.select(prepared, "exact_first")
        no_penalty, _, _ = self.select(prepared, "adaptive_no_penalties")
        self.assertEqual(adaptive.iloc[0].product_id, "B")
        self.assertEqual(exact_first.iloc[0].product_id, "A")
        self.assertEqual(no_penalty.iloc[0].product_id, "A")

    def test_preferred_partner_stays_visible_at_k2(self):
        # Two alternatives beat a very expensive/slow partner on utility.
        prepared = self.routes(modifications=[(0, "partner_price", 20000),
                                              (0, "partner_delivery_days", 7)],
                               scores=np.array([1., 0.98, 0.98, 0.99, 0.85]))
        guarded, _, _ = self.select(prepared, k=2)
        unguarded, _, _ = self.select(prepared, "adaptive_no_preserve", k=2)
        self.assertEqual(guarded.product_id.tolist(), ["B", "A"])
        self.assertNotIn("A", unguarded.product_id.tolist())

    def test_hard_constraints_hold_for_every_policy(self):
        prepared = self.routes({"max_price": 10000, "max_delivery_days": 2},
                               [(0, "partner_price", 11000), (2, "partner_delivery_days", 4)])
        for p in POLICIES:
            with self.subTest(policy=p):
                r, _, _ = self.select(prepared, p)
                self.assertEqual(r.product_id.tolist(), ["B"])

    def test_partner_quote_not_internal_list_used_for_budget(self):
        prepared = self.routes({"max_price": 9500}, [(0, "partner_price", 9300)])
        r, _, trace = self.select(prepared)
        self.assertEqual(r.iloc[0].product_id, "A")
        self.assertEqual(r.iloc[0].final_price, 9300)
        self.assertTrue(trace["partner_route_feasible"])

    def test_stocked_target_gates_partner_search(self):
        prepared = self.routes(modifications=[(0, "internal_stock", 1)])
        adaptive, trigger, _ = self.select(prepared)
        federation, _, _ = self.select(prepared, "adaptive_no_gate")
        self.assertFalse(trigger)
        self.assertTrue(adaptive.source.eq("internal").all())
        self.assertIn("C", federation.product_id.tolist())

    def test_alternative_when_target_not_fulfillable(self):
        prepared = self.routes(modifications=[(0, "partner_available", 0)])
        r, triggered, trace = self.select(prepared)
        self.assertTrue(triggered)
        self.assertNotIn("A", r.product_id.tolist())
        self.assertIn("C", r.product_id.tolist())
        self.assertEqual(trace["selected_action"], "internal_alternative")

    def test_zero_relevance_and_no_feasible_inventory(self):
        for prepared in (self.routes(scores=np.zeros(5)), self.routes({"max_price": 1})):
            for p in POLICIES:
                r, _, trace = self.select(prepared, p)
                self.assertTrue(r.empty)
                self.assertEqual(trace["selected_action"], "no_result")

    def test_deterministic_no_duplicate_no_mutation(self):
        before = self.engine.products.copy(deep=True)
        for p in POLICIES:
            first, _, _ = self.select(self.routes(), p, 2)
            second, _, _ = self.select(self.routes(), p, 2)
            self.assertEqual(first.product_id.tolist(), second.product_id.tolist())
            self.assertEqual(len(first), len(set(first.product_id)))
            self.assertLessEqual(len(first), 2)
            self.assertTrue(first.category.eq("phone").all())
            self.assertNotIn("E", first.product_id.tolist())
        pd.testing.assert_frame_equal(before, self.engine.products)

    def test_invalid_partner_quote_excluded(self):
        prepared = self.routes(modifications=[(0, "partner_price", np.nan), (2, "partner_delivery_days", np.nan)])
        r, _, _ = self.select(prepared)
        self.assertEqual(r.product_id.tolist(), ["B"])

    def test_general_soft_preferences_and_k1(self):
        prepared = prepare_routes(self.engine, self.scores, "phone", {"min_ram_gb": 8},
                                  "general")
        result, _, _ = self.select(prepared, k=1)
        self.assertEqual(len(result), 1)
        self.assertEqual(result.iloc[0].product_id, "A")
        self.assertGreater(prepared.candidates.loc[0, "relevance"],
                           prepared.candidates.loc[2, "relevance"])

    def test_search_interface_opt_in(self):
        with patch.object(self.engine, "_semantic_relevance", return_value=self.scores):
            result = self.engine.search("unlocked phone", "orchestrated", "phone", "specific", 5)
        self.assertEqual(result["results"][0]["product_id"], "A")
        self.assertEqual(result["decision_trace"]["policy"], "adaptive")
        self.assertIsNone(next(p for p in result["results"] if p["source"] == "internal")["partner_delivery_days"])


if __name__ == "__main__":
    unittest.main()
