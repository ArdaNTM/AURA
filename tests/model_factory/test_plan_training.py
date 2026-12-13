import hashlib
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from test_prepare_dataset import SCRIPTS, prepare, row

REVISION = "1234567890abcdef" * 2 + "12345678"


@unittest.skipUnless(importlib.util.find_spec("pyarrow"), "isolated optional PyArrow unavailable")
class TrainingPlanCliTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.data = self.root / "private.parquet"
        self.rows = [row(split, i) for i, split in enumerate(
            ("train",) * 5 + ("validation",) * 2 + ("test",) * 2 + ("calibration",))]
        self.rows[0]["messages"][-1]["content"] = "Ç" * 5000
        self.rows[0]["content_sha256"] = prepare.content_digest(self.rows[0]["messages"])
        self.prepare()

    def prepare(self):
        raw = self.root / "source.ndjson"
        raw.write_text("".join(json.dumps(item, ensure_ascii=False) + "\n" for item in self.rows),
                       encoding="utf-8")
        result = self.cli("prepare_dataset.py", raw, self.data, "--allow-license", "CC0-1.0")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.digest = json.loads(result.stdout)["sha256"]
        raw.unlink()

    def cli(self, name, *args):
        return subprocess.run([sys.executable, "-B", str(SCRIPTS / name), *map(str, args)],
                              capture_output=True, text=True, check=False, encoding="utf-8", timeout=20)

    def plan(self, *args):
        return self.cli("plan_training.py", self.data, "--expected-sha256", self.digest,
                        "--allow-license", "CC0-1.0", "--model-revision", REVISION,
                        "--min-train", 5, "--microbatch", 2, "--accumulate", 2, "--epochs", 2, *args)

    def positive(self, result):
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")
        return json.loads(result.stdout)

    def negative(self, result, detail):
        self.assertEqual(result.returncode, 2, result)
        self.assertEqual(result.stdout, "")
        self.assertIn(detail, result.stderr)
        self.assertNotIn("Deneme", result.stderr)

    def test_exact_repeatable_plan_and_split_limited_batch_math(self):
        original = self.data.read_bytes()
        first = self.plan()
        plan = self.positive(first)
        self.assertEqual(first.stdout, self.plan().stdout)
        self.assertEqual(plan["status"], "training_plan_only")
        self.assertEqual(plan["dataset"]["sha256"], self.digest)
        self.assertEqual(plan["dataset"]["split_counts"],
                         {"train": 5, "validation": 2, "test": 2, "calibration": 1})
        expected_values = {"training_rows_per_epoch": 5, "planned_row_visits": 10,
                           "microbatches_per_epoch": 3, "optimizer_updates_per_epoch": 2,
                           "planned_optimizer_updates": 4, "final_microbatch_rows": 1,
                           "final_update_microbatches": 1}
        for key, value in expected_values.items():
            self.assertEqual(plan["workload"][key], value)
        self.assertEqual(plan["profile"]["model_revision"], REVISION)
        self.assertIn("token_counts_and_truncation", plan["unverified"])
        self.assertIn("wsl_cuda_and_memory_fit", plan["unverified"])
        reference = plan.pop("plan_sha256")
        self.assertEqual(reference, hashlib.sha256(prepare.canonical(plan)).hexdigest())
        self.assertNotEqual(reference, self.positive(self.plan("--seed", 7))["plan_sha256"])
        self.assertEqual(self.data.read_bytes(), original)
        self.assertEqual(set(self.root.iterdir()), {self.data})
        for secret in ("Türkçe yanıt", "id-0", str(self.data), "fixture"):
            self.assertNotIn(secret, first.stdout)

    def test_utf8_aggregate_counts_bytes_not_characters_and_not_tokens(self):
        stats = self.positive(self.plan())["raw_utf8_text_statistics"]
        train_stats = stats["train"]
        expected_assistant = sum(len(item["messages"][-1]["content"].encode("utf-8"))
                                 for item in self.rows if item["split"] == "train")
        self.assertEqual(train_stats["text_bytes"]["assistant"], expected_assistant)
        self.assertEqual(train_stats["message_counts"], {"assistant": 5, "system": 5, "user": 5})
        self.assertEqual(train_stats["conversation_size_buckets"]["512"], 4)
        self.assertEqual(train_stats["conversation_size_buckets"]["over_8192"], 1)

    def test_small_split_budget_or_batch_stops_without_receipt(self):
        self.negative(self.plan("--min-validation", 3), "validation")
        self.negative(self.plan("--max-updates", 3), "bütçesi")
        self.negative(self.plan("--microbatch", 6), "Mikro parti")

    def test_branch_or_mutable_model_revision_cannot_be_used(self):
        for bad in ("main", "0" * 40, "a" * 39):
            with self.subTest(bad=bad):
                self.negative(self.plan("--model-revision", bad), "commit SHA")

    def test_wrong_artifact_or_unapproved_metadata_stops_without_receipt(self):
        self.negative(self.plan("--expected-sha256", "0" * 64), "özeti")
        import pyarrow as pa
        import pyarrow.parquet as pq

        self.rows[9]["privacy_reviewed"] = False  # Calibration is not trained, but must be reviewed.
        pq.write_table(pa.Table.from_pylist(self.rows, schema=prepare.schema_for(pa)), self.data,
                       compression="ZSTD")
        self.digest = hashlib.sha256(self.data.read_bytes()).hexdigest()
        self.negative(self.plan(), "gizlilik")
