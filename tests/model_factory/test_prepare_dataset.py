import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts" / "model_factory"
sys.path.insert(0, str(SCRIPTS))
import prepare_dataset as prepare  # noqa: E402


def row(split, number):
    messages = [
        {"role": "system", "content": "Doğal Türkçe kullan."},
        {"role": "user", "content": f"Deneme {number}: ç, ı, ü, ş, ö, ğ."},
        {"role": "assistant", "content": "Türkçe yanıt.\nİkinci satır."},
    ]
    return dict(id=f"id-{number}", source_id="fixture", group_id=f"g-{number}", license="CC0-1.0",
                approved=True, privacy_reviewed=True, lang="tr", split=split,
                content_sha256=prepare.content_digest(messages), messages=messages)


class ValidationTests(unittest.TestCase):
    def test_digest_independent_of_json_object_field_order(self):
        messages = [{"role": "user", "content": "ç"}, {"role": "assistant", "content": "ğ"}]
        equivalent = [{"content": m["content"], "role": m["role"]} for m in messages]
        self.assertEqual(prepare.content_digest(messages), prepare.content_digest(equivalent))

    def test_rejects_repeated_users_and_tools(self):
        for roles in (["user", "user"], ["user", "tool", "assistant"],
                      ["assistant", "user"], ["system", "assistant"]):
            with self.subTest(roles=roles), self.assertRaises(prepare.gate.ValidationError):
                prepare.validate_messages([dict(role=r, content="örnek") for r in roles])


@unittest.skipUnless(importlib.util.find_spec("pyarrow"), "isolated optional PyArrow unavailable")
class ParquetCliTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.input = self.root / "input.ndjson"
        self.output = self.root / "output.parquet"
        self.rows = [row(split, i) for i, split in enumerate(("train", "validation", "test", "calibration"))]

    def cli(self, rows=None, license="CC0-1.0", raw=None, options=()):
        if raw is None:
            raw = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in (rows if rows is not None else self.rows))
        self.input.write_text(raw, encoding="utf-8")
        return subprocess.run([sys.executable, "-B", str(SCRIPTS / "prepare_dataset.py"),
                               str(self.input), str(self.output), "--allow-license", license, *options],
                              check=False, capture_output=True, text=True, encoding="utf-8", timeout=20)

    def rejected(self, rows=None, **kwargs):
        result = self.cli(rows, **kwargs)
        self.assertEqual(result.returncode, 2, result)
        self.assertFalse(self.output.exists(), result)
        self.assertEqual(sorted(p.name for p in self.root.iterdir()), ["input.ndjson"])
        self.assertNotIn("Türkçe yanıt", result.stderr)
        return result

    def test_roundtrip_physical_zstd_and_private_output(self):
        import pyarrow.parquet as pq

        result = self.cli()
        self.assertEqual(result.returncode, 0, result)
        self.assertEqual(sum(json.loads(result.stdout)["split_counts"].values()), 4)
        self.assertEqual(pq.read_table(self.output).to_pylist(), self.rows)
        md = pq.ParquetFile(self.output).metadata.row_group(0)
        self.assertTrue(all(md.column(i).compression == "ZSTD" for i in range(md.num_columns)))
        if os.name == "posix":
            self.assertEqual(self.output.stat().st_mode & 0o777, 0o600)
        # Regression: no-clobber publication is independent of dataset validity.
        original = self.output.read_bytes()
        self.assertEqual(self.cli().returncode, 2)
        self.assertEqual(self.output.read_bytes(), original)

    def test_mixed_language_requires_same_explicit_permissions_at_both_entrypoints(self):
        import hashlib
        import pyarrow.parquet as pq

        english = self.rows[0]
        english["lang"] = "en"
        english["messages"] = [
            {"role": "user", "content": "Which shelf holds the red folder?"},
            {"role": "assistant", "content": "The top shelf."},
        ]
        english["content_sha256"] = prepare.content_digest(english["messages"])
        self.rejected()
        self.rejected(options=("--allow-language", "en",))
        self.rejected(options=("--allow-language", "tr", "--allow-language", "ru"))
        allow = ["--allow-language", "tr", "--allow-language", "en"]
        passed = self.cli(options=allow)
        self.assertEqual(passed.returncode, 0, passed.stderr)
        self.assertEqual(pq.read_table(self.output).to_pylist(), self.rows)
        digest = hashlib.sha256(self.output.read_bytes()).hexdigest()
        cmd = [sys.executable, "-B", str(SCRIPTS / "verify_dataset.py"),
               str(self.output), "--expected-sha256", digest, "--allow-license", "CC0-1.0"]
        self.assertEqual(subprocess.run(cmd, capture_output=True, timeout=20).returncode, 2)
        self.assertEqual(subprocess.run(cmd + allow, capture_output=True, timeout=20).returncode, 0)

    def test_rejects_content_mismatch_and_unreviewed(self):
        self.rows[0]["messages"][-1]["content"] = "Bu içerikten onay kaydı üretilmedi."
        self.assertIn("özeti", self.rejected().stderr)
        self.rows[0]["content_sha256"] = prepare.content_digest(self.rows[0]["messages"])
        self.rows[0]["privacy_reviewed"] = False
        self.assertIn("gizlilik", self.rejected().stderr)

    def test_rejects_unlicensed_and_cross_split_group(self):
        self.assertIn("lisans", self.rejected(license="MIT").stderr)
        self.rows[1]["group_id"] = self.rows[0]["group_id"]
        self.assertIn("grup", self.rejected().stderr)

    def test_rejects_missing_split_and_duplicate_keys(self):
        self.rejected(self.rows[:2])
        self.rejected(raw='{"messages": [], "messages": []}\n')

    def test_rejects_late_failure_after_batch_staged(self):
        rows = [row("train", i) for i in range(130)] + [row("validation", 130), row("test", 131)]
        rows[-1]["approved"] = False
        self.assertIn("onayı", self.rejected(rows).stderr)
