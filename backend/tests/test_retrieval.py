import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from retrieval import BM25Index, RETRIEVAL_MODELS
from search_engine import SearchEngine


class RetrievalTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.engines = {method: SearchEngine(retrieval_model=method)
                       for method in ("tfidf", "bm25", "lsa", "hybrid")}

    def test_bm25_relevance_and_unseen_terms(self):
        index = BM25Index(["phone phone camera", "phone", "laptop keyboard"])
        scores = index.score("camera")
        self.assertGreater(scores[0], 0)
        self.assertEqual(scores[1], 0)
        self.assertEqual(scores[2], 0)
        np.testing.assert_array_equal(index.score("zzzzunknown"), np.zeros(3))

    def test_default_tfidf_unchanged(self):
        default = SearchEngine()
        query = "17 gaming laptop"
        np.testing.assert_array_equal(default._semantic_relevance(query),
                                      self.engines["tfidf"]._semantic_relevance(query))
        self.assertEqual(default.retrieval_model, "tfidf")

    def test_scores_finite_and_aligned(self):
        for name, engine in self.engines.items():
            with self.subTest(name=name):
                scores = engine._semantic_relevance("black phone with camera")
                self.assertEqual(len(scores), len(engine.products))
                self.assertTrue(np.isfinite(scores).all())
                self.assertTrue(((scores >= 0) & (scores <= 1 + 1e-12)).all())
                self.assertGreater(scores.max(), 0)
                np.testing.assert_allclose(engine._semantic_relevance(""), 0)

    def test_hybrid_is_fixed_equal_weight(self):
        query = "phone with camera"
        bm25 = self.engines["bm25"]._semantic_relevance(query)
        lsa = self.engines["lsa"]._semantic_relevance(query)
        np.testing.assert_allclose(self.engines["hybrid"]._semantic_relevance(query),
                                   (bm25 + lsa) / 2, atol=1e-8)

    def test_modes_preserve_category_inventory_and_price_constraints(self):
        for name, engine in self.engines.items():
            for mode in ("baseline", "optimized", "orchestrated"):
                with self.subTest(name=name, mode=mode):
                    result = engine.search("black phone under Rs 60000", mode,
                                           "phone", "general", 5)
                    products = result["results"]
                    self.assertTrue(products)
                    self.assertLessEqual(len(products), 5)
                    self.assertTrue(all(p["category"] == "phone" for p in products))
                    self.assertEqual(len({p["product_id"] for p in products}), len(products))
                    if mode != "orchestrated":
                        self.assertTrue(all(p["source"] == "internal" for p in products))
                    if mode != "baseline":
                        self.assertTrue(all(p["final_price"] <= 60000 for p in products))

    def test_unknown_model_rejected(self):
        with self.assertRaises(ValueError):
            SearchEngine(retrieval_model="unknown")

    def test_minilm_dependency_error_not_silently_fallback(self):
        with patch.dict(sys.modules, {"sentence_transformers": None}):
            with self.assertRaisesRegex(RuntimeError, "optional"):
                SearchEngine(retrieval_model="minilm")

    def test_minilm_wiring_with_mock_encoder(self):
        # No claim of actual neural model performance: this tests adapter wiring only.
        fake = unittest.mock.Mock()
        fake.encode.side_effect = lambda documents, **kwargs: np.tile(
            np.array([0.6, 0.8]), (len(documents), 1))
        with patch.dict(sys.modules, {"sentence_transformers": unittest.mock.Mock(
            SentenceTransformer=unittest.mock.Mock(return_value=fake))}):
            engine = SearchEngine(retrieval_model="minilm")
            np.testing.assert_allclose(engine._semantic_relevance("phone"), 1.0)
            self.assertEqual(engine.retrieval_model, "minilm")


if __name__ == "__main__":
    unittest.main()
