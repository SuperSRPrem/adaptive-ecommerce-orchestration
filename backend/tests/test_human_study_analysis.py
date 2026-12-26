import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "benchmarks"))
from analyze_human_study import analyze, compare, MODES, METRICS


def row(i, opt=3, orch=4, group="partner_recovery"):
    r = {"session_id":str(i), "study_version":"3", "study_phase":"main",
         "scenario_group":group, "system_a_mode":"optimized",
         "system_b_mode":"orchestrated", "system_c_mode":"baseline"}
    for mode, val in zip(MODES, (3,opt,orch)):
        r[f"{mode}_selected"]="True"
        for metric in METRICS:
            r[f"{mode}_{metric}"]=str(val)
    return r


class StudyAnalysisTests(unittest.TestCase):
    def test_primary_excludes_other_groups(self):
        rows=[row(i) for i in range(6)] + [row(6,4,3), row(7,3,3), row(8,4,1,"normal")]
        s=analyze(rows)
        self.assertEqual(s["primary"]["n"], 8)
        self.assertEqual((s["primary"]["positive"],s["primary"]["negative"],s["primary"]["ties"]), (6,1,1))
        self.assertAlmostEqual(s["primary"]["p_value"], .125)
        self.assertEqual(s["group_counts"]["normal"],1)
        self.assertTrue(all(x["holm_p_value"] >= x["p_value"] for x in s["secondary_exploratory"]))
        self.assertNotIn("session_id", str(s))

    def test_all_ties_and_empty_primary(self):
        s=analyze([row(1,3,3)])
        self.assertEqual(s["primary"]["p_value"],1)
        self.assertIsNone(s["primary"]["exact_95_ci"])
        self.assertIsNone(analyze([row(1,group="general")])["primary"]["p_value"])

    def test_reject_invalid(self):
        for updates in ({"study_phase":"pilot"},{"study_version":"2"},
                        {"optimized_repeatPurchaseIntention":""},
                        {"system_a_mode":"baseline"},{"baseline_selected":""}):
            with self.subTest(updates=updates), self.assertRaises(ValueError):
                analyze([{**row(1),**updates}])
        with self.assertRaises(ValueError):
            analyze([row(1), row(1)])
        with self.assertRaises(ValueError):
            analyze([])


if __name__ == "__main__":
    unittest.main()
