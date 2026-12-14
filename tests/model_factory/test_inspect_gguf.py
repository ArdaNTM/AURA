"""Header-only synthetic blobs; no model weights, training or private data."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts/model_factory/inspect_gguf.py"


def string(value):
    return struct.pack("<Q", len(value)) + value


def scalar(key, kind, value):
    return string(key) + struct.pack("<I", kind) + value


def candidate(*, architecture=b"qwen3", quant=15, extra=(), version=3, payload=True,
              tensor_offset=0):
    values = [
        scalar(b"general.architecture", 8, string(architecture)),
        scalar(b"general.file_type", 4, struct.pack("<I", quant)),
        scalar(b"tokenizer.ggml.tokens", 9, struct.pack("<IQ", 8, 2)
               + string(b"Sentetik") + string(b"token")),
        *extra,
    ]
    descriptor = string(b"synthetic.weight") + struct.pack("<IQIQ", 1, 1, 0, tensor_offset)
    head = b"GGUF" + struct.pack("<IQQ", version, 1, len(values)) + b"".join(values) + descriptor
    return head + b"\0" * (-len(head) % 32) + (b"\0" * 4 if payload else b"")


class TestInspectGGUF(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.file = Path(scratch.name) / "fixture-kept-local.gguf"

    def run_cli(self, blob, *, quant="Q4_K_M", sha=None, args=(), link=False):
        if link:
            other = self.file.with_name("source.gguf")
            other.write_bytes(blob)
            self.file.symlink_to(other)
        else:
            self.file.write_bytes(blob)
        return subprocess.run(
            [sys.executable, "-B", str(SCRIPT), "--gguf", str(self.file), "--sha256",
             sha or hashlib.sha256(blob).hexdigest(), "--quantization", quant, *args],
            text=True, capture_output=True, timeout=5,
        )

    def test_passes_q4_and_q5_reports_only_aggregate(self):
        for quant, code in (("Q4_K_M", 15), ("Q5_K_M", 17)):
            with self.subTest(quant=quant):
                blob = candidate(quant=code)
                result = self.run_cli(blob, quant=quant)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(json.loads(result.stdout), {
                    "status": "verified_candidate_metadata", "scope": "metadata_and_digest_only",
                    "bytes": len(blob), "sha256": hashlib.sha256(blob).hexdigest(),
                    "gguf_version": 3, "architecture": "qwen3",
                    "quantization_label": quant, "tensor_count": 1,
                })
                self.assertEqual(self.file.read_bytes(), blob)
                self.assertNotIn("Sentetik", result.stdout)

    def test_rejects_bad_hash_wrong_profile_and_incomplete_data(self):
        vectors = [
            (candidate(), {"sha": "0"*64}),
            (candidate(quant=17), {}),
            (candidate(architecture=b"unreviewed"), {}),
            (candidate(version=2), {}),
            (candidate(payload=False), {}),
            (candidate(tensor_offset=1), {}),
            (candidate(tensor_offset=32), {}),
            (candidate()[:55], {}),
            (candidate() + b"x" * (1024**2), {"args": ["--max-mib", "1"]}),
        ]
        for i, (blob, kwargs) in enumerate(vectors):
            with self.subTest(case=i):
                result = self.run_cli(blob, **kwargs)
                self.assertEqual(result.returncode, 2)
                self.assertEqual(result.stdout, "")
                self.assertNotIn(self.file.name, result.stderr)

    def test_rejects_duplicate_split_and_unsafe_array(self):
        for field in [
            scalar(b"general.file_type", 4, struct.pack("<I", 15)),
            scalar(b"split.count", 4, struct.pack("<I", 2)),
            scalar(b"unused", 9, struct.pack("<IQ", 8, 500001)),
            scalar(b"unused", 9, struct.pack("<IQ", 9, 0)),
        ]:
            with self.subTest(field=field):
                self.assertEqual(self.run_cli(candidate(extra=(field,))).returncode, 2)

    def test_rejects_symlink(self):
        result = self.run_cli(candidate(), link=True)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, "")


if __name__ == "__main__":
    unittest.main()
