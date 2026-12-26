from typing import (
    Any,
    Dict,
    List,
    Literal,
    Optional
)

from fastapi import FastAPI, HTTPException, Response, Header, Depends
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator

from study_configuration import build_study_engine
from evaluator import Evaluator
from experiment_store import ExperimentStore
from study_github import StorageError

import json
import os
import hmac
import time


app = FastAPI(
    title="Adaptive E-Commerce Search API",
    version="1.0"
)


# Allow friend's frontend during development
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"]
)


BASE_DIR = os.path.dirname(os.path.abspath(__file__))
SCENARIOS_PATH = os.path.join(BASE_DIR, "data", "scenarios.json")
RESULTS_DIR = os.path.join(BASE_DIR, "results")

engine, STUDY_CONFIGURATION = build_study_engine()
evaluator = Evaluator(engine)
store = ExperimentStore()
STUDY_PHASE = os.environ.get("EXPERIMENT_PHASE", "pilot")
if STUDY_PHASE not in ("pilot", "main"):
    raise RuntimeError("EXPERIMENT_PHASE must be pilot or main")

@app.exception_handler(StorageError)
def storage_unavailable(request, exc):
    from fastapi.responses import JSONResponse
    return JSONResponse(status_code=503, content={"detail": str(exc)}, headers={"Cache-Control": "no-store"})


def require_durable_study():
    if (os.environ.get("RENDER") == "true" or os.environ.get("VERCEL") == "1") and not (store.database.remote or store.database.github):
        raise HTTPException(status_code=503, detail="Study storage is not configured. Please contact the researcher.")


MODES = ("baseline", "optimized", "orchestrated")
def require_researcher(authorization: Optional[str] = Header(default=None)):
    expected = os.environ.get("RESEARCHER_ACCESS_TOKEN")
    if not expected:
        raise HTTPException(status_code=503, detail="Researcher access is not configured.")
    if not authorization or not hmac.compare_digest(authorization.encode(), ("Bearer " + expected).encode()):
        raise HTTPException(status_code=401, detail="Researcher access key required.")


if os.path.isdir(RESULTS_DIR):
    app.mount("/results", StaticFiles(directory=RESULTS_DIR), name="results")


# =====================================================
# REQUEST MODELS
# =====================================================

class SearchRequest(BaseModel):

    query: str

    mode: Literal[
        "baseline",
        "optimized",
        "orchestrated"
    ]

    category: Literal[
        "phone",
        "laptop",
        "watch",
        "refrigerator"
    ]

    search_type: Literal[
        "specific",
        "general"
    ]

    k: int = Field(
        default=5,
        ge=1,
        le=20
    )


class EvaluationRequest(BaseModel):

    search_type: Literal[
        "specific",
        "general"
    ]

    results: List[
        Dict[str, Any]
    ]

    target_product_id: Optional[str] = None

    target_constraints: Optional[
        Dict[str, Any]
    ] = None


class SessionUpsertRequest(BaseModel):
    session_id: str = Field(..., min_length=20, max_length=64)
    consent_given: Literal[True]
    adult_confirmed: Literal[True]

class ExperimentRunRequest(BaseModel):
    session_id: str = Field(..., min_length=20, max_length=64)
    query: str = Field(..., min_length=1, max_length=500)
    category: Literal["phone", "laptop", "watch", "refrigerator"]
    target_constraints: Optional[Dict[str, Any]] = None

class ConditionRating(BaseModel):
    overallSatisfaction: int = Field(..., ge=1, le=5, strict=True)
    perceivedRelevance: int = Field(..., ge=1, le=5, strict=True)
    perceivedDiversity: int = Field(..., ge=1, le=5, strict=True)
    easeOfFinding: int = Field(..., ge=1, le=5, strict=True)
    purchaseIntention: int = Field(..., ge=1, le=5, strict=True)
    returnIntention: int = Field(..., ge=1, le=5, strict=True)
    repeatPurchaseIntention: int = Field(..., ge=1, le=5, strict=True)
    targetRetrievalOutcome: Literal["exact", "alternative", "none"]
    selectedProductId: Optional[str] = Field(..., min_length=1, max_length=100)

