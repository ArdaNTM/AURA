import importlib.util
import pathlib
import tempfile
import unittest

path = pathlib.Path(__file__).resolve().parents[2] / "scripts/model_factory/dataset_manifest.py"
spec = importlib.util.spec_from_file_location("dataset_manifest", path)
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)


class ManifestTest(unittest.TestCase):
    def row(self):
        return {
            "id": "tr-001", "source_id": "original-lab", "group_id": "topic-a",
            "license": "CC0-1.0", "approved": True, "privacy_reviewed": True,
            "split": "train", "lang": "tr", "content_sha256": "a" * 64,
        }

    def test_metadata_only_with_approval_and_license(self):
        self.assertEqual(m.validate([self.row()], {"CC0-1.0"}), {"train": 1})

    def test_data_keys_review_and_license_fail_closed(self):
        for extra in ({"messages": []}, {"approved": False},
                      {"privacy_reviewed": False}, {"license": "NOASSERTION"}):
            with self.subTest(extra=extra), self.assertRaises(m.ValidationError):
                m.validate([self.row() | extra], {"CC0-1.0"})

    def test_exact_hash_duplicate_and_group_split_leakage(self):
        for row in ({"group_id": "different"}, {"content_sha256": "b" * 64}):
            with self.subTest(row=row), self.assertRaises(m.ValidationError):
                m.validate([self.row(), self.row() | {"id": "tr-002", "split": "test"} | row],
                           {"CC0-1.0"})

    def test_duplicate_keys_and_large_input(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "manifest.ndjson"
            path.write_bytes(b'{"id":"a","id":"b"}\n')
            with self.assertRaises(m.ValidationError):
                list(m.rows_from(path))
            path.write_bytes(b"x" * (m.MAX_LINE + 1))
            with self.assertRaises(m.ValidationError):
                list(m.rows_from(path))
