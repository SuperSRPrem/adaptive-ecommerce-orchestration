"""Run against an isolated PostgreSQL database, never a production instance."""
import os
import uuid
import unittest
from concurrent.futures import ThreadPoolExecutor
from collections import Counter
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode
from unittest.mock import patch

import test_study as study_tests
from experiment_store import ExperimentStore
from study_configuration import bind_database
from study_database import StudyDatabase

TEST_URL = os.getenv("TEST_POSTGRES_URL")


@unittest.skipUnless(TEST_URL, "Set TEST_POSTGRES_URL to an isolated test database")
class PostgresStudyTests(study_tests.StudyTests):
    def setUp(self):
        import psycopg
        from psycopg import sql
        super().setUp()
        schema = "study_test_" + uuid.uuid4().hex
        with psycopg.connect(TEST_URL) as conn:
            conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        def cleanup():
            with psycopg.connect(TEST_URL) as conn:
                conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
        self.addCleanup(cleanup)
        parts = urlsplit(TEST_URL)
        params = dict(parse_qsl(parts.query))
        params["options"] = "-csearch_path=" + schema
        self.url = urlunsplit(parts._replace(query=urlencode(params)))
        self.database = StudyDatabase(url=self.url)
        bind_database(self.database, {"model": "test"})
        self.store = ExperimentStore(database_url=self.url)
        self.patcher.stop()
        self.patcher = patch.object(study_tests.api, "store", self.store)
        self.patcher.start()

    def test_concurrent_allocation_and_restart(self):
        scenarios = study_tests.api.study_tasks()
        def allocate(i):
            return ExperimentStore(database_url=self.url).allocate_session(
                f"concurrent-test-{i:05d}", scenarios, "pilot")
        with ThreadPoolExecutor(max_workers=8) as pool:
            allocations = list(pool.map(allocate, list(range(24)) + [0]*4))
        self.assertEqual(Counter(a["group"] for a in allocations[:24]),
                         {"normal":6,"partner_recovery":6,"substitute_only":6,"general":6})
        self.assertTrue(all(a == allocations[0] for a in allocations[24:]))
        self.assertEqual(ExperimentStore(database_url=self.url).get_allocation(allocations[0]["session_id"]), allocations[0])
        self.assertEqual(self.store.get_summary("3","pilot")["total_sessions"],24)
        self.assertEqual(self.store.get_summary("3","main")["total_sessions"],0)
        bind_database(self.database, {"model":"test"})
        with self.assertRaisesRegex(RuntimeError, "different configuration"):
            bind_database(self.database, {"model":"different"})

    def test_concurrent_submission_is_idempotent(self):
        a = self.consent(42)
        task = {"session_id": a["session_id"], "task_number":1,
                "scenario_id": "synthetic", "search_type":"specific", "category":"phone",
                "query":"synthetic", "assignment":a["assignment"], "hidden_target":{},
                "results_by_mode":{}, "evaluations_by_mode":{}}
        task_id = self.store.record_task(task)["task_id"]
        q = {"preferred_condition": "no_preference", "background":{},
             "condition_ratings": {m: {"selectedProductId":None} for m in ("baseline","optimized","orchestrated")}}
        payload = {"session_id":a["session_id"],"task_id":task_id,"questionnaire":q}
        def submit(_):
            return ExperimentStore(database_url=self.url).record_study_submission(payload)
        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(submit, range(8)))
        self.assertTrue(all(r == results[0] for r in results))
        self.assertEqual(self.store.get_summary("3","pilot")["total_submissions"], 1)

    def test_legacy_submission_and_export(self):
        self.store.upsert_session("legacy-test", True)
        task = {"session_id":"legacy-test", "scenario_id":"example", "search_type":"specific",
                "category":"phone","query":"phone","task_number":1}
        self.assertEqual(self.store.record_task(task)["task_id"], self.store.record_task(task)["task_id"])
        ratings = {k:4 for k in ("overall_satisfaction", "perceived_relevance", "ease_of_finding",
             "perceived_usefulness", "perceived_diversity", "product_confidence", "purchase_intention",
             "return_intention", "repeat_purchase_intention")}
        ratings.update(target_retrieval_outcome="exact",preferred_condition="baseline")
        payload = {**task,"questionnaire":ratings}
        self.store.record_submission(payload)
        self.assertEqual(self.store.get_summary("2","pilot")["total_submissions"],1)
        with self.assertRaisesRegex(ValueError,"Duplicate submission"):
            self.store.record_submission(payload)

    def test_unversioned_database_rejected(self):
        # This schema is isolated and deliberately remove only the test marker.
        with self.database.connect() as conn:
            conn.execute("DROP TABLE study_configuration")
        with self.assertRaisesRegex(RuntimeError, "new study database"):
            bind_database(self.database, {"model":"test"})
