"""Recreate Phase 2's frozen candidate export from the original ESCI parquet files."""
import argparse
from pathlib import Path

import pandas as pd


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--esci-dir", type=Path, required=True)
    parser.add_argument("--candidate-ids", type=Path,
                        default=Path(__file__).resolve().with_name("expanded_candidate_ids.csv"))
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()

    ids = pd.read_csv(args.candidate_ids, dtype={"product_id": str}).product_id
    if ids.isna().any() or not ids.is_unique:
        raise ValueError("Candidate IDs must be nonempty and unique.")
    products = pd.read_parquet(
        args.esci_dir / "shopping_queries_dataset_products.parquet",
        filters=[("product_locale", "==", "us")],
    )
    products = products[products.product_id.isin(ids)].copy()
    if len(products) != len(ids) or not products.product_id.is_unique:
        raise ValueError("The ESCI source does not match the frozen candidate IDs.")
    examples = pd.read_parquet(
        args.esci_dir / "shopping_queries_dataset_examples.parquet",
        filters=[("product_locale", "==", "us"), ("large_version", "==", 1)],
    )
    examples = examples[examples.product_id.isin(ids)].copy()
    args.output_dir.mkdir(parents=True, exist_ok=True)
    products.to_parquet(args.output_dir / "products.parquet", index=False)
    examples.to_parquet(args.output_dir / "examples.parquet", index=False)
    print(f"Exported {len(products)} products and {len(examples)} labelled pairs.")


if __name__ == "__main__":
    main()
