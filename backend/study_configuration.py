"""Opt-in, fail-closed configuration for the calibrated study."""
import hashlib
from importlib.metadata import version
import platform
import json
import os
from pathlib import Path
from study_database import StudyDatabase, remote_url
from study_github import github_storage, retry_conflicts

from orchestration import RoutingWeights
from search_engine import SearchEngine
from retrieval import MINILM_MODEL

BACKEND = Path(__file__).resolve().parent
# Exact public snapshot used in the selected-model preflight.
MINILM_REVISION = "1110a243fdf4706b3f48f1d95db1a4f5529b4d41"


def resolve_model_snapshot():
    from huggingface_hub import snapshot_download
    path = Path(snapshot_download(MINILM_MODEL, revision=MINILM_REVISION,
                                  local_files_only=True))
    if path.name != MINILM_REVISION or not path.is_dir():
        raise RuntimeError("The pinned MiniLM snapshot is not available.")
    return path


def runtime_versions():
    return {"python": platform.python_version(),
            **{name: version(name) for name in ("numpy", "pandas", "scikit-learn",
                "scipy", "sentence-transformers", "torch", "transformers", "huggingface-hub")}}



def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


@retry_conflicts
def bind_database(database, manifest):
    """Refuse existing unversioned response databases or mismatched configurations."""
    if not isinstance(database, StudyDatabase):
        database = StudyDatabase(path=database)
    with database.connect() as conn:
        tables = database.tables(conn)
        serialized = json.dumps(manifest, sort_keys=True)
        if "study_configuration" in tables:
            row = conn.execute("SELECT manifest FROM study_configuration WHERE id=1").fetchone()
            if row is None or row["manifest"] != serialized:
                raise RuntimeError("Study database belongs to a different configuration.")
        elif tables:
            raise RuntimeError("Use a new study database; existing responses must remain separate.")
        else:
            conn.execute("CREATE TABLE study_configuration (id INTEGER PRIMARY KEY CHECK(id=1), manifest TEXT NOT NULL)")
            conn.execute("INSERT INTO study_configuration VALUES (1, ?)", (serialized,))


def build_study_engine(env=None, *, backend=BACKEND, engine_factory=SearchEngine,
                       model_resolver=resolve_model_snapshot, runtime_resolver=runtime_versions):
    env = os.environ if env is None else env
    selection = env.get("EXPERIMENT_MODEL", "legacy")
    url = remote_url(env)
    github = github_storage(env)
    if selection == "legacy":
        if url or github:
            # Legacy remains a separate configuration, never writes into a
            # calibrated study database. Useful for isolated deployment tests.
            manifest = {"model": "legacy", "storage": "github" if github else "postgresql",
                        "catalog_sha256": sha256(backend / "data/products.csv"),
                        "scenario_sha256": sha256(backend / "data/scenarios.json"),
                        "study_tasks_sha256": sha256(backend / "data/study_tasks.json"),
                        "backend_sha256": {name: sha256(backend / name) for name in
                            ("api.py", "search_engine.py", "retrieval.py", "orchestration.py",
                             "evaluator.py", "experiment_store.py", "study_configuration.py",
                             "study_database.py")}}
            engine = engine_factory()
            if github:
                manifest["backend_sha256"]["study_github.py"] = sha256(backend / "study_github.py")
            bind_database(StudyDatabase(github=github) if github else StudyDatabase(url=url), manifest)
            return engine, manifest
        return engine_factory(), None
    if selection != "hybrid_minilm":
        raise RuntimeError("EXPERIMENT_MODEL must be legacy or hybrid_minilm.")
    config_path = backend / "benchmarks/calibration_results/hybrid_minilm/frozen_config.json"
    config = json.loads(config_path.read_text())
    decision = json.loads(config_path.with_name("decision.json").read_text())
    if (config["model"] != "hybrid_minilm" or config["candidate"] != decision["candidate"]
            or not config["calibration_eligible"] or not decision["calibration_eligible"]
            or not decision["validation_eligible"] or decision["recommended_policy"] != "calibrated"):
        raise RuntimeError("The selected configuration has not passed the calibration gates.")
    data = Path(env.get("EXPERIMENT_DATA_DIR", str(backend / "data/expanded"))).resolve()
    for file, key in (("products.csv", "catalog_sha256"), ("query_products.csv", "labels_sha256")):
        if sha256(data / file) != config[key]:
            raise RuntimeError(f"Frozen dataset hash mismatch: {file}")
    if github:
        database = StudyDatabase(github=github)
    elif url:
        database = StudyDatabase(url=url)
    else:
        db_setting = env.get("EXPERIMENT_DB_PATH")
        if not db_setting or not Path(db_setting).is_absolute():
            raise RuntimeError("Calibrated mode requires an explicit absolute EXPERIMENT_DB_PATH or EXPERIMENT_DATABASE_URL.")
        db_path = Path(db_setting).resolve()
        if db_path == (backend / "data/experiments.db").resolve():
            raise RuntimeError("Calibrated mode must use a separate database.")
        database = StudyDatabase(path=db_path)
    # Resolve the exact cached snapshot, not a mutable main-branch model reference.
    model_path = model_resolver()
    manifest = {
        "embedding_model": MINILM_MODEL, "embedding_model_revision": MINILM_REVISION,
        "runtime_versions": runtime_resolver(),
        "model": selection, "candidate": config["candidate"], "weights": config["weights"],
        "storage": "github" if github else "postgresql" if url else "sqlite",
        "catalog_sha256": config["catalog_sha256"], "labels_sha256": config["labels_sha256"],
        "calibration_config_sha256": sha256(config_path),
        "scenario_sha256": sha256(backend / "data/scenarios.json"),
        "study_tasks_sha256": sha256(backend / "data/study_tasks.json"),
        "backend_sha256": {name: sha256(backend / name) for name in
                           ("api.py", "search_engine.py", "retrieval.py", "orchestration.py",
                            "evaluator.py", "experiment_store.py", "study_configuration.py", "study_database.py")},
    }
    if github:
        manifest["backend_sha256"]["study_github.py"] = sha256(backend / "study_github.py")
    # Model initialization must succeed; never silently use another model.
    engine = engine_factory(str(data / "products.csv"), retrieval_model=selection,
                            orchestration_policy="calibrated",
                            routing_weights=RoutingWeights(**config["weights"]),
                            embedding_model=str(model_path), local_files_only=True)
    bind_database(database, manifest)
    return engine, manifest
