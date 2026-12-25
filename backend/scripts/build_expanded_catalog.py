"""Build a separate research catalog from an ESCI candidate export.

Input: products.parquet and examples.parquet, as exported from US large ESCI
using the title-screened catalog candidate IDs (no relevance labels used).
"""
import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd

from catalog_classifier import classify_product, COMMON_ACCESSORY, RULES, rx

CATEGORIES = ("phone", "laptop", "watch", "refrigerator")
PRICE_RANGES = {"phone": (8000, 100000), "laptop": (25000, 150000),
                "watch": (2000, 60000), "refrigerator": (10000, 120000)}
QUERY_PATTERNS = {
    "phone": rx(r"\b(?:phones?|smart\s?phones?|cell\s?phones?|iphone|google pixel|oneplus|"
                r"samsung galaxy [asz]\d+|galaxy note|motorola moto|redmi|blackberry)\b"),
    "laptop": rx(r"\b(?:laptops?|notebook|macbook|chromebook|thinkpad|ideapad|"
                 r"dell latitude|dell xps|hp probook|hp elitebook|asus zenbook|razer blade)\b"),
    "watch": rx(r"\b(?:watch(?:es)?|smart\s?watch(?:es)?|wristwatch(?:es)?|fitbit|amazfit)\b"),
    "refrigerator": rx(r"\b(?:refrigerators?|fridges?|wine cooler|beverage cooler)\b"),
}
QUERY_ACCESSORIES = rx(r"\b(?:case(?:s)?|covers?|charger(?:s)?|cables?|adapters?|"
                       r"holders?|mounts?|straps?|bands?|filters?|replacement|"
                       r"organizers?|thermometers?|batteries|battery replacement|"
                       r"laptop battery|phone battery|watch battery|screen protectors?|"
                       r"memory cards?|earbuds?|headphones?|screen repair|"
                       r"stand(?:s)?|sleeves?|laptop bag|watch winder|door shelf|"
                       r"spare parts?|fridge magnets?|fridge fan)\b")


def category_of_query(query):
    if not isinstance(query, str) or not query.strip() or COMMON_ACCESSORY.search(query):
        return None
    if QUERY_ACCESSORIES.search(query):
        return None
    # A category is inferred from the query only; judged products never decide it.
    matches = [cat for cat, pattern in QUERY_PATTERNS.items() if pattern.search(query)]
    if len(matches) != 1 or RULES[matches[0]][2].search(query):
        return None
    return matches[0]


def operations(row):
    # Preserve the original project's deterministic simulation, not real prices.
    seed = int(hashlib.md5(str(row["product_id"]).encode()).hexdigest()[:8], 16)
    rng = np.random.default_rng(seed)
    low, high = PRICE_RANGES[row["category"]]
    price = int(rng.integers(low, high + 1))
    internal = int(rng.random() > 0.25)
    partner = int(rng.random() < (0.25 if internal else 0.70))
    return pd.Series({
        "price": price, "internal_stock": internal, "partner_available": partner,
        "partner_price": int(price * rng.uniform(0.95, 1.12)),
        "partner_delivery_days": int(rng.integers(1, 8)),
        "partner_rating": round(float(rng.uniform(3.8, 5.0)), 1),
    })


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build(source, output):
    products = pd.read_parquet(source / "products.parquet")
    examples = pd.read_parquet(source / "examples.parquet")
    assert products.product_locale.eq("us").all()
    assert examples.product_locale.eq("us").all() and examples.large_version.eq(1).all()
    assert products.product_id.notna().all() and products.product_id.is_unique
    assert examples.product_id.isin(products.product_id).all()
    assert set(examples.split) <= {"train", "test"}
    assert set(examples.esci_label) <= {"E", "S", "C", "I"}
    assert examples.groupby("query_id").split.nunique().max() == 1
    cols = ["product_title", "product_brand", "product_color", "product_bullet_point", "product_description"]
    products[cols] = products[cols].fillna("").astype(str)
    products["category"] = products.product_title.apply(classify_product)
    catalog = products[products.category.notna()].sort_values("product_id").copy()
    catalog["product_text"] = catalog[cols].agg(" ".join, axis=1)
    catalog = pd.concat([catalog, catalog.apply(operations, axis=1)], axis=1)

    queries = examples[["query_id", "query", "split"]].drop_duplicates()
    assert queries.query_id.is_unique
    queries["query_key"] = queries["query"].astype(str).str.strip().str.lower()
    overlap = set(queries.groupby("query_key").split.nunique().loc[lambda x: x > 1].index)
    queries = queries[~queries.query_key.isin(overlap)].copy()
    queries["category"] = queries["query"].apply(category_of_query)
    known_queries = queries[queries.category.notna()]
    labels = examples.merge(known_queries[["query_id","category"]], on="query_id", how="inner", validate="many_to_one")
    labels = labels.merge(catalog[["product_id","category"]], on=["product_id","category"], how="inner", validate="many_to_one")
    # Exact, Substitute, Complement, Irrelevant retained; no label-based filtering of catalog.
    # Minimal label table; product metadata lives in products.csv.
    labels = labels.sort_values(["query_id","product_id","example_id"])
    assert not labels.duplicated(["query_id","product_id"]).any()
    assert labels.groupby("query_id").split.nunique().max() == 1
    output.mkdir(parents=True, exist_ok=True)
    catalog.to_csv(output / "products.csv", index=False)
    labels.to_csv(output / "query_products.csv", index=False)
    audit = catalog.groupby("category",group_keys=False).sample(n=min(20, int(catalog.category.value_counts().min())),random_state=20261227)
    audit[["product_id","category","product_title"]].to_csv(output / "classification_audit.csv",index=False)
    counts = {"candidate_products":len(products),"accepted_products":len(catalog),
              "categories":catalog.category.value_counts().to_dict(),
              "input_label_pairs":len(examples),"label_pairs_after_filtering":len(labels),
              "queries_by_split":labels.groupby("split").query_id.nunique().to_dict(),
              "queries_with_exact":labels[labels.esci_label.eq("E")].groupby("split").query_id.nunique().to_dict(),
              "removed_cross_split_strings":len(overlap),
              "source_products_sha256":sha(source / "products.parquet"),
              "source_examples_sha256":sha(source / "examples.parquet"),
              "products_sha256":sha(output / "products.csv"),
              "labels_sha256":sha(output / "query_products.csv"),
              "scope":"US ESCI large version, pre-screened titles; inventory and prices simulated; category selection independent of labels"}
    (output / "manifest.json").write_text(json.dumps(counts,indent=2)+"\n")
    print(json.dumps(counts,indent=2))


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--input-dir",type=Path,required=True)
    p.add_argument("--output-dir",type=Path,default=Path(__file__).resolve().parents[1]/"data"/"expanded")
    a=p.parse_args()
    if a.output_dir.resolve() == Path(__file__).resolve().parents[1]/"data":
        p.error("Do not overwrite the live catalog; use a separate output directory.")
    build(a.input_dir,a.output_dir)


if __name__ == "__main__":
    main()