class Background(BaseModel):
    age_group: Literal["18-20", "21-24", "25-34", "35+", "prefer_not_to_say"]
    shopping_frequency: Literal["weekly", "monthly", "few_times_year", "rarely_never", "prefer_not_to_say"]
    electronics_experience: Literal["yes", "no", "prefer_not_to_say"]
    search_familiarity: Literal["very", "somewhat", "not_very", "prefer_not_to_say"]

class QuestionnaireData(BaseModel):
    preferred_condition: Literal["baseline", "optimized", "orchestrated", "no_preference"]
    condition_ratings: Dict[str, ConditionRating]
    background: Background
    comments: Optional[str] = Field(default="", max_length=500)

    @field_validator("condition_ratings")
    @classmethod
    def validate_conditions(cls, ratings):
        if set(ratings) != set(MODES):
            raise ValueError("Ratings are required for all three search modes.")
        return ratings

class ExperimentSubmissionRequest(BaseModel):
    session_id: str = Field(..., min_length=20, max_length=64)
    task_id: int = Field(..., ge=1)
    questionnaire: QuestionnaireData

# =====================================================
# HEALTH
# =====================================================

@app.get("/health")
def health():

    return {
        "status": "ok",
        "products": len(
            engine.products
        ),
        **({"study_configuration": STUDY_CONFIGURATION} if STUDY_CONFIGURATION is not None else {})
    }

@app.get("/scenarios")
def scenarios():

    with open(
        SCENARIOS_PATH,
        "r"
    ) as f:
        data = json.load(f)

    return data


# =====================================================
# PRODUCT TARGET LIST
# For website target-selection screen
# =====================================================

@app.get("/targets")
def targets(
    category: str,
    limit: int = 30
):

    if category not in [
        "phone",
        "laptop",
        "watch",
        "refrigerator"
    ]:

        raise HTTPException(
            status_code=400,
            detail="Invalid category"
        )

    data = engine.products[
        engine.products["category"]
        == category
    ].copy()

    data = data.sort_values(
        "product_title"
    )

    data = data.head(limit)

    return data[
        [
            "product_id",
            "product_title",
            "product_brand",
            "product_color",
            "price"
        ]
    ].to_dict(
        orient="records"
    )


# =====================================================
# SEARCH
# Hidden target is NOT accepted here
# =====================================================

@app.post("/search")
def search(request: SearchRequest):

    try:

        return engine.search(
            query=request.query,
            mode=request.mode,
            category=request.category,
            search_type=request.search_type,
            k=request.k
        )

    except Exception as e:

        raise HTTPException(
            status_code=500,
            detail=str(e)
        )


# =====================================================
# EVALUATION
# Called only AFTER search results exist
# =====================================================

@app.post("/evaluate")
def evaluate(
    request: EvaluationRequest
):

    try:

        return evaluator.evaluate(
            search_type=
                request.search_type,

            results=
                request.results,

            target_product_id=
                request.target_product_id,

            target_constraints=
                request.target_constraints
        )

    except ValueError as e:

        raise HTTPException(
            status_code=400,
            detail=str(e)
        )


# =====================================================
# EXPERIMENT PERSISTENCE & RESEARCHER EXPORT
# =====================================================

@app.post("/experiments/session", dependencies=[Depends(require_durable_study)])
def upsert_experiment_session(request: SessionUpsertRequest):
    try:
        return store.allocate_session(request.session_id, scenarios(), STUDY_PHASE)
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e))


