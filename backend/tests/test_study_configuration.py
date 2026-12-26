import hashlib
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from study_configuration import build_study_engine


class StudyConfigurationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.data = self.root / "data"
        self.data.mkdir()
        for name in ("products.csv", "query_products.csv", "scenarios.json"):
            (self.data / name).write_text(name)
        for name in ("api.py", "search_engine.py", "retrieval.py", "orchestration.py",
                     "evaluator.py", "experiment_store.py", "study_configuration.py"):
            (self.root / name).write_text(name)
        self.config_dir = self.root / "benchmarks/calibration_results/hybrid_minilm"
        self.config_dir.mkdir(parents=True)
        self.config = {
            "model": "hybrid_minilm", "candidate": "p0.02_d0.00",
            "calibration_eligible": True, "weights": {"price": .02, "delay": 0, "handoff": .02},
            "catalog_sha256": hashlib.sha256((self.data / "products.csv").read_bytes()).hexdigest(),
            "labels_sha256": hashlib.sha256((self.data / "query_products.csv").read_bytes()).hexdigest(),
        }
        (self.config_dir / "frozen_config.json").write_text(json.dumps(self.config))
        (self.config_dir / "decision.json").write_text(json.dumps({
            "candidate": self.config["candidate"], "calibration_eligible": True,
            "validation_eligible": True, "recommended_policy": "calibrated"}))
        self.db = self.root / "calibrated.db"
        self.env = {"EXPERIMENT_MODEL": "hybrid_minilm", "EXPERIMENT_DATA_DIR": str(self.data),
                    "EXPERIMENT_DB_PATH": str(self.db)}
        self.factory = Mock()

    def build(self, env=None):
        return build_study_engine(self.env if env is None else env, backend=self.root,
                                  engine_factory=self.factory)

    def test_default_unchanged(self):
        self.assertEqual(self.build({}), (self.factory.return_value, None))
        self.factory.assert_called_once_with()
        self.assertFalse(self.db.exists())

    def test_frozen_configuration_and_database_identity(self):
        engine, manifest = self.build()
        self.assertEqual(engine, self.factory.return_value)
        self.assertEqual(manifest["model"], "hybrid_minilm")
        self.assertEqual(self.factory.call_args.kwargs["orchestration_policy"], "calibrated")
        self.assertTrue(self.factory.call_args.kwargs["local_files_only"])
        self.assertEqual(self.factory.call_args.kwargs["routing_weights"].price, .02)
        self.assertEqual(self.build()[1], manifest)
        (self.root / "api.py").write_text("changed")
        with self.assertRaisesRegex(RuntimeError, "different configuration"):
            self.build()

    def test_reject_existing_unversioned_responses(self):
        with sqlite3.connect(self.db) as conn:
            conn.execute("CREATE TABLE experiment_submissions (id INTEGER)")
        with self.assertRaisesRegex(RuntimeError, "new study database"):
            self.build()

    def test_reject_wrong_hash_or_default_database(self):
        with self.assertRaisesRegex(RuntimeError, "separate database"):
            self.build({**self.env, "EXPERIMENT_DB_PATH": str(self.data / "experiments.db")})
        (self.data / "products.csv").write_text("changed")
        with self.assertRaisesRegex(RuntimeError, "hash mismatch"):
            self.build()
        self.factory.assert_not_called()

    def test_no_silent_model_fallback(self):
        self.factory.side_effect = RuntimeError("weights unavailable")
        with self.assertRaisesRegex(RuntimeError, "weights unavailable"):
            self.build()
        self.assertFalse(self.db.exists())


if __name__ == "__main__":
    unittest.main()
