import sys
import tempfile
import unittest
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from build_expanded_catalog import build, category_of_query, operations


class ExpandedCatalogTests(unittest.TestCase):
    def test_query_category_is_text_only(self):
        self.assertEqual(category_of_query("black unlocked smartphone"), "phone")
        self.assertEqual(category_of_query("17 gaming laptop"), "laptop")
        self.assertIsNone(category_of_query("laptop charging cable"))
        self.assertIsNone(category_of_query("phone and laptop"))

    def test_operations_reproducible(self):
        row = {"product_id": "B000000001", "category": "phone"}
        pd.testing.assert_series_equal(operations(row), operations(row))

    def test_catalog_membership_independent_of_labels(self):
        with tempfile.TemporaryDirectory() as root:
            source = Path(root) / "source"
            source.mkdir()
            products = pd.DataFrame([
                {"product_id": "a", "product_title": "Unlocked Smartphone 8GB RAM",
                 "product_locale": "us"},
                {"product_id": "b", "product_title": "Unlocked Smartphone 4GB RAM",
                 "product_locale": "us"},
                {"product_id": "c", "product_title": "Phone case for iPhone",
                 "product_locale": "us"},
            ])
            for col in ["product_brand", "product_color", "product_description", "product_bullet_point"]:
                products[col] = ""
            products.to_parquet(source / "products.parquet", index=False)
            examples = pd.DataFrame([
                {"example_id": i, "query_id": i, "query": query, "split": split,
                 "product_id": product, "esci_label": label, "product_locale": "us",
                 "large_version": 1, "small_version": 0}
                for i, (query, split, product, label) in enumerate([
                    ("unlocked smartphone", "train", "a", "E"),
                    ("black smartphone", "test", "b", "I"),
                    ("phone case", "test", "c", "E"),
                    ("overlap phone", "train", "a", "E"),
                    ("OVERLAP PHONE", "test", "b", "E"),
                ])
            ])
            examples.to_parquet(source / "examples.parquet", index=False)
            output = Path(root) / "output"
            build(source, output)
            catalog = pd.read_csv(output / "products.csv")
            labels = pd.read_csv(output / "query_products.csv")
            self.assertEqual(set(catalog.product_id), {"a", "b"})
            self.assertEqual(set(labels.esci_label), {"E", "I"})
            self.assertEqual(len(labels), 2)
            # Changing judgements cannot change the catalog or its synthetic stock.
            examples["esci_label"] = "S"
            examples.to_parquet(source / "examples.parquet", index=False)
            second = Path(root) / "second"
            build(source, second)
            self.assertEqual((output / "products.csv").read_bytes(),
                             (second / "products.csv").read_bytes())


if __name__ == "__main__":
    unittest.main()