@app.post("/experiments/run", dependencies=[Depends(require_durable_study)])
def run_experiment(request: ExperimentRunRequest):
    try:
        allocated = store.get_allocation(request.session_id)
        if allocated["phase"] != STUDY_PHASE:
            raise ValueError("This study phase has ended. Please start a new session.")
        query = request.query.strip()
        if not query:
            raise ValueError("Enter a search query.")
        scenario = allocated["scenario"]
        if scenario:
            search_type = "specific"
            category = scenario["category"]
            scenario_id = scenario["id"]
            hidden_target = {"target_product_id": scenario["target_product_id"],
                             "target_product_title": scenario["target_product_title"]}
        else:
            search_type = "general"
            category = request.category
            constraints = request.target_constraints or {}
            if constraints.get("category") != category:
                raise ValueError("Product requirements must match your category.")
            numeric_keys = {"min_price", "max_price", "min_ram_gb", "min_storage_gb", "min_screen_size", "max_screen_size", "min_capacity_cu_ft", "max_capacity_cu_ft"}
            for k, v in constraints.items():
                if k in numeric_keys:
                    if type(v) not in (int, float) or not 0 < v <= 10000000:
                        raise ValueError("Invalid numerical requirement.")
                elif k in {"category", "brand", "preferred_brand", "color", "feature"}:
                    if v is not None and (not isinstance(v, str) or len(v) > 100):
                        raise ValueError("Invalid product requirement.")
                else:
                    raise ValueError("Unsupported product requirement.")
            for lo, hi in (("min_price","max_price"), ("min_screen_size","max_screen_size"), ("min_capacity_cu_ft","max_capacity_cu_ft")):
                if lo in constraints and hi in constraints and constraints[lo] > constraints[hi]:
                    raise ValueError("Invalid requirement range.")
            hidden_target = {"target_constraints": constraints}
            scenario_id = "dynamic_spec_" + category
        by_mode, evaluations = {}, {}
        for mode in MODES:
            start = time.perf_counter()
            sr = engine.search(query=query, mode=mode, category=category, search_type=search_type, k=5)
            elapsed = (time.perf_counter() - start) * 1000
            results = [{**item, "rank": i} for i, item in enumerate(sr["results"], 1)]
            evaluation = evaluator.evaluate(search_type=search_type, results=results,
                target_product_id=hidden_target.get("target_product_id"), target_constraints=hidden_target.get("target_constraints"))
            if search_type == "general":
                evaluation["product_match_percent"] = {item["product_id"]: evaluator.evaluate_general(constraints, [item])["best_match_percent"] for item in results}
            evaluation["server_execution_ms"] = round(elapsed, 3)
            evaluation["orchestration_triggered"] = bool(sr.get("orchestration_triggered", False))
            evaluations[mode] = evaluation
            by_mode[mode] = {"results": results, "evaluation": evaluation, "executionTimeMs": elapsed,
                             "orchestration_triggered": sr.get("orchestration_triggered", False)}
        recorded = store.record_task({"session_id": request.session_id, "scenario_id": scenario_id,
            "search_type": search_type, "category": category, "query": query, "hidden_target": hidden_target,
            "assignment": allocated["assignment"], "results_by_mode": {m: by_mode[m]["results"] for m in MODES},
            "evaluations_by_mode": evaluations, "server_numbered": True})
        return {"task_id": recorded["task_id"], "query": query, "category": category, "search_type": search_type,
            "byCondition": by_mode, "orderedColumns": [{**slot, "data": by_mode[slot["conditionId"]]} for slot in allocated["assignment"]["columns"]]}
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e))


@app.post("/experiments/submit", dependencies=[Depends(require_durable_study)])
def submit_experiment(request: ExperimentSubmissionRequest):
    try:
        return store.record_study_submission(request.model_dump())
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e))


@app.get("/experiments/summary", dependencies=[Depends(require_researcher)])
def get_experiment_summary(version: Literal["3", "2", "legacy"] = "3", phase: Literal["pilot", "main"] = STUDY_PHASE):
    return Response(content=json.dumps(store.get_summary(version, phase)), media_type="application/json", headers={"Cache-Control": "no-store"})


@app.get("/experiments/export.csv", dependencies=[Depends(require_researcher)])
def export_experiment_csv(version: Literal["3", "2", "legacy"] = "3", phase: Literal["pilot", "main"] = STUDY_PHASE):
    return Response(content=store.export_csv(version, phase), media_type="text/csv",
                    headers={"Content-Disposition": 'attachment; filename="human_evaluation_results.csv"', "Cache-Control": "no-store"})
