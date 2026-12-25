"""Inventory-aware route selection; relevance judgments never enter this module."""
from dataclasses import dataclass
import math

import numpy as np
import pandas as pd
from sklearn.metrics.pairwise import cosine_similarity

POLICIES = (
    "internal_only", "exact_first", "federated", "adaptive",
    "adaptive_no_price", "adaptive_no_delay", "adaptive_no_gate",
    "adaptive_no_penalties", "adaptive_no_preserve",
)
CANDIDATE_LIMIT = 80


@dataclass(frozen=True)
class RoutingWeights:
    """Explicit research configuration; never silently defaults to tuned weights."""
    price: float
    delay: float
    handoff: float = 0.02

    def __post_init__(self):
        if any(not math.isfinite(v) or v < 0 or v > 1 for v in
               (self.price, self.delay, self.handoff)):
            raise ValueError("Routing weights must be finite and between zero and one.")


@dataclass(frozen=True)
class Routes:
    candidates: pd.DataFrame
    target_id: str | None
    target_title: str | None
    target_internal: bool
    target_partner_available: bool
    target_partner_feasible: bool
    reference_price: float | None
    search_type: str


def prepare_routes(engine, scores, category=None, constraints=None, search_type="specific",
                   inventory=None):
    """Apply route-specific hard constraints before ranking. No inventory mutation."""
    constraints = constraints or {}
    products = engine.products if inventory is None else inventory
    scores = np.asarray(scores, dtype=float)
    if scores.shape != (len(products),) or not np.isfinite(scores).all():
        raise ValueError("Scores must be finite and aligned with the catalog.")
    if not products.index.equals(engine.products.index):
        raise ValueError("Inventory must preserve catalog row positions.")
    frame = products.assign(relevance=scores)
    if category:
        frame = frame[frame.category == category]
    frame = frame[frame.relevance > 0].copy()
    # Attribute preferences are soft, while budgets and delivery limits are hard.
    soft = {k: v for k, v in constraints.items()
            if k not in ("min_price", "max_price", "max_delivery_days")}
    if soft and len(frame):
        frame["relevance"] = 0.70 * frame.relevance + 0.30 * frame.apply(
            lambda row: engine._constraint_score(row, soft), axis=1)
    if frame.empty:
        return Routes(frame, None, None, False, False, False, None, search_type)
    frame = frame.sort_values(["relevance", "product_id"], ascending=[False, True])
    best = frame.iloc[0]
    peak = float(best.relevance)
    frame["normalized_relevance"] = frame.relevance / peak
    # Do not return arbitrarily weak results just because they are in stock.
    frame = frame[frame.normalized_relevance >= 0.30].copy()
    internal = frame[frame.internal_stock.eq(1)].copy()
    internal["source"] = "internal"
    internal["final_price"] = internal.price
    partner = frame[frame.internal_stock.eq(0) & frame.partner_available.eq(1)].copy()
    partner["source"] = "partner"
    partner["final_price"] = partner.partner_price
    # Missing/invalid price or delay is not a feasible partner quote.
    partner = partner[np.isfinite(partner.partner_delivery_days) & partner.partner_delivery_days.ge(0)]
    if constraints.get("max_delivery_days") is not None:
        partner = partner[partner.partner_delivery_days <= constraints["max_delivery_days"]]
    # Internal delivery time is not in ESCI or the simulation: no ETA is invented.
    routes = pd.concat([internal, partner])
    routes = routes[np.isfinite(routes.final_price) & routes.final_price.gt(0)]
    routes = engine._hard_filter(routes, {k: v for k, v in constraints.items() if v is not None},
                                 "final_price")
    ref = float(best.price) if np.isfinite(best.price) and best.price > 0 else None
    routes["price_penalty"] = (routes.final_price / ref - 1).clip(0, 1) if ref else 0.0
    routes["delay_penalty"] = np.where(routes.source.eq("partner"),
                                       routes.partner_delivery_days.fillna(0).clip(0, 7) / 7, 0)
    routes["handoff_penalty"] = routes.source.eq("partner").astype(float)
    return Routes(routes, str(best.product_id), str(best.product_title),
                  bool(best.internal_stock == 1), bool(best.partner_available == 1),
                  bool(best.name in partner.index and best.name in routes.index),
                  ref, search_type)


