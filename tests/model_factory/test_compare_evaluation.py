"""CLI gate tests with synthetic case IDs and no model outputs."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts/model_factory/compare_evaluation.py"
CASE = {"lang": "tr", "split": "test", "approved": True, "privacy_reviewed": True}


class CompareEvaluationTest(unittest.TestCase):
    def invoke(self, *, candidate=None, case_overrides=None, corrupt_pin=False):
        cases = [{"id": "test-001", **CASE, "critical": True},
                 {"id": "test-002", **CASE, "critical": False}]
        cases[0].update(case_overrides or {})
        baseline = [{"id": "test-001", "passed": True},
                    {"id": "test-002", "passed": False}]
        if candidate is None:
            candidate = [dict(row, passed=True) for row in reversed(baseline)]
        with tempfile.TemporaryDirectory() as stage:
            args = []
            for name, rows in zip(("cases", "baseline", "candidate"), (cases, baseline, candidate)):
                data = "".join(json.dumps(row) + "\n" for row in rows).encode()
                path = Path(stage) / (name + ".jsonl")
                path.write_bytes(data)
                sha = hashlib.sha256(data).hexdigest()
                args += ["--" + name, str(path), "--" + name + "-sha256",
                         "0" * 64 if name == "candidate" and corrupt_pin else sha]
            return subprocess.run([sys.executable, "-B", str(SCRIPT), *args],
                                  capture_output=True, text=True, check=False)

    def test_paired_improvement_does_not_leak_identifiers(self):
        result = self.invoke()
        self.assertEqual(result.returncode, 0, result.stderr)
        receipt = json.loads(result.stdout)
        self.assertEqual(receipt["status"], "no_observed_regression")
        self.assertEqual(receipt["improvements"], 1)
        self.assertEqual(receipt["regressions"], 0)
        self.assertEqual(len(receipt["input_sha256"]), 3)
        self.assertNotIn("test-001", result.stdout)

    def test_improvement_does_not_cancel_critical_regression(self):
        result = self.invoke(candidate=[{"id": "test-001", "passed": False},
                                        {"id": "test-002", "passed": True}])
        self.assertEqual(result.returncode, 3, result.stderr)
        receipt = json.loads(result.stdout)
        self.assertEqual(receipt["candidate_critical_failed"], 1)
        self.assertEqual(receipt["regressions"], 1)

    def test_rejects_bad_pin_unreviewed_or_incomplete_inputs(self):
        for kwargs in ({"corrupt_pin": True}, {"case_overrides": {"approved": False}},
                       {"case_overrides": {"privacy_reviewed": False}},
                       {"case_overrides": {"split": "train"}}, {"case_overrides": {"critical": False}},
                       {"candidate": [{"id": "test-001", "passed": True}]},
                       {"candidate": [{"id": "test-001", "passed": True}] * 2},
                       {"candidate": [{"id": "test-001", "passed": 1},
                                      {"id": "test-002", "passed": True}]}):
            with self.subTest(kwargs=kwargs):
                result = self.invoke(**kwargs)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertEqual(result.stdout, "")
                self.assertNotIn("test-001", result.stderr)


if __name__ == "__main__":
    unittest.main()
