import os
import re
import pandas as pd
import numpy as np

from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

if __package__:
    from .retrieval import MINILM_MODEL, RETRIEVAL_MODELS, RetrievalIndex
    from .orchestration import POLICIES, RoutingWeights, prepare_routes, select_routes
else:
    from retrieval import MINILM_MODEL, RETRIEVAL_MODELS, RetrievalIndex
    from orchestration import POLICIES, RoutingWeights, prepare_routes, select_routes

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_DATA_PATH = os.path.join(BASE_DIR, "data", "products.csv")


class SearchEngine:

    def __init__(self, path=None, retrieval_model="tfidf", *,
                 embedding_model=MINILM_MODEL, local_files_only=True, orchestration_policy="legacy", routing_weights=None):
        if orchestration_policy not in ("legacy", *POLICIES, "calibrated"):
            raise ValueError("Unknown orchestration policy.")
        if orchestration_policy == "calibrated" and not isinstance(routing_weights, RoutingWeights):
            raise ValueError("Calibrated routing requires explicit RoutingWeights.")
        self.routing_weights = routing_weights
        self.orchestration_policy = orchestration_policy
        if path is None:
            path = DEFAULT_DATA_PATH
        elif not os.path.isabs(path):
            if not os.path.exists(path):
                alt = os.path.join(BASE_DIR, path)
                if os.path.exists(alt):
                    path = alt

        self.products = pd.read_csv(path)

        self.products["product_text"] = (
            self.products["product_text"]
            .fillna("")
            .astype(str)
        )

        self.products["product_brand"] = (
            self.products["product_brand"]
            .fillna("")
            .astype(str)
        )

        self.products["product_color"] = (
            self.products["product_color"]
            .fillna("")
            .astype(str)
        )

        self.vectorizer = TfidfVectorizer(
            stop_words="english",
            max_features=30000,
            ngram_range=(1, 2)
        )

        self.matrix = self.vectorizer.fit_transform(
            self.products["product_text"]
        )

        if retrieval_model not in RETRIEVAL_MODELS:
            raise ValueError(f"Unknown retrieval model: {retrieval_model}")
        self.retrieval_model = retrieval_model
        self.retrieval_index = None
        if retrieval_model != "tfidf":
            self.retrieval_index = RetrievalIndex(
                self.products["product_text"], self.matrix, self.vectorizer,
                retrieval_model, model_name=embedding_model,
                local_files_only=local_files_only,
            )

        # Known brands from our actual catalog
        brands = (
            self.products["product_brand"]
            .dropna()
            .astype(str)
            .unique()
        )

        self.brands = sorted(
            [
                x.lower().strip()
                for x in brands
                if len(x.strip()) >= 2
            ],
            key=len,
            reverse=True
        )


    # ==================================================
    # QUERY PARSING
    # ==================================================

    def _money(self, value):

        value = (
            str(value)
            .lower()
            .replace(",", "")
            .replace("₹", "")
            .strip()
        )

        if value.endswith("k"):
            return int(
                float(value[:-1]) * 1000
            )

        if value.endswith(("lakh", "lakhs")):
            return int(
                float(value.rstrip("s")[:-4]) * 100000
            )

        if value.endswith(("lac", "lacs")):
            return int(
                float(value.rstrip("s")[:-3]) * 100000
            )

        try:
            return int(float(value))

        except:
            return None


    def parse_query(self, query, category=None):

        q = query.lower()

        constraints = {}

        number = r"\d+(?:,\d+)*(?:\.\d+)?(?:\s*(?:lakhs?|lacs?|k)\b)?"
        currency = r"(?:₹|rs\.?|inr)"
        amount = rf"(?P<currency>{currency})?\s*(?P<number>{number})(?![\d]|[,.]\d)"
        unit_suffix = r"^\s*[-–]?\s*(?:gb|tb|mb|ram|inch(?:es)?|mm|cm|hz|ghz|mah|mp|days?|people|members|litres?|liters?|cu)\b"

        def price_value(match, suffix, explicit=False):
            number_text = match.group("number")
            value = self._money(number_text)
            if value is None or re.search(unit_suffix, suffix) or suffix.lstrip().startswith('"'):
                return None
            # Without a currency or explicit budget context, small numbers are
            # likely to be model numbers, measurements, or other specifications.
            if match.group("currency") or explicit or value >= 1000:
                return value
            return None

        # Price ranges: only accept currency-marked or plausible monetary amounts.
        range_pattern = re.compile(
            rf"(?<![\w.,])(?P<first>(?:{currency}\s*)?{number})"
            rf"\s*(?:[-–—]|\bto\b|\band\b)\s*(?P<second>(?:{currency}\s*)?{number})(?![\d]|[,.]\d)"
        )
        for match in range_pattern.finditer(q):
            first = re.fullmatch(amount, match.group("first"))
            second = re.fullmatch(amount, match.group("second"))
            explicit = bool(re.search(r"(?:budget|price)\s*(?:of|from|between|:)?\s*$", q[:match.start()]))
            if first and second:
                explicit = explicit or bool(first.group("currency") or second.group("currency"))
                low = price_value(first, "", explicit)
                high = price_value(second, q[match.end():], explicit)
                if low is not None and high is not None:
                    constraints.update(min_price=low, max_price=high)
                    break

        if "max_price" not in constraints:
            for key, prefix in (
                ("max_price", r"under|below|less than|at most|max(?:imum)?|upto|up to|within|budget(?: of|:)?"),
                ("min_price", r"above|over|more than|at least|min(?:imum)?|from"),
            ):
                pattern = rf"\b(?:{prefix})\s*(?:a\s+)?(?:budget\s+(?:of\s+)?)?{amount}"
                for match in re.finditer(pattern, q):
                    value = price_value(match, q[match.end():])
                    if value is not None:
                        constraints[key] = value
                        break

        attrs = self._extract_measurements(q, phone=category == "phone" or bool(re.search(r"\b(?:phone|smartphone|iphone)\b", q)))
        for key in ("ram_gb", "storage_gb", "screen_inches"):
            if key in attrs:
                constraints[key] = attrs[key]

        # Preserve exact legacy values unless the query explicitly asks for a minimum.
        for key, label in (("ram_gb", r"ram|memory"), ("storage_gb", r"ssd|storage|rom|hdd")):
            if key in constraints and re.search(
                rf"(?:at least|min(?:imum)?|more than|over)\s*\d+(?:\.\d+)?\s*(?:gb|tb)\s*(?:{label})|\d+(?:\.\d+)?\s*(?:gb|tb)\s*\+\s*(?:{label})",
                q,
            ):
                constraints["min_" + key] = constraints.pop(key)

        # A range belongs to its explicit measurement unit, not to the budget.
        # Support both a single trailing unit and a unit on each endpoint.
        measurement = r"(?<![\w.,])(?P<low>\d+(?:\.\d+)?)"
        upper = r"(?P<high>\d+(?:\.\d+)?)"
        screen_unit = r'(?:inches\b|inch\b|")'
        capacity_unit = r"(?:cu\.?\s*ft\b\.?|cubic\s*(?:foot|feet)\b)"

        def measurement_range(unit):
            endpoints = rf"{measurement}\s*(?:-?\s*{unit}\s*)?"
            tail = rf"{upper}\s*-?\s*{unit}"
            return re.search(rf"{endpoints}(?:[-–—]|\bto\b)\s*{tail}", q) or re.search(
                rf"\bbetween\s+{endpoints}\band\b\s*{tail}", q
            )

        screen_range = measurement_range(screen_unit)
        if screen_range:
            constraints.pop("screen_inches", None)
            constraints["min_screen_size"] = float(screen_range.group("low"))
            constraints["max_screen_size"] = float(screen_range.group("high"))

        capacity_range = measurement_range(capacity_unit)
        if capacity_range:
            constraints["min_capacity_cu_ft"] = float(capacity_range.group("low"))
            constraints["max_capacity_cu_ft"] = float(capacity_range.group("high"))
        else:
            capacity_max = re.search(
                rf"\b(?:up\s+to|at\s+most|under|below|max(?:imum)?)\s+"
                rf"(\d+(?:\.\d+)?)\s*{capacity_unit}", q
            )
            if capacity_max:
                constraints["max_capacity_cu_ft"] = float(capacity_max.group(1))
            elif "capacity_cu_ft" in attrs:
                constraints["min_capacity_cu_ft"] = attrs["capacity_cu_ft"]

        if category == "watch" or (category is None and re.search(r"\b(?:watch|smartwatch)\b", q)):
            for feature in ("heart rate", "gps", "waterproof", "touchscreen"):
                if self._feature_matches(q, feature):
                    constraints["feature"] = feature
                    break

        # ------------------------------------------
        # COLOR
        # ------------------------------------------

        colors = [
            "rose gold",
            "stainless steel",
            "black",
            "white",
            "silver",
            "gray",
            "grey",
            "blue",
            "red",
            "green",
            "gold",
            "pink",
            "purple",
            "brown"
        ]

        for color in colors:

            if re.search(
                rf"\b{color}\b",
                q
            ):
                constraints["color"] = color
                break

        # ------------------------------------------
        # BRAND
        # ------------------------------------------
        
        for brand in self.brands:
            if brand == "at" and not re.search(r"\bbrand\s*:?\s*at\b", q):
                continue
            if re.search(
                rf"(?<!\w){re.escape(brand)}(?!\w)",
                q
            ):
                constraints["brand"] = brand
                break

        # ------------------------------------------
        # DELIVERY
        # ------------------------------------------

        match = re.search(
            r"(?:within|in)\s*(\d+)\s*days?",
            q
        )

        if match:
            constraints["max_delivery_days"] = int(
                match.group(1)
            )

        return constraints


    # ==================================================
    # PRODUCT ATTRIBUTE EXTRACTION
    # ==================================================

    @staticmethod
    def _feature_matches(text, feature):
        patterns = {
            "heart rate": r"\bheart[-\s]+rate\b",
            "gps": r"\bgps\b",
            "waterproof": r"\b(?:water[-\s]?proof|swim(?:ming)?)\b",
            "touchscreen": r"\btouch[-\s]?screen\b",
        }
        return bool(re.search(patterns.get(feature, rf"\b{re.escape(feature)}\b"), text))

    @staticmethod
    def _extract_measurements(text, phone=False):
        attributes = {}
        ram_patterns = (
            r"\b(?:ram|memory)\s*[:=]\s*(\d+)\s*gb\b",
            r"\b(\d+)\s*gb\s*\+?\s*(?:ddr[345]\w*|ram|memory)\b",
            r"\b(?:ram|memory)\s+(\d+)\s*gb\b",
        )
        ram_span = None
        for pattern in ram_patterns:
            ram = re.search(pattern, text)
            if ram:
                attributes["ram_gb"] = int(ram.group(1))
                ram_span = ram.span(1)
                break

        storage_patterns = (
            r"\b(?:storage|ssd|hdd|rom|emmc)\s*[:=]\s*(\d+(?:\.\d+)?)\s*(tb|gb)\b",
            r"\b(\d+(?:\.\d+)?)\s*(tb|gb)\s*\+?\s*(?:(?:nvme|pcie|sata|m\.2)\s+)*(?:ssd|storage|hdd|rom|emmc|solid[ -]state)\b",
            r"\b(?:storage|ssd|hdd|rom|emmc)\s+(\d+(?:\.\d+)?)\s*(tb|gb)\b",
        )
        for pattern in storage_patterns:
            match = next((m for m in re.finditer(pattern, text) if m.span(1) != ram_span), None)
            if match:
                attributes["storage_gb"] = int(float(match.group(1)) * (1024 if match.group(2) == "tb" else 1))
                break
        if phone and "storage_gb" not in attributes:
            # Unlabelled phone storage is commonly given as 32GB, 64GB, etc.
            values = [
                int(m.group(1)) for m in re.finditer(r"\b(16|32|64|128|256|512)\s*gb\b", text)
                if int(m.group(1)) != attributes.get("ram_gb")
                and not re.match(r"\s*(?:ram|memory|ddr)", text[m.end():])
            ]
            if values:
                attributes["storage_gb"] = values[0]

        match = re.search(r'(\d+(?:\.\d+)?)\s*-?\s*(?:inches\b|inch\b|")', text)
        if match:
            attributes["screen_inches"] = float(match.group(1))

        cap = re.search(r"(\d+(?:\.\d+)?)\s*(?:cu\.?\s*ft\.?|cubic\s*(?:foot|feet))\b", text)
        if cap:
            attributes["capacity_cu_ft"] = float(cap.group(1))
        return attributes

    def _attributes(self, row):
        return self._extract_measurements(
            str(row["product_title"]).lower(),
            phone=row.get("category") == "phone",
        )

    # ==================================================
    # CONSTRAINT MATCH
    # ==================================================

    def _constraint_score(
        self,
        row,
        constraints
    ):

        if not constraints:
            return 0

        if constraints.get("category") and row.get("category") != constraints["category"]:
            return 0

        product = self._attributes(row)

        scores = []

        # Use final price for partner products
        price = row.get(
            "final_price",
            row.get("price", None)
        )

        if pd.isna(price):
            price = row.get(
                "price",
                None
            )

        # Price maximum
        if "max_price" in constraints and constraints["max_price"] is not None:

            scores.append(
                1 if (
                    price is not None
                    and price <= constraints["max_price"]
                )
                else 0
            )

        # Price minimum
        if "min_price" in constraints and constraints["min_price"] is not None:

            scores.append(
                1 if (
                    price is not None
                    and price >= constraints["min_price"]
                )
                else 0
            )

        # RAM (handles both dynamic min_ram_gb and legacy ram_gb)
        if "min_ram_gb" in constraints and constraints["min_ram_gb"] is not None:
            min_ram = constraints["min_ram_gb"]
            ram = product.get("ram_gb")
            if ram is None:
                scores.append(0)
            elif ram >= min_ram:
                scores.append(1.0)
            elif ram >= min_ram * 0.5:
                scores.append(0.5)
            else:
                scores.append(0)
        elif "ram_gb" in constraints and constraints["ram_gb"] is not None:
            ram = product.get("ram_gb")
            if ram is None:
                scores.append(0)
            elif ram == constraints["ram_gb"]:
                scores.append(1)
            elif ram > constraints["ram_gb"]:
                scores.append(0.75)
            else:
                scores.append(0)

        # Storage (handles both dynamic min_storage_gb and legacy storage_gb)
        if "min_storage_gb" in constraints and constraints["min_storage_gb"] is not None:
            min_st = constraints["min_storage_gb"]
            storage = product.get("storage_gb")
            if storage is None:
                scores.append(0)
            elif storage >= min_st:
                scores.append(1.0)
            elif storage >= min_st * 0.5:
                scores.append(0.5)
            else:
                scores.append(0)
        elif "storage_gb" in constraints and constraints["storage_gb"] is not None:
            storage = product.get("storage_gb")
            if storage is None:
                scores.append(0)
            elif storage == constraints["storage_gb"]:
                scores.append(1)
            elif storage > constraints["storage_gb"]:
                scores.append(0.75)
            else:
                scores.append(0)

        # Screen size (handles min_screen_size/max_screen_size range, and legacy screen_inches)
        if ("min_screen_size" in constraints and constraints["min_screen_size"] is not None) or \
           ("max_screen_size" in constraints and constraints["max_screen_size"] is not None):
            screen = product.get("screen_inches")
            if screen is None:
                scores.append(0)
            else:
                min_s = float(constraints.get("min_screen_size") or 0)
                max_s = float(constraints.get("max_screen_size") or 999)
                if min_s <= screen <= max_s:
                    scores.append(1.0)
                elif (min_s - 1.0) <= screen <= (max_s + 1.0):
                    scores.append(0.5)
                else:
                    scores.append(0)
        elif "screen_inches" in constraints and constraints["screen_inches"] is not None:
            screen = product.get("screen_inches")
            if screen is None:
                scores.append(0)
            elif abs(screen - constraints["screen_inches"]) < 0.00001:
                scores.append(1)
            elif abs(screen - constraints["screen_inches"]) <= 0.6:
                scores.append(0.5)
            else:
                scores.append(0)

        # Color (ignores unrestricted/null/any)
        if "color" in constraints and constraints["color"] is not None:
            color = str(constraints["color"]).strip().lower()
            if color and color not in ["any", "unrestricted", "all", "none"]:
                product_color = str(row.get("product_color", "") or "").lower()
                title = str(row.get("product_title", "") or "").lower()
                # Use the catalog's color field when it is present.
                text = product_color if product_color not in ("", "nan", "none") else title
                color = color.replace("grey", "gray")
                text = text.replace("grey", "gray")
                if color == "gold":
                    text = re.sub(r"\brose[- ]gold\b", "", text)
                scores.append(1 if re.search(rf"(?<!\w){re.escape(color)}(?!\w)", text) else 0)

        # Brand is the catalog brand, not a compatibility mention in the title.
        if constraints.get("brand") is not None:
            brand_val = constraints["brand"]
            brands = brand_val if isinstance(brand_val, (list, tuple, set)) else [brand_val]
            brands = [str(b).strip().lower() for b in brands if str(b).strip().lower() not in ("", "any", "unrestricted", "all", "none")]
            product_brand = str(row.get("product_brand", "")).strip().lower()
            def canonical_brand(brand):
                return "samsung" if brand in ("samsung", "samsung electronics") else brand
            if brands:
                scores.append(1 if any(canonical_brand(b) == canonical_brand(product_brand) for b in brands) else 0)

        # Capacity bounds match the option shown to the participant.
        low = constraints.get("min_capacity_cu_ft")
        high = constraints.get("max_capacity_cu_ft")
        if low is not None or high is not None:
            cap = product.get("capacity_cu_ft")
            lo = float(low) if low is not None else 0
            hi = float(high) if high is not None else float("inf")
            if cap is None:
                scores.append(0)
            elif lo <= cap <= hi:
                scores.append(1)
            elif lo * 0.6 <= cap <= hi * 1.4:
                scores.append(0.5)
            else:
                scores.append(0)

        if constraints.get("feature"):
            feature_text = " ".join(str(row.get(key, "") or "") for key in
                                    ("product_title", "product_bullet_point")).lower()
            scores.append(1 if self._feature_matches(feature_text, str(constraints["feature"]).lower()) else 0)

        if not scores:
            return 1 if constraints.get("category") else 0

        return sum(scores) / len(scores)


    # ==================================================
    # RELEVANCE
    # ==================================================

    def _semantic_relevance(self, query):

        if self.retrieval_index is not None:
            return self.retrieval_index.score(str(query))

        q = self.vectorizer.transform([query])

        return cosine_similarity(
            q,
            self.matrix
        )[0]


    def _optimized_relevance(
        self,
        query,
        constraints
    ):

        semantic = self._semantic_relevance(
            query
        )

        if not constraints:
            return semantic

        constraint_scores = np.array([
            self._constraint_score(
                row,
                constraints
            )
            for _, row in self.products.iterrows()
        ])

        # General search uses both query meaning
        # and structured attribute matching
        return (
            0.70 * semantic
            +
            0.30 * constraint_scores
        )

    def _hard_filter(
        self,
        candidates,
        constraints,
        price_column="price"
    ):

        if not constraints:
            return candidates

        if "max_price" in constraints:
            candidates = candidates[
                candidates[price_column]
                <= constraints["max_price"]
            ]

        if "min_price" in constraints:
            candidates = candidates[
                candidates[price_column]
                >= constraints["min_price"]
            ]

        return candidates

    # ==================================================
    # MODE 0 — BASELINE
    # ==================================================

    def baseline(
        self,
        query,
        category=None,
        k=10,
        constraints=None
    ):

        scores = self._semantic_relevance(
            query
        )

        candidates = self.products.copy()
        candidates["score"] = scores

        if category:
            candidates = candidates[
                candidates["category"] == category
            ]

        candidates = candidates[
            candidates["internal_stock"] == 1
        ]

        candidates = candidates[candidates["score"] > 0]

        candidates = candidates.sort_values(
            "score",
            ascending=False
        )

        result = candidates.head(k).copy()

        result["source"] = "internal"
        result["final_price"] = result["price"]

        return result


    # ==================================================
    # DIVERSITY RERANKER
    # ==================================================

    def _mmr(
        self,
        candidates,
        k=10,
        relevance_weight=0.90,
        brand_penalty=0.04
    ):

        if len(candidates) == 0:
            return candidates

        indices = candidates.index.tolist()

        # Compute candidate-to-candidate similarity ONCE
        similarity = cosine_similarity(
            self.matrix[indices]
        )

        position = {
            idx: pos
            for pos, idx in enumerate(indices)
        }

        selected = []
        remaining = indices.copy()

        while (
            remaining
            and len(selected) < k
        ):

            best = None
            best_score = -999

            for idx in remaining:

                relevance = candidates.loc[
                    idx,
                    "score"
                ]

                redundancy = 0

                if selected:

                    p = position[idx]

                    redundancy = max(
                        similarity[
                            p,
                            position[s]
                        ]
                        for s in selected
                    )

                brand = str(
                    candidates.loc[
                        idx,
                        "product_brand"
                    ]
                ).lower()

                brand_repeat = 0

                if brand:

                    for s in selected:

                        other = str(
                            candidates.loc[
                                s,
                                "product_brand"
                            ]
                        ).lower()

                        if brand == other:
                            brand_repeat = 1
                            break

                final_score = (
                    relevance_weight
                    * relevance
                    -
                    (1 - relevance_weight)
                    * redundancy
                    -
                    brand_penalty
                    * brand_repeat
                )

                if final_score > best_score:

                    best_score = final_score
                    best = idx

            selected.append(best)
            remaining.remove(best)

        return candidates.loc[
            selected
        ].copy()


    def _mmr_settings(
        self,
        search_type
    ):

        # Goal-directed / exact-product search:
        # strongly preserve relevance
        if search_type == "specific":

            return {
                "relevance_weight": 0.98,
                "brand_penalty": 0.01
            }

        # Exploratory/general search:
        # stronger diversity control
        return {
            "relevance_weight": 0.90,
            "brand_penalty": 0.04
        }

    # ==================================================
    # MODE 1 — OPTIMIZED
    # ==================================================

    def optimized(
        self,
        query,
        category=None,
        k=10,
        constraints=None,
        search_type="specific"
    ):

        scores = self._optimized_relevance(
            query,
            constraints
        )

        candidates = self.products.copy()
        candidates["score"] = scores

        if category:
            candidates = candidates[
                candidates["category"] == category
            ]

        candidates = self._hard_filter(
            candidates,
            constraints
        )

        candidates = candidates[
            candidates["internal_stock"] == 1
        ]

        candidates = candidates[candidates["score"] > 0]

        candidates = candidates.nlargest(
            80,
            "score"
        )

        if len(candidates):

            best_score = (
                candidates["score"].max()
            )

            candidates = candidates[
                candidates["score"]
                >= best_score * 0.30
            ]

        settings = self._mmr_settings(
            search_type
        )

        result = self._mmr(
            candidates,
            k=k,
            **settings
        )

        result["source"] = "internal"
        result["final_price"] = result["price"]

        return result


    # ==================================================
    # MODE 2 — ADAPTIVE ORCHESTRATION
    # ==================================================

    def orchestrated(
        self,
        query,
        category=None,
        k=10,
        constraints=None,
        search_type="specific"
    ):

        if self.orchestration_policy != "legacy":
            routes = prepare_routes(self, self._semantic_relevance(query), category,
                                    constraints, search_type)
            return select_routes(self, routes, self.orchestration_policy, k, self.routing_weights)

        scores = self._optimized_relevance(query, constraints)
        candidates = self.products.copy()
        candidates["score"] = scores
        if category:
            candidates = candidates[candidates["category"] == category].copy()

        if constraints:
            # A stockout can be fulfilled at the partner price even when its
            # internal list price falls outside the requested budget.
            partner_rows = candidates[(candidates["internal_stock"] == 0) &
                                      (candidates["partner_available"] == 1)].copy()
            partner_rows["final_price"] = partner_rows["partner_price"]
            partner_feasible = self._hard_filter(partner_rows, constraints, "partner_price")
            if "max_delivery_days" in constraints:
                partner_feasible = partner_feasible[partner_feasible["partner_delivery_days"] <= constraints["max_delivery_days"]]
            if len(partner_feasible):
                semantic = self._semantic_relevance(query)
                candidates.loc[partner_feasible.index, "score"] = (
                    0.70 * semantic[partner_feasible.index] +
                    0.30 * partner_feasible.apply(lambda row: self._constraint_score(row, constraints), axis=1)
                )
            catalog_feasible = self._hard_filter(candidates, constraints)
            candidates = candidates.loc[candidates.index.isin(catalog_feasible.index) |
                                        candidates.index.isin(partner_feasible.index)]

        candidates = candidates[candidates["score"] > 0]
        internal_ranked = candidates[candidates["internal_stock"] == 1].nlargest(80, "score")
        candidates = candidates.nlargest(100, "score").copy()

        if len(candidates) == 0:

            trace = {
                "best_product_id": None,
                "best_product_title": None,
                "internal_available": False,
                "partner_exact_available": False,
                "partner_route_feasible": False,
                "selected_action": "no_result",
                "explanation": [
                    "No feasible candidates found."
                ]
            }

            return (
                pd.DataFrame(),
                False,
                trace
            )

        best_score = candidates["score"].max()

        candidates = candidates[
            candidates["score"]
            >= best_score * 0.30
        ].copy()

        settings = self._mmr_settings(
            search_type
        )

        best = candidates.iloc[0]

        # ------------------------------------------
        # BEST PRODUCT AVAILABLE INTERNALLY
        # ------------------------------------------

        if best["internal_stock"] == 1:

            internal_ranked = internal_ranked[internal_ranked["score"] >= internal_ranked["score"].max() * 0.30]
            result = self._mmr(internal_ranked, k=k, **settings)
            result["source"] = "internal"
            result["final_price"] = result["price"]

            trace = {
                "best_product_id":
                    str(best["product_id"]),

                "best_product_title":
                    str(best["product_title"]),

                "internal_available": True,

                "partner_exact_available":
                    bool(
                        best["partner_available"]
                        == 1
                    ),

                "partner_route_feasible": False,

                "selected_action":
                    "internal_fulfillment",

                "explanation": [
                    "Best-ranked product identified.",
                    "Product is available in internal inventory.",
                    "Adaptive orchestration was not required.",
                    "Selected internal fulfillment."
                ]
            }

            return (
                result,
                False,
                trace
            )


        # ------------------------------------------
        # STOCKOUT
        # ------------------------------------------

        orchestration_triggered = True

        internal = candidates[
            candidates["internal_stock"] == 1
        ].copy()

        partner_exact_available = bool(
            best["partner_available"] == 1
        )

        partner_ok = (
            partner_exact_available
        )


        # ------------------------------------------
        # PARTNER PRICE CONSTRAINTS
        # ------------------------------------------

        if (
            partner_ok
            and constraints
            and "max_price" in constraints
        ):

            if (
                best["partner_price"]
                > constraints["max_price"]
            ):
                partner_ok = False


        if (
            partner_ok
            and constraints
            and "min_price" in constraints
        ):

            if (
                best["partner_price"]
                < constraints["min_price"]
            ):
                partner_ok = False


        # ------------------------------------------
        # PARTNER DELIVERY CONSTRAINT
        # ------------------------------------------

        if (
            partner_ok
            and constraints
            and "max_delivery_days" in constraints
        ):

            if (
                best["partner_delivery_days"]
                >
                constraints[
                    "max_delivery_days"
                ]
            ):
                partner_ok = False


        # ------------------------------------------
        # EXACT PRODUCT RECOVERED VIA PARTNER
        # ------------------------------------------

        if partner_ok:

            recovered = best.copy()

            recovered["source"] = "partner"

            recovered["final_price"] = (
                best["partner_price"]
            )

            alternatives = self._mmr(
                internal,
                k=max(k - 1, 0),
                **settings
            )

            alternatives["source"] = "internal"

            alternatives["final_price"] = (
                alternatives["price"]
            )

            recovered_df = pd.DataFrame(
                [recovered]
            )

            result = pd.concat(
                [
                    recovered_df,
                    alternatives
                ]
            ).head(k)

            trace = {
                "best_product_id":
                    str(best["product_id"]),

                "best_product_title":
                    str(best["product_title"]),

                "internal_available": False,

                "partner_exact_available": True,

                "partner_route_feasible": True,

                "selected_action":
                    "partner_exact_recovery",

                "explanation": [
                    "Best-ranked product identified.",
                    "Product is unavailable in internal inventory.",
                    "Adaptive orchestration was triggered.",
                    "Exact product is available through a partner.",
                    "Partner constraints passed.",
                    "Selected exact-product partner recovery."
                ]
            }

            return (
                result,
                orchestration_triggered,
                trace
            )


        # ------------------------------------------
        # EXACT PARTNER ROUTE NOT POSSIBLE
        # -> SUBSTITUTE RECOVERY
        # ------------------------------------------

        internal_substitutes = internal.copy()

        internal_substitutes[
            "source"
        ] = "internal"

        internal_substitutes[
            "final_price"
        ] = internal_substitutes[
            "price"
        ]


        partner_substitutes = candidates[
            (
                candidates["internal_stock"]
                == 0
            )
            &
            (
                candidates["partner_available"]
                == 1
            )
        ].copy()


        # Do not re-add unavailable exact target
        partner_substitutes = (
            partner_substitutes[
                partner_substitutes.index
                != best.name
            ]
        )


        # ------------------------------------------
        # PARTNER-SUBSTITUTE CONSTRAINTS
        # ------------------------------------------

        if constraints:

            if "max_price" in constraints:

                partner_substitutes = (
                    partner_substitutes[
                        partner_substitutes[
                            "partner_price"
                        ]
                        <= constraints[
                            "max_price"
                        ]
                    ]
                )

            if "min_price" in constraints:

                partner_substitutes = (
                    partner_substitutes[
                        partner_substitutes[
                            "partner_price"
                        ]
                        >= constraints[
                            "min_price"
                        ]
                    ]
                )

            if (
                "max_delivery_days"
                in constraints
            ):

                partner_substitutes = (
                    partner_substitutes[
                        partner_substitutes[
                            "partner_delivery_days"
                        ]
                        <= constraints[
                            "max_delivery_days"
                        ]
                    ]
                )


        partner_substitutes[
            "source"
        ] = "partner"

        partner_substitutes[
            "final_price"
        ] = partner_substitutes[
            "partner_price"
        ]


        # ------------------------------------------
        # COMBINE SUBSTITUTE ROUTES
        # ------------------------------------------

        substitutes = pd.concat(
            [
                internal_substitutes,
                partner_substitutes
            ]
        )

        result = self._mmr(
            substitutes,
            k=k,
            **settings
        )


        partner_count = len(
            partner_substitutes
        )

        internal_count = len(
            internal_substitutes
        )


        trace = {
            "best_product_id":
                str(best["product_id"]),

            "best_product_title":
                str(best["product_title"]),

            "internal_available": False,

            "partner_exact_available":
                partner_exact_available,

            "partner_route_feasible":
                False,

            "internal_substitutes_considered":
                internal_count,

            "partner_substitutes_considered":
                partner_count,

            "selected_action":
                "substitute_recovery" if len(result) else "no_result",

            "explanation": [
                "Best-ranked product identified.",
                "Product is unavailable in internal inventory.",
                "Adaptive orchestration was triggered.",
                (
                    "Exact partner route was unavailable "
                    "or failed user constraints."
                ),
                (
                    "Internal and partner substitute "
                    "routes were evaluated."
                ),
                "Selected substitute recovery." if len(result) else "No feasible substitute found."
            ]
        }

        return (
            result,
            orchestration_triggered,
            trace
        )


    # ==================================================
    # WEBSITE INTERFACE
    # ==================================================

    def search(
        self,
        query,
        mode,
        category=None,
        search_type="specific",
        k=10
    ):

        if search_type not in [
            "specific",
            "general"
        ]:
            raise ValueError(
                "search_type must be specific or general"
            )

        # Structured constraint reasoning is mainly
        # used for general exploratory searches.
        if search_type == "general":
            constraints = self.parse_query(
                query, category
            )
        else:
            constraints = {}

        if mode == "baseline":

            result = self.baseline(
                query,
                category,
                k
            )

            triggered = False

            decision_trace = {
                "selected_action":
                    "baseline_internal_retrieval",

                "explanation": [
                    "Products ranked using semantic relevance." if self.retrieval_model == "tfidf"
                    else f"Products ranked using {self.retrieval_model} retrieval.",
                    "Only internal inventory was searched.",
                    "No adaptive orchestration was used."
                ]
            }


        elif mode == "optimized":

            result = self.optimized(
                query,
                category,
                k,
                constraints,
                search_type
            )

            triggered = False

            decision_trace = {
                "selected_action":
                    "optimized_internal_retrieval",

                "explanation": [
                    "Query processed using optimized relevance.",
                    "Relevance-diversity reranking was applied.",
                    "Only internal inventory was searched.",
                    "No adaptive stockout orchestration was used."
                ]
            }

        elif mode == "orchestrated":

            (
                result,
                triggered,
                decision_trace
            ) = self.orchestrated(
                query,
                category,
                k,
                constraints,
                search_type
            )

        else:
            raise ValueError(
                "mode must be baseline, "
                "optimized or orchestrated"
            )

        # Add constraint match percentage
        if len(result):

            result[
                "constraint_match"
            ] = result.apply(
                lambda row:
                self._constraint_score(
                    row,
                    constraints
                ),
                axis=1
            )

        columns = [
            "product_id",
            "product_title",
            "product_brand",
            "product_color",
            "category",
            "price",
            "source",
            "score",
            "final_price",
            "partner_delivery_days",
            "constraint_match"
        ]

        if "partner_delivery_days" in result.columns:
            result.loc[
                result["source"] != "partner",
                "partner_delivery_days"
            ] = None

        output = result[
            [
                c for c in columns
                if c in result.columns
            ]
        ]

        # Convert NaN values to JSON-safe None
        output = output.astype(object).where(
            pd.notnull(output),
            None
        )

        return {
            "query": query,
            "search_type": search_type,
            "mode": mode,
            "category": category,
            "parsed_constraints": constraints,
            "orchestration_triggered": triggered,
            "decision_trace": decision_trace,
            "results": output.to_dict(
                orient="records"
            )
        }