def _rerank(engine, candidates, k, search_type):
    """Vectorized MMR, deterministic ties by product ID. The same reranker serves each policy."""
    if candidates.empty or k <= 0:
        return candidates.iloc[:0].copy()
    pool = candidates.sort_values(["utility", "product_id"], ascending=[False, True]).head(CANDIDATE_LIMIT)
    similarity = cosine_similarity(engine.matrix[pool.index.to_numpy()])
    weights = engine._mmr_settings(search_type)
    relevance = pool.utility.to_numpy(dtype=float)
    brands = pool.product_brand.fillna("").astype(str).str.strip().str.lower().to_numpy()
    redundancy = np.zeros(len(pool))
    repeat = np.zeros(len(pool))
    available = np.ones(len(pool), dtype=bool)
    selected = []
    for _ in range(min(k, len(pool))):
        rank = (weights["relevance_weight"] * relevance
                - (1 - weights["relevance_weight"]) * redundancy
                - weights["brand_penalty"] * repeat)
        rank[~available] = -np.inf
        i = int(np.argmax(rank))
        selected.append(i)
        available[i] = False
        redundancy = np.maximum(redundancy, similarity[i])
        if brands[i]:
            repeat = np.maximum(repeat, brands == brands[i])
    return pool.iloc[selected].copy()


def select_routes(engine, prepared, policy="adaptive", k=5, calibration=None):
    if policy == "calibrated" and not isinstance(calibration, RoutingWeights):
        raise ValueError("Calibrated routing requires explicit RoutingWeights.")
    if policy not in (*POLICIES, "calibrated"):
        raise ValueError(f"Unknown routing policy: {policy}")
    if k < 1:
        raise ValueError("k must be positive.")
    routes = prepared.candidates.copy()
    target_id = prepared.target_id
    target_feasible_internal = bool(len(routes) and
        ((routes.product_id.astype(str) == target_id) & routes.source.eq("internal")).any())
    triggered = target_id is not None and not target_feasible_internal
    if len(routes):
        routes["utility"] = routes.normalized_relevance
        # Prespecified weights; not probabilities, profit, or learned preferences.
        if policy == "calibrated" and triggered:
            # General-search weights have not been fitted on specific ESCI queries.
            weights = calibration if prepared.search_type == "specific" else RoutingWeights(0.12, 0.08)
            routes["utility"] -= (weights.price * routes.price_penalty
                                  + weights.delay * routes.delay_penalty
                                  + weights.handoff * routes.handoff_penalty)
        if policy.startswith("adaptive"):
            price_weight, delay_weight = ((0.12, 0.08) if prepared.search_type == "general"
                                          else (0.08, 0.04))
            handoff_weight = 0.02
            if policy in ("adaptive_no_price", "adaptive_no_penalties"):
                price_weight = 0
            if policy in ("adaptive_no_delay", "adaptive_no_penalties"):
                delay_weight = 0
            if policy == "adaptive_no_penalties":
                handoff_weight = 0
            routes["utility"] -= (price_weight * routes.price_penalty
                                  + delay_weight * routes.delay_penalty
                                  + handoff_weight * routes.handoff_penalty)
        if policy == "internal_only" or (policy in ("exact_first", "adaptive", "adaptive_no_price",
                "adaptive_no_delay", "adaptive_no_penalties", "adaptive_no_preserve", "calibrated") and not triggered):
            routes = routes[routes.source.eq("internal")]
        if policy == "exact_first":
            exact = routes[(routes.product_id.astype(str) == target_id) & routes.source.eq("partner")]
            rest = _rerank(engine, routes[routes.source.eq("internal")],
                           k - int(not exact.empty), prepared.search_type)
            result = pd.concat([exact.head(1), rest])
        else:
            result = _rerank(engine, routes, k, prepared.search_type)
            # A feasible preferred product remains an option for specific searches,
            # even when a cheaper/faster alternative wins the utility ranking.
            # At k=1 there is no separate slot; never override the utility winner.
            if ((policy.startswith("adaptive") or policy == "calibrated") and policy != "adaptive_no_preserve"
                    and prepared.search_type == "specific" and k > 1):
                preferred = routes[(routes.product_id.astype(str) == target_id)
                                   & routes.source.eq("partner")]
                if len(preferred) and target_id not in set(result.product_id.astype(str)):
                    result = pd.concat([result.head(k - 1), preferred.head(1)])
    else:
        result = routes
    result = result.copy()
    if len(result):
        result["score"] = result.relevance
        first = result.iloc[0]
        source = str(first.source)
        same_target = str(first.product_id) == target_id
        action = ("partner_top_ranked_recovery" if same_target else "partner_alternative") if source == "partner" else (
            "internal_fulfillment" if same_target else "internal_alternative")
    else:
        action = "no_result"
    return result, triggered and policy != "internal_only", {
        "policy": policy, "best_product_id": target_id,
        "best_product_title": prepared.target_title,
        "internal_available": prepared.target_internal,
        "partner_exact_available": prepared.target_partner_available,
        "partner_route_feasible": prepared.target_partner_feasible,
        "selected_action": action,
        "explanation": ["Ranked catalog candidates without target or relevance labels.",
                        "Applied route-specific budget and partner delivery constraints.",
                        "Compared feasible fulfillment routes using " + policy + "."],
        "selected_partner_count": int(result.source.eq("partner").sum()) if len(result) else 0,
    }
