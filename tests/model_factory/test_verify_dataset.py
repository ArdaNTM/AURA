import hashlib
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from test_prepare_dataset import SCRIPTS, prepare, row


@unittest.skipUnless(importlib.util.find_spec("pyarrow"), "isolated optional PyArrow unavailable")
class HandoffCliTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.rows = [row(split, i) for i, split in enumerate(("train", "validation", "test"))]
        self.raw = self.root / "sample.ndjson"
        self.data = self.root / "dataset.parquet"
        with self.raw.open("w", encoding="utf-8") as handle:
            for entry in self.rows:
                handle.write(json.dumps(entry, ensure_ascii=False) + "\n")

    def cli(self, name, *args):
        return subprocess.run([sys.executable, "-B", str(SCRIPTS / name), *map(str, args)],
                              check=False, capture_output=True, text=True, encoding="utf-8", timeout=20)

    def verify(self, sha, license="CC0-1.0"):
        return self.cli("verify_dataset.py", self.data, "--expected-sha256", sha, "--allow-license", license)

    def digest(self):
        return hashlib.sha256(self.data.read_bytes()).hexdigest()

    def test_prepare_digest_is_reusable_after_source_is_absent(self):
        prepared = self.cli("prepare_dataset.py", self.raw, self.data, "--allow-license", "CC0-1.0")
        self.assertEqual(prepared.returncode, 0, prepared)
        receipt = json.loads(prepared.stdout)
        self.assertEqual(receipt["sha256"], self.digest())
        self.raw.unlink()
        verified = self.verify(receipt["sha256"])
        self.assertEqual(verified.returncode, 0, verified)
        self.assertEqual(json.loads(verified.stdout)["split_counts"], receipt["split_counts"])
        self.assertEqual(set(self.root.iterdir()), {self.data})
        self.assertNotIn("Türkçe yanıt", verified.stdout)
        self.assertEqual(self.verify(receipt["sha256"], "MIT").returncode, 2)

    def test_rejects_modified_file_before_parsing(self):
        self.data.write_bytes(b"not parquet")
        failure = self.verify("0" * 64)
        self.assertEqual(failure.returncode, 2, failure)
        self.assertIn("özeti", failure.stderr)

    def test_valid_hash_is_not_enough_when_roles_or_codec_are_wrong(self):
        import pyarrow as pa
        import pyarrow.parquet as pq

        table = pa.Table.from_pylist(self.rows, schema=prepare.schema_for(pa))
        pq.write_table(table, self.data, compression="SNAPPY")
        failure = self.verify(self.digest())
        self.assertEqual(failure.returncode, 2, failure)
        self.assertIn("ZSTD", failure.stderr)
        self.rows[0]["messages"][1]["role"] = "tool"
        self.rows[0]["content_sha256"] = prepare.content_digest(self.rows[0]["messages"])
        table = pa.Table.from_pylist(self.rows, schema=prepare.schema_for(pa))
        pq.write_table(table, self.data, compression="ZSTD")
        failure = self.verify(self.digest())
        self.assertEqual(failure.returncode, 2, failure)
        self.assertIn("rolü", failure.stderr)

    def test_rejects_schema_change_even_with_matching_hash(self):
        import pyarrow as pa
        import pyarrow.parquet as pq

        pq.write_table(pa.table({"id": ["one", "two", "three"]}), self.data, compression="ZSTD")
        failure = self.verify(self.digest())
        self.assertEqual(failure.returncode, 2, failure)
        self.assertIn("şemasıyla", failure.stderr)

    def test_rejects_row_group_larger_than_preparer_can_emit(self):
        import pyarrow as pa
        import pyarrow.parquet as pq

        rows = [row("train", i) for i in range(prepare.BATCH_ROWS + 1)]
        pq.write_table(pa.Table.from_pylist(rows, schema=prepare.schema_for(pa)), self.data,
                       compression="ZSTD", row_group_size=len(rows))
        failure = self.verify(self.digest())
        self.assertEqual(failure.returncode, 2, failure)
        self.assertIn("grubu sınırı", failure.stderr)

    def test_overlap_checks_individual_turkish_turn_across_different_transcripts(self):
        import unicodedata

        prompt = "IŞIK AYARLARINI İNCELE VE KISA TÜRKÇE RAPOR HAZIRLA."
        variants = [prompt, "  ışık  ayarlarını incele\n ve kısa " +
                    unicodedata.normalize("NFD", "Türkçe rapor hazırla."), "Bu metin diğerlerinden tamamen farklıdır."]
        for i, entry in enumerate(self.rows):
            # Put the repeated prompt at a different turn within different conversations.
            if i == 1:
                entry["messages"].extend([
                    {"role": "user", "content": variants[i]},
                    {"role": "assistant", "content": "Başka bir sentetik cevap."},
                ])
            else:
                entry["messages"][1]["content"] = variants[i]
            entry["content_sha256"] = prepare.content_digest(entry["messages"])
        self.raw.write_text("".join(json.dumps(record) + "\n" for record in self.rows), encoding="utf-8")
        self.assertEqual(self.cli("prepare_dataset.py", self.raw, self.data,
                                  "--allow-license", "CC0-1.0").returncode, 0)
        self.assertEqual(self.verify(self.digest()).returncode, 0)
        checked = self.cli("verify_dataset.py", self.data, "--expected-sha256", self.digest(),
                           "--allow-license", "CC0-1.0", "--check-prompt-overlap")
        self.assertEqual(checked.returncode, 3, checked)
        report = json.loads(checked.stdout)
        self.assertEqual(report["status"], "prompt_overlap_blocked")
        overlap = report["prompt_overlap"]
        self.assertEqual(overlap["distinct_overlapping_prompts"], 1)
        self.assertEqual(overlap["overlaps_by_split_pair"]["train:validation"], 1)
        self.assertEqual(overlap["overlaps_by_split_pair"]["train:test"], 0)
        self.assertEqual(overlap["skipped_short_user_turns"], 1)
        self.assertNotIn("ışık", checked.stdout.lower())
        self.assertNotIn("id-", checked.stdout + checked.stderr)

    def test_overlap_passes_with_unique_prompts_and_rejects_missing_coverage(self):
        import pyarrow as pa
        import pyarrow.parquet as pq

        for idx, entry in enumerate(self.rows):
            entry["messages"][1]["content"] = f"Deneme {idx} için özgün veri kullanarak liste hazırla."
            entry["content_sha256"] = prepare.content_digest(entry["messages"])
        for expected in ("dataset_verified", "prompt_overlap_no_coverage"):
            if expected != "dataset_verified":
                self.rows[1]["messages"][1]["content"] = "Tamam."
                self.rows[1]["content_sha256"] = prepare.content_digest(self.rows[1]["messages"])
            pq.write_table(pa.Table.from_pylist(self.rows, schema=prepare.schema_for(pa)),
                           self.data, compression="ZSTD")
            checked = self.cli("verify_dataset.py", self.data, "--expected-sha256", self.digest(),
                               "--allow-license", "CC0-1.0", "--check-prompt-overlap")
            self.assertEqual(checked.returncode, 0 if expected == "dataset_verified" else 3, checked)
            self.assertEqual(json.loads(checked.stdout)["status"], expected)
        failure = self.cli("verify_dataset.py", self.data, "--expected-sha256", "0" * 64,
                           "--allow-license", "CC0-1.0", "--check-prompt-overlap")
        self.assertEqual(failure.returncode, 2, failure)
        self.assertEqual(failure.stdout, "")
