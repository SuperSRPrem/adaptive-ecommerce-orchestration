import csv
import io
import json
import os
from study_database import StudyDatabase, remote_url
from study_github import github_storage, retry_conflicts
import random
from itertools import permutations
from collections import Counter
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional


BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_DB_PATH = os.path.join(BASE_DIR, "data", "experiments.db")
MODES = ("baseline", "optimized", "orchestrated")
STUDY_VERSION = "3"
GROUPS = ("normal", "partner_recovery", "substitute_only", "general")


class ExperimentStore:
    """Transactional persistence for human-evaluation sessions, tasks and questionnaires."""

    def __init__(self, db_path: Optional[str] = None, *, database_url: Optional[str] = None):
        if db_path is not None and database_url is not None:
            raise RuntimeError("Specify either a database path or URL, not both.")
        github = github_storage(os.environ) if db_path is None and database_url is None else None
        if github:
            self.db_path = None
            self.database = StudyDatabase(github=github)
            self._init_db()
            return
        url = database_url if database_url is not None else remote_url(os.environ) if db_path is None else None
        if url:
            self.db_path = None
            self.database = StudyDatabase(url=url)
            self._init_db()
            return
        if db_path is None:
            self.db_path = os.path.abspath(os.environ.get("EXPERIMENT_DB_PATH") or DEFAULT_DB_PATH)
        elif not os.path.isabs(db_path):
            if not os.path.exists(os.path.dirname(db_path)) and not os.path.exists(db_path):
                self.db_path = os.path.join(BASE_DIR, db_path)
            else:
                self.db_path = db_path
        else:
            self.db_path = db_path

        self.database = StudyDatabase(path=self.db_path)
        self._init_db()

    def _connect(self):
        return self.database.connect()

    @retry_conflicts
    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS experiment_sessions (
                    session_id TEXT PRIMARY KEY,
                    consent_given INTEGER NOT NULL DEFAULT 0,
                    started_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    completed_at TEXT,
                    status TEXT NOT NULL DEFAULT 'in_progress',
                    tasks_completed INTEGER NOT NULL DEFAULT 0
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS experiment_tasks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT NOT NULL,
                    task_number INTEGER NOT NULL,
                    scenario_id TEXT NOT NULL,
                    search_type TEXT NOT NULL,
                    category TEXT NOT NULL,
                    query TEXT NOT NULL,
                    hidden_target_json TEXT NOT NULL,
                    assignment_json TEXT NOT NULL,
                    baseline_results_json TEXT NOT NULL,
                    optimized_results_json TEXT NOT NULL,
                    orchestrated_results_json TEXT NOT NULL,
                    baseline_eval_json TEXT NOT NULL,
                    optimized_eval_json TEXT NOT NULL,
                    orchestrated_eval_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS experiment_submissions (
                    submission_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT NOT NULL UNIQUE,
                    search_type TEXT NOT NULL,
                    scenario_id TEXT NOT NULL,
                    category TEXT NOT NULL,
                    query TEXT NOT NULL,
                    hidden_target_json TEXT NOT NULL,
                    assignment_json TEXT NOT NULL,
                    results_summary_json TEXT NOT NULL,
                    evaluations_json TEXT NOT NULL,
                    all_tasks_json TEXT NOT NULL,
                    overall_satisfaction INTEGER NOT NULL,
                    perceived_relevance INTEGER NOT NULL,
                    ease_of_finding INTEGER NOT NULL,
                    perceived_usefulness INTEGER NOT NULL,
                    perceived_diversity INTEGER NOT NULL,
                    product_confidence INTEGER NOT NULL,
                    purchase_intention INTEGER NOT NULL,
                    return_intention INTEGER NOT NULL,
                    repeat_purchase_intention INTEGER NOT NULL,
                    target_retrieval_outcome TEXT NOT NULL,
                    preferred_condition TEXT NOT NULL,
                    condition_ratings_json TEXT NOT NULL,
                    comments TEXT,
                    submitted_at TEXT NOT NULL
                )
                """
            )
            conn.execute("""CREATE TABLE IF NOT EXISTS study_allocations (
                session_id TEXT PRIMARY KEY, phase TEXT NOT NULL, group_id TEXT NOT NULL,
                scenario_json TEXT NOT NULL, assignment_json TEXT NOT NULL,
                consent_at TEXT NOT NULL
            )""")
            conn.commit()

    @retry_conflicts
    def allocate_session(self, session_id, scenarios, phase):
        """Balance assignments within phase, keeping assignments stable on retries."""
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM study_allocations WHERE session_id=?", (session_id,)).fetchone()
            if row:
                return self._allocation(row)
            if conn.execute("SELECT 1 FROM experiment_sessions WHERE session_id=?", (session_id,)).fetchone():
                raise ValueError("Please start a new study session.")
            existing = conn.execute("SELECT * FROM study_allocations WHERE phase=?", (phase,)).fetchall()
            groups = Counter(r["group_id"] for r in existing)
            group = random.choice([g for g in GROUPS if groups[g] == min(groups[g] for g in GROUPS)])
            same_group = [r for r in existing if r["group_id"] == group]
            orders = list(permutations(MODES))
            counts = Counter(tuple(c["conditionId"] for c in json.loads(r["assignment_json"])["columns"]) for r in same_group)
            order = random.choice([o for o in orders if counts[o] == min(counts[o] for o in orders)])
            pool = scenarios["general"] if group == "general" else [
                sc for sc in scenarios["specific"] if sc["scenario_type"] == group]
            scenario_counts = Counter((json.loads(r["scenario_json"]) or {}).get("id") for r in same_group)
            scenario = random.choice([sc for sc in pool if scenario_counts[sc["id"]] == min(scenario_counts[x["id"]] for x in pool)])
            assignment = {"randomized": True, "blindedMode": True, "columns": [
                {"displayLabel": f"Search Experience {letter}", "variantLabel": f"System {letter}",
                 "shortCode": f"exp_{letter.lower()}", "conditionId": mode}
                for letter, mode in zip("ABC", order)]}
            now = self._now_iso()
            conn.execute("INSERT INTO experiment_sessions (session_id, consent_given, started_at, updated_at) VALUES (?,1,?,?)", (session_id, now, now))
            conn.execute("INSERT INTO study_allocations VALUES (?,?,?,?,?,?)",
                         (session_id, phase, group, json.dumps(scenario), json.dumps(assignment), now))
            return self._allocation(conn.execute("SELECT * FROM study_allocations WHERE session_id=?", (session_id,)).fetchone())

    @staticmethod
    def _allocation(row):
        return {"session_id": row["session_id"], "phase": row["phase"], "group": row["group_id"],
                "scenario": json.loads(row["scenario_json"]), "assignment": json.loads(row["assignment_json"]),
                "consent_at": row["consent_at"], "study_version": STUDY_VERSION}

    def get_allocation(self, session_id):
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM study_allocations WHERE session_id=?", (session_id,)).fetchone()
            if not row:
                raise ValueError("Please agree to participate before searching.")
            return self._allocation(row)

    @staticmethod
    def _now_iso() -> str:
        return datetime.now(timezone.utc).isoformat()

    @retry_conflicts
    def upsert_session(
        self,
        session_id: str,
        consent_given: bool = False,
        status: str = "in_progress",
    ) -> Dict[str, Any]:
        now = self._now_iso()
        with self._connect() as conn:
            existing = conn.execute(
                "SELECT * FROM experiment_sessions WHERE session_id = ?",
                (session_id,),
            ).fetchone()

            if existing is None:
                conn.execute(
                    """
                    INSERT INTO experiment_sessions (
                        session_id, consent_given, started_at, updated_at, completed_at, status, tasks_completed
                    ) VALUES (?, ?, ?, ?, ?, ?, 0)
                    """,
                    (
                        session_id,
                        1 if consent_given else 0,
                        now,
                        now,
                        now if status == "completed" else None,
                        status,
                    ),
                )
            else:
                completed_at = existing["completed_at"] or (
                    now if status == "completed" else None
                )
                next_status = (
                    "completed"
                    if existing["status"] == "completed" or status == "completed"
                    else status
                )
                conn.execute(
                    """
                    UPDATE experiment_sessions
                    SET consent_given = ?, updated_at = ?, completed_at = ?, status = ?
                    WHERE session_id = ?
                    """,
                    (
                        1 if (consent_given or existing["consent_given"]) else 0,
                        now,
                        completed_at,
                        next_status,
                        session_id,
                    ),
                )
            conn.commit()

        return {
            "session_id": session_id,
            "consent_given": consent_given,
            "status": status,
            "updated_at": now,
        }

    @retry_conflicts
    def record_task(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        now = self._now_iso()
        session_id = str(payload["session_id"])

        results_by_mode = payload.get("results_by_mode", {})
        evaluations_by_mode = payload.get("evaluations_by_mode", {})

        with self._connect() as conn:
            session = conn.execute("SELECT consent_given, status FROM experiment_sessions WHERE session_id = ?", (session_id,)).fetchone()
            if session is None or not session["consent_given"]:
                raise ValueError("Consent must be recorded before logging a task.")
            if session["status"] == "completed":
                raise ValueError("This session has already been completed.")
            if payload.get("server_numbered"):
                payload = {**payload, "task_number": conn.execute("SELECT COALESCE(MAX(task_number),0)+1 AS next_task FROM experiment_tasks WHERE session_id=?", (session_id,)).fetchone()["next_task"]}
            existing = conn.execute("SELECT id, scenario_id, query, created_at FROM experiment_tasks WHERE session_id = ? AND task_number = ? ORDER BY id LIMIT 1", (session_id, int(payload.get("task_number", 1)))).fetchone()
            if existing is not None:
                if existing["scenario_id"] != payload["scenario_id"] or existing["query"] != payload["query"]:
                    raise ValueError("This task number was already used for a different query.")
                return {"status": "task_logged", "task_id": existing["id"], "session_id": session_id, "recorded_at": existing["created_at"]}
            cursor = conn.execute(
                """
                INSERT INTO experiment_tasks (
                    session_id,
                    task_number,
                    scenario_id,
                    search_type,
                    category,
                    query,
                    hidden_target_json,
                    assignment_json,
                    baseline_results_json,
                    optimized_results_json,
                    orchestrated_results_json,
                    baseline_eval_json,
                    optimized_eval_json,
                    orchestrated_eval_json,
                    created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) RETURNING id
                """,
                (
                    session_id,
                    int(payload.get("task_number", 1)),
                    str(payload["scenario_id"]),
                    str(payload["search_type"]),
                    str(payload["category"]),
                    str(payload["query"]),
                    json.dumps(payload.get("hidden_target", {})),
                    json.dumps(payload.get("assignment", {})),
                    json.dumps(results_by_mode.get("baseline", [])),
                    json.dumps(results_by_mode.get("optimized", [])),
                    json.dumps(results_by_mode.get("orchestrated", [])),
                    json.dumps(evaluations_by_mode.get("baseline", {})),
                    json.dumps(evaluations_by_mode.get("optimized", {})),
                    json.dumps(evaluations_by_mode.get("orchestrated", {})),
                    now,
                ),
            )
            task_id = cursor.fetchone()["id"]

            task_count = conn.execute(
                "SELECT COUNT(*) AS cnt FROM experiment_tasks WHERE session_id = ?",
                (session_id,),
            ).fetchone()["cnt"]

            conn.execute(
                """
                UPDATE experiment_sessions
                SET tasks_completed = ?, updated_at = ?
                WHERE session_id = ?
                """,
                (task_count, now, session_id),
            )
            conn.commit()

        return {
            "status": "task_logged",
            "task_id": task_id,
            "session_id": session_id,
            "recorded_at": now,
        }

    @retry_conflicts
    def record_study_submission(self, payload):
        """Use the immutable server-recorded task, never client-supplied results or evaluation."""
        session_id = payload["session_id"]
        now = self._now_iso()
        with self._connect() as conn:
            allocation = conn.execute("SELECT * FROM study_allocations WHERE session_id=?", (session_id,)).fetchone()
            if not allocation:
                raise ValueError("Consent must be recorded before submitting.")
            existing = conn.execute("SELECT submission_id, submitted_at FROM experiment_submissions WHERE session_id=?", (session_id,)).fetchone()
            if existing:
                return {"status": "recorded", "session_id": session_id, "submission_id": existing["submission_id"], "recorded_at": existing["submitted_at"]}
            task = conn.execute("SELECT * FROM experiment_tasks WHERE session_id=? AND id=?", (session_id, payload["task_id"])).fetchone()
            if not task:
                raise ValueError("No matching recorded search task.")
            latest = conn.execute("SELECT MAX(id) AS latest FROM experiment_tasks WHERE session_id=?", (session_id,)).fetchone()["latest"]
            if task["id"] != latest:
                raise ValueError("Please rate the most recent search results.")
            ratings = payload["questionnaire"]["condition_ratings"]
            results = {m: json.loads(task[f"{m}_results_json"]) for m in MODES}
            evaluations = {m: json.loads(task[f"{m}_eval_json"]) for m in MODES}
            target = json.loads(task["hidden_target_json"])
            selections = {}
            for mode in MODES:
                choice = ratings[mode]["selectedProductId"]
                if choice is None:
                    selections[mode] = {"selected": False}
                else:
                    match = next(((i, p) for i, p in enumerate(results[mode], 1) if p["product_id"] == choice), None)
                    if match is None:
                        raise ValueError("Selected product was not in the recorded results.")
                    rank, product = match
                    selections[mode] = {"selected": True, "product_id": choice, "rank": rank,
                        "price": product.get("final_price", product.get("price")), "source": product.get("source"),
                        "exact_target": choice == target.get("target_product_id") if task["search_type"] == "specific" else None,
                        "constraint_match_percent": None}
                    if task["search_type"] == "general":
                        selections[mode]["constraint_match_percent"] = evaluations[mode].get("product_match_percent", {}).get(choice)
            q = payload["questionnaire"]
            meta = {**ratings, "_study_version": STUDY_VERSION, "_phase": allocation["phase"],
                    "_group": allocation["group_id"], "_background": q["background"], "_choices": selections,
                    "_task_id": task["id"]}
            # Legacy non-null columns use zero/empty only as internal missing-value markers.
            # v3 reports/export deliberately omit these discontinued overall ratings.
            cursor = conn.execute("""INSERT INTO experiment_submissions (
                session_id,search_type,scenario_id,category,query,hidden_target_json,assignment_json,
                results_summary_json,evaluations_json,all_tasks_json,
                overall_satisfaction,perceived_relevance,ease_of_finding,perceived_usefulness,
                perceived_diversity,product_confidence,purchase_intention,return_intention,repeat_purchase_intention,
                target_retrieval_outcome,preferred_condition,condition_ratings_json,comments,submitted_at
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) RETURNING submission_id""",
                (session_id,task["search_type"],task["scenario_id"],task["category"],task["query"],task["hidden_target_json"],
                 task["assignment_json"],json.dumps(results),json.dumps(evaluations),json.dumps([{"task_id":task["id"]}]),
                 0,0,0,0,0,0,0,0,0,"",q["preferred_condition"],json.dumps(meta),q.get("comments",""),now))
            submission_id = cursor.fetchone()["submission_id"]
            conn.execute("UPDATE experiment_sessions SET completed_at=?, updated_at=?, status='completed' WHERE session_id=?", (now, now, session_id))
            return {"status":"recorded","session_id":session_id,"submission_id":submission_id,"recorded_at":now}

    def _filtered_records(self, version=None, phase=None):
        with self._connect() as conn:
            sessions = conn.execute("SELECT * FROM experiment_sessions").fetchall()
            tasks = conn.execute("SELECT * FROM experiment_tasks").fetchall()
            submissions = conn.execute("SELECT * FROM experiment_submissions ORDER BY submission_id DESC").fetchall()
            allocations = conn.execute("SELECT * FROM study_allocations").fetchall()
        if version is None:
            return sessions, tasks, submissions
        allowed = {r["session_id"] for r in allocations if version == STUDY_VERSION and r["phase"] == phase}
        if version in ("2", "legacy"):
            allocated = {r["session_id"] for r in allocations}
            allowed = {
                r["session_id"] for r in submissions
                if r["session_id"] not in allocated
                and json.loads(r["condition_ratings_json"] or "{}").get("_study_version", "legacy") == version
            }
        return ([r for r in sessions if r["session_id"] in allowed],
                [r for r in tasks if r["session_id"] in allowed],
                [r for r in submissions if r["session_id"] in allowed])

    @retry_conflicts
    def record_submission(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        now = self._now_iso()
        session_id = str(payload["session_id"])

        with self._connect() as conn:
            session = conn.execute("SELECT consent_given FROM experiment_sessions WHERE session_id = ?", (session_id,)).fetchone()
            if session is None or not session["consent_given"]:
                raise ValueError("Consent must be recorded before submitting feedback.")
            existing = conn.execute(
                "SELECT submission_id, submitted_at FROM experiment_submissions WHERE session_id = ?",
                (session_id,),
            ).fetchone()
            if existing is not None:
                raise ValueError(
                    f"Duplicate submission: Session {session_id} was already submitted at {existing['submitted_at']}."
                )

            q = payload["questionnaire"]
            cursor = conn.execute(
                """
                INSERT INTO experiment_submissions (
                    session_id,
                    search_type,
                    scenario_id,
                    category,
                    query,
                    hidden_target_json,
                    assignment_json,
                    results_summary_json,
                    evaluations_json,
                    all_tasks_json,
                    overall_satisfaction,
                    perceived_relevance,
                    ease_of_finding,
                    perceived_usefulness,
                    perceived_diversity,
                    product_confidence,
                    purchase_intention,
                    return_intention,
                    repeat_purchase_intention,
                    target_retrieval_outcome,
                    preferred_condition,
                    condition_ratings_json,
                    comments,
                    submitted_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) RETURNING submission_id
                """,
                (
                    session_id,
                    str(payload["search_type"]),
                    str(payload["scenario_id"]),
                    str(payload["category"]),
                    str(payload["query"]),
                    json.dumps(payload.get("hidden_target", {})),
                    json.dumps(payload.get("assignment", {})),
                    json.dumps(payload.get("results_summary", {})),
                    json.dumps(payload.get("evaluations", {})),
                    json.dumps(payload.get("tasks_log", [])),
                    int(q["overall_satisfaction"]),
                    int(q["perceived_relevance"]),
                    int(q["ease_of_finding"]),
                    int(q["perceived_usefulness"]),
                    int(q["perceived_diversity"]),
                    int(q["product_confidence"]),
                    int(q["purchase_intention"]),
                    int(q["return_intention"]),
                    int(q["repeat_purchase_intention"]),
                    str(q["target_retrieval_outcome"]),
                    str(q["preferred_condition"]),
                    json.dumps({**q.get("condition_ratings", {}), "_study_version": "2"}),
                    str(q.get("comments", "") or ""),
                    now,
                ),
            )
            submission_id = cursor.fetchone()["submission_id"]

            conn.execute(
                """
                INSERT INTO experiment_sessions (
                    session_id, consent_given, started_at, updated_at, completed_at, status, tasks_completed
                ) VALUES (?, 1, ?, ?, ?, 'completed', ?)
                ON CONFLICT(session_id) DO UPDATE SET
                    consent_given = 1,
                    updated_at = excluded.updated_at,
                    completed_at = excluded.completed_at,
                    status = 'completed',
                    tasks_completed = CASE WHEN experiment_sessions.tasks_completed > excluded.tasks_completed
                        THEN experiment_sessions.tasks_completed ELSE excluded.tasks_completed END
                """,
                (
                    session_id,
                    now,
                    now,
                    now,
                    max(1, len(payload.get("tasks_log", []))),
                ),
            )
            conn.commit()

        return {
            "status": "recorded",
            "submission_id": submission_id,
            "session_id": session_id,
            "recorded_at": now,
        }

    def get_summary(self, version=None, phase=None) -> Dict[str, Any]:
        sessions, tasks, submissions = self._filtered_records(version, phase)

        total_sessions = len(sessions)
        completed_sessions = sum(1 for s in sessions if s["status"] == "completed")
        incomplete_sessions = total_sessions - completed_sessions

        likert_keys = [
            "overall_satisfaction",
            "perceived_relevance",
            "ease_of_finding",
            "perceived_usefulness",
            "perceived_diversity",
            "product_confidence",
            "purchase_intention",
            "return_intention",
            "repeat_purchase_intention",
        ]
        questionnaire_means: Dict[str, Optional[float]] = {}
        for key in likert_keys:
            if submissions:
                vals = [float(sub[key]) for sub in submissions if sub[key] is not None and 1 <= sub[key] <= 5]
                questionnaire_means[key] = round(sum(vals) / len(vals), 2) if vals else None
            else:
                questionnaire_means[key] = None

        preferred_counts = {
            "baseline": 0,
            "optimized": 0,
            "orchestrated": 0,
            "no_preference": 0,
        }
        retrieval_outcome_counts = {
            "exact": 0,
            "alternative": 0,
            "none": 0,
        }

        condition_rating_sums: Dict[str, Dict[str, List[float]]] = {
            "baseline": {},
            "optimized": {},
            "orchestrated": {},
        }

        for sub in submissions:
            pref = sub["preferred_condition"]
            if pref in preferred_counts:
                preferred_counts[pref] += 1
            else:
                preferred_counts["no_preference"] += 1

            outcome = sub["target_retrieval_outcome"]
            if outcome in retrieval_outcome_counts:
                retrieval_outcome_counts[outcome] += 1

            try:
                c_ratings = json.loads(sub["condition_ratings_json"] or "{}")
                for mode in ("baseline", "optimized", "orchestrated"):
                    m_obj = c_ratings.get(mode, {})
                    for m_key, m_val in m_obj.items():
                        if isinstance(m_val, (int, float)):
                            condition_rating_sums[mode].setdefault(m_key, []).append(float(m_val))
            except Exception:
                pass

        condition_rating_means: Dict[str, Dict[str, Optional[float]]] = {}
        for mode, metrics_dict in condition_rating_sums.items():
            condition_rating_means[mode] = {
                m_key: round(sum(vals) / len(vals), 2) if vals else None
                for m_key, vals in metrics_dict.items()
            }

        # Link algorithmic results to the same completed task as the questionnaire.
        eval_records = []
        for sub in submissions:
            eval_obj = json.loads(sub["evaluations_json"] or "{}")
            if eval_obj:
                eval_records.append(
                    {"search_type": sub["search_type"], **{
                        mode: eval_obj.get(mode, {})
                        for mode in ("baseline", "optimized", "orchestrated")
                    }}
                )

        condition_eval_summary: Dict[str, Dict[str, Any]] = {}
        for mode in ("baseline", "optimized", "orchestrated"):
            success_vals = []
            specific_success, general_success = [], []
            mrr_vals = []
            constraint_match_vals = []

            for rec in eval_records:
                m_eval = rec.get(mode, {})
                if not m_eval:
                    continue
                if "target_success" in m_eval:
                    success = 100.0 if m_eval["target_success"] else 0.0
                    success_vals.append(success)
                    (specific_success if rec["search_type"] == "specific" else general_success).append(success)
                if rec["search_type"] == "specific" and "reciprocal_rank" in m_eval:
                    mrr_vals.append(float(m_eval["reciprocal_rank"]))
                if rec["search_type"] == "general" and "best_match_percent" in m_eval:
                    constraint_match_vals.append(float(m_eval["best_match_percent"]))

            condition_eval_summary[mode] = {
                "evaluated_tasks": sum(bool(rec.get(mode)) for rec in eval_records),
                "target_success_rate": round(sum(success_vals) / len(success_vals), 1)
                if success_vals
                else None,
                "specific_hit_at_5": round(sum(specific_success)/len(specific_success), 1) if specific_success else None,
                "general_full_match_at_5": round(sum(general_success)/len(general_success), 1) if general_success else None,
                "mean_reciprocal_rank": round(sum(mrr_vals) / len(mrr_vals), 3)
                if mrr_vals
                else None,
                "mean_constraint_match_percent": round(
                    sum(constraint_match_vals) / len(constraint_match_vals), 1
                )
                if constraint_match_vals
                else None,
            }

        condition_outcome_counts = {m: {"exact": 0, "alternative": 0, "none": 0} for m in MODES}
        condition_choice_counts = {m: {"selected": 0, "none": 0} for m in MODES}
        for sub in submissions:
            ratings = json.loads(sub["condition_ratings_json"] or "{}")
            for mode in MODES:
                outcome = ratings.get(mode, {}).get("targetRetrievalOutcome")
                if outcome in condition_outcome_counts[mode]:
                    condition_outcome_counts[mode][outcome] += 1
                selection = ratings.get("_choices", {}).get(mode)
                if selection is not None:
                    condition_choice_counts[mode]["selected" if selection["selected"] else "none"] += 1
        recent_submissions = []
        for sub in submissions[:25]:
            recent_submissions.append(
                {
                    "submission_id": sub["submission_id"],
                    "session_id": sub["session_id"],
                    "search_type": sub["search_type"],
                    "scenario_id": sub["scenario_id"],
                    "category": sub["category"],
                    "query": sub["query"],
                    "preferred_condition": sub["preferred_condition"],
                    "target_retrieval_outcome": sub["target_retrieval_outcome"],
                    "overall_satisfaction": sub["overall_satisfaction"],
                    "perceived_relevance": sub["perceived_relevance"],
                    "submitted_at": sub["submitted_at"],
                }
            )

        return {
            "study_version": version, "study_phase": phase,
            "total_sessions": total_sessions,
            "completed_sessions": completed_sessions,
            "incomplete_sessions": incomplete_sessions,
            "total_tasks_logged": len(tasks),
            "total_submissions": len(submissions),
            "questionnaire_means": questionnaire_means,
            "preferred_condition_counts": preferred_counts,
            "retrieval_outcome_counts": retrieval_outcome_counts,
            "condition_rating_means": condition_rating_means,
            "condition_outcome_counts": condition_outcome_counts,
            "condition_choice_counts": condition_choice_counts,
            "condition_evaluation_summary": condition_eval_summary,
            "recent_submissions": recent_submissions,
        }

    def export_csv(self, version=None, phase=None) -> str:
        _, _, submissions = self._filtered_records(version, phase)
        submissions = list(reversed(submissions))

        output = io.StringIO()
        writer = csv.writer(output)
        def safe_text(value):
            value = str(value or "")
            if value.lstrip().startswith(("=", "+", "-", "@")) or value.startswith(("\t", "\r", "\n")):
                return "'" + value
            return value

        headers = [
            "submission_id",
            "session_id",
            "submitted_at",
            "task_origin",
            "search_type",
            "scenario_id",
            "category",
            "participant_query",
            "hidden_target",
            "baseline_target_success",
            "baseline_rank_or_best_rank",
            "baseline_mrr_or_match_pct",
            "baseline_top_product_ids",
            "optimized_target_success",
            "optimized_rank_or_best_rank",
            "optimized_mrr_or_match_pct",
            "optimized_top_product_ids",
            "orchestrated_target_success",
            "orchestrated_rank_or_best_rank",
            "orchestrated_mrr_or_match_pct",
            "orchestrated_top_product_ids",
            "overall_satisfaction",
            "perceived_relevance",
            "ease_of_finding",
            "perceived_usefulness",
            "perceived_diversity",
            "product_confidence",
            "purchase_intention",
            "return_intention",
            "repeat_purchase_intention",
            "target_retrieval_outcome",
            "preferred_condition",
            "baseline_condition_satisfaction",
            "optimized_condition_satisfaction",
            "orchestrated_condition_satisfaction",
            "comments",
            "study_version",
            "system_a_mode",
            "system_b_mode",
            "system_c_mode",
        ]
        modes = ("baseline", "optimized", "orchestrated")
        extra_metrics = ("perceivedRelevance", "easeOfFinding", "returnIntention", "repeatPurchaseIntention", "targetRetrievalOutcome", "perceivedDiversity", "purchaseIntention")
        headers.extend(f"{mode}_{metric}" for mode in modes for metric in extra_metrics)
        headers.extend(["study_phase", "scenario_group", "age_group", "shopping_frequency", "electronics_experience", "search_familiarity", "task_id"])
        for mode in modes:
            headers.extend(f"{mode}_{key}" for key in ("reciprocal_rank", "constraint_match_percent", "selected", "selected_product_id", "selected_rank", "selected_price", "selected_source", "selected_exact_target", "selected_constraint_match_percent", "server_execution_ms", "orchestration_triggered", "ranked_results_json"))
        writer.writerow(headers)

        for sub in submissions:
            evals = json.loads(sub["evaluations_json"] or "{}")
            results_summary = json.loads(sub["results_summary_json"] or "{}")
            cond_ratings = json.loads(sub["condition_ratings_json"] or "{}")
            assignment = json.loads(sub["assignment_json"] or "{}").get("columns", [])
            assigned_modes = [col.get("conditionId") for col in assignment[:3]]
            assigned_modes += [None] * (3 - len(assigned_modes))

            def extract_eval_cols(mode: str):
                m_eval = evals.get(mode, {})
                m_res = results_summary.get(mode, [])
                top_ids = "|".join(
                    str(item.get("product_id", "")) for item in m_res[:5] if item.get("product_id")
                )
                success = m_eval.get("target_success")
                rank = m_eval.get("target_rank", m_eval.get("best_rank"))
                metric = m_eval.get(
                    "reciprocal_rank", m_eval.get("best_match_percent")
                )
                return success, rank, metric, top_ids

            b_succ, b_rank, b_metric, b_ids = extract_eval_cols("baseline")
            o_succ, o_rank, o_metric, o_ids = extract_eval_cols("optimized")
            x_succ, x_rank, x_metric, x_ids = extract_eval_cols("orchestrated")

            task_origin = (
                "dynamic_builder"
                if str(sub["scenario_id"] or "").startswith("dynamic_spec_")
                else "predefined_scenario"
            )

            is_v3 = cond_ratings.get("_study_version") == STUDY_VERSION
            background = cond_ratings.get("_background", {})
            choices = cond_ratings.get("_choices", {})
            additional = [cond_ratings.get("_phase"), cond_ratings.get("_group"), *(background.get(k) for k in ("age_group", "shopping_frequency", "electronics_experience", "search_familiarity")), cond_ratings.get("_task_id")]
            for mode in modes:
                e = evals.get(mode, {})
                c = choices.get(mode, {})
                additional.extend([e.get("reciprocal_rank"), e.get("best_match_percent"), c.get("selected"), c.get("product_id"), c.get("rank"), c.get("price"), c.get("source"), c.get("exact_target"), c.get("constraint_match_percent"), e.get("server_execution_ms"), e.get("orchestration_triggered"), json.dumps(results_summary.get(mode, []))])
            writer.writerow(
                [
                    sub["submission_id"],
                    sub["session_id"],
                    sub["submitted_at"],
                    task_origin,
                    sub["search_type"],
                    sub["scenario_id"],
                    sub["category"],
                    safe_text(sub["query"]),
                    sub["hidden_target_json"],
                    b_succ,
                    b_rank,
                    None if is_v3 else b_metric,
                    b_ids,
                    o_succ,
                    o_rank,
                    None if is_v3 else o_metric,
                    o_ids,
                    x_succ,
                    x_rank,
                    None if is_v3 else x_metric,
                    x_ids,
                    None if is_v3 else sub["overall_satisfaction"],
                    None if is_v3 else sub["perceived_relevance"],
                    None if is_v3 else sub["ease_of_finding"],
                    None if is_v3 else sub["perceived_usefulness"],
                    None if is_v3 else sub["perceived_diversity"],
                    None if is_v3 else sub["product_confidence"],
                    None if is_v3 else sub["purchase_intention"],
                    None if is_v3 else sub["return_intention"],
                    None if is_v3 else sub["repeat_purchase_intention"],
                    None if is_v3 else sub["target_retrieval_outcome"],
                    sub["preferred_condition"],
                    cond_ratings.get("baseline", {}).get("overallSatisfaction"),
                    cond_ratings.get("optimized", {}).get("overallSatisfaction"),
                    cond_ratings.get("orchestrated", {}).get("overallSatisfaction"),
                    safe_text(sub["comments"]),
                    cond_ratings.get("_study_version", "legacy"),
                    *assigned_modes,
                    *(cond_ratings.get(mode, {}).get(metric) for mode in modes for metric in extra_metrics),
                    *additional,
                ]
            )

        return output.getvalue()
