"""Synthetic endpoint and concurrent storage tests; no live participant data."""
import base64
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
import threading
import unittest
from unittest.mock import patch

import test_study as study_tests
from experiment_store import ExperimentStore, MODES
from study_configuration import bind_database
from study_database import StudyDatabase
from study_github import GitHubStorage, StorageError, github_storage


class FakeGitHub:
    """Thread-safe Contents API simulation with authentic SHA preconditions."""
    def __init__(self):
        self.lock = threading.Lock()
        self.blob = None
        self.sha = None
        self.writes = 0
        self.conflicts = 0
        self.blob_reads = 0
        self.public = False
        self.fail_write = False
        self.force_blob = False

    def request(self, method, path, body=None, *, allowed=()):
        with self.lock:
            if path == "":
                return 200, {"private": not self.public, "default_branch": "main"}
            if path == "/branches/main":
                return 200, {}
            if method == "GET":
                if self.blob is None:
                    return 404, {}
                if path.startswith("/git/blobs/"):
                    self.blob_reads += 1
                    return 200, {"encoding":"base64", "content": self.blob}
                return 200, {"type":"file", "sha": self.sha,
                             "encoding":"none" if self.force_blob else "base64",
                             "content": "" if self.force_blob else self.blob}
            if self.fail_write:
                raise StorageError("GitHub storage is unavailable; please retry.")
            if body.get("sha") != self.sha:
                self.conflicts += 1
                return 409, {}
            self.blob = body["content"]
            self.sha = hashlib.sha1(base64.b64decode(self.blob)).hexdigest()
            self.writes += 1
            return 200, {}


class GitHubStudyTests(study_tests.StudyTests):
    def setUp(self):
        super().setUp()
        self.remote = FakeGitHub()
        self.transport = patch.object(GitHubStorage, "_request", side_effect=self.remote.request)
        self.transport.start()
        self.addCleanup(self.transport.stop)
        self.env = patch.dict(os.environ, {"GITHUB_STORAGE_REPO":"test/private",
                   "GITHUB_STORAGE_TOKEN":"test-only", "EXPERIMENT_DB_PATH":"",
                   "EXPERIMENT_DATABASE_URL":""})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.database = StudyDatabase(github=github_storage(os.environ))
        bind_database(self.database, {"model":"test"})
        self.store = ExperimentStore()
        self.patcher.stop()
        self.patcher = patch.object(study_tests.api, "store", self.store)
        self.patcher.start()

    def test_concurrent_allocations_and_retry(self):
        scenarios = study_tests.api.study_tasks()
        def allocate(i):
            return ExperimentStore().allocate_session(f"concurrent-{i}", scenarios, "pilot")
        # Force a stale write deterministically on the first two attempts.
        barrier = threading.Barrier(2)
        original = GitHubStorage.write
        counter = iter(range(2))
        def write(storage, sha, state):
            if next(counter, None) is not None:
                barrier.wait(timeout=5)
            return original(storage, sha, state)
        with patch.object(GitHubStorage, "write", write):
            with ThreadPoolExecutor(max_workers=2) as pool:
                allocations = list(pool.map(allocate,[0,1]))
        self.assertGreaterEqual(self.remote.conflicts, 1)
        with ThreadPoolExecutor(max_workers=6) as pool:
            allocations += list(pool.map(allocate, range(2,24)))
        self.assertEqual(Counter(a["group"] for a in allocations), {g:6 for g in ("normal","partner_recovery","substitute_only","general")})
        self.assertEqual(ExperimentStore().get_allocation("concurrent-0"), allocations[0])
        writes = self.remote.writes
        self.assertEqual(allocate(0), allocations[0])
        self.assertEqual(self.remote.writes, writes)

    def test_concurrent_submit_and_export_after_restart(self):
        a = self.consent(42)
        task_id = self.store.record_task({"session_id":a["session_id"],"task_number":1,
            "scenario_id":"synthetic","search_type":"specific","category":"phone","query":"synthetic",
            "assignment":a["assignment"],"hidden_target":{},"results_by_mode":{},"evaluations_by_mode":{}})["task_id"]
        payload = {"session_id":a["session_id"],"task_id":task_id,
                   "questionnaire":{"preferred_condition":"no_preference","background":{},
                     "condition_ratings":{m:{"selectedProductId":None} for m in MODES}}}
        with ThreadPoolExecutor(max_workers=6) as pool:
            results = list(pool.map(lambda _:ExperimentStore().record_study_submission(payload), range(6)))
        self.assertTrue(all(r == results[0] for r in results))
        self.remote.force_blob = True
        fresh = ExperimentStore()
        self.assertEqual(fresh.get_summary("3","pilot")["total_submissions"],1)
        self.assertEqual(fresh.get_summary("3","main")["total_submissions"],0)
        self.assertIn(a["session_id"],fresh.export_csv("3","pilot"))
        self.assertGreater(self.remote.blob_reads, 0)
        snapshot = json.loads(base64.b64decode(self.remote.blob))
        rows = next(t["rows"] for t in snapshot["tables"] if t["name"]=="experiment_submissions")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["session_id"],a["session_id"])

    def test_failed_write_not_acknowledged(self):
        self.remote.fail_write = True
        payload = {"session_id":"test-storage-failure", "consent_given":True, "adult_confirmed":True}
        r = self.client.post("/experiments/session",json=payload)
        self.assertEqual(r.status_code,503)
        self.remote.fail_write = False
        self.assertEqual(self.store.get_summary("3","pilot")["total_sessions"],0)
        self.assertEqual(self.client.post("/experiments/session",json=payload).status_code,200)
        self.assertEqual(ExperimentStore().get_summary("3","pilot")["total_sessions"],1)

    def test_configuration_and_private_repo(self):
        bind_database(self.database, {"model":"test"})
        with self.assertRaisesRegex(RuntimeError,"different configuration"):
            bind_database(self.database, {"model":"other"})
        self.remote.public = True
        with self.assertRaisesRegex(StorageError,"private storage"):
            ExperimentStore()
        with self.assertRaisesRegex(RuntimeError,"Set both"):
            github_storage({"GITHUB_STORAGE_REPO":"test/private"})
        with self.assertRaisesRegex(RuntimeError,"Unset other"):
            github_storage({"GITHUB_STORAGE_REPO":"test/private","GITHUB_STORAGE_TOKEN":"test",
                            "EXPERIMENT_DB_PATH":"test.db"})


class HostedStorageGuardTests(study_tests.StudyTests):
    def test_no_ephemeral_host_collection(self):
        with patch.dict(os.environ,{"RENDER":"true"}):
            r = self.client.post("/experiments/session",json={"session_id":"test-hosted-no-storage","consent_given":True,"adult_confirmed":True})
            self.assertEqual(r.status_code,503)
            self.assertEqual(self.client.get("/health").status_code,200)

    # The base tests are for local SQLite, and remain valid outside this guard.
