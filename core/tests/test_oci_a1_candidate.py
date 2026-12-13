"""Checks the operator-facing paired artifact CLI, without deploying anything."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "deployment" / "oci" / "oci_a1_candidate.py"
COMMIT = "a" * 40
CORE = "AURA-A1-CORE.tar.gz"
WEB = "AURA-A1-WEB.zip"
INDEX = "AURA-A1-CANDIDATE.json"


def digest(data):
    return hashlib.sha256(data).hexdigest()


class TestCandidate(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name) / "candidate"
        self.directory.mkdir()
        (self.directory / CORE).write_bytes(b"synthetic core")
        (self.directory / WEB).write_bytes(b"synthetic web")
        self.index = {
            "schema": "aura.oci-a1-candidate.v1",
            "commit": COMMIT,
            "scope": "core_source_and_disconnected_static_web_no_install",
            "core": {"name": CORE, "archive_sha256": digest(b"synthetic core"),
                     "bundle_manifest_sha256": "b" * 64, "release_digest": "sha256:" + "c" * 64},
            "web": {"name": WEB, "archive_sha256": digest(b"synthetic web"), "backend": "not-connected"},
        }
        self.seal()

    def seal(self):
        data = json.dumps(self.index).encode()
        (self.directory / INDEX).write_bytes(data)
        self.pin = digest(data)

    def verify(self, *, commit=COMMIT, pin=None):
        return subprocess.run(
            [sys.executable, "-B", str(SCRIPT), "verify", "--directory", str(self.directory),
             "--commit", commit, "--index-sha256", pin or self.pin],
            capture_output=True, text=True, timeout=5,
        )

    def assert_blocked(self, result):
        self.assertEqual(result.returncode, 2, result)
        self.assertEqual(result.stdout, "")

    def test_pins_both_files_from_the_expected_candidate(self):
        result = self.verify()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout),
                         {**self.index, "status": "verified", "index_sha256": self.pin})

    def test_valid_other_commit_and_wrong_index_pin_are_rejected(self):
        self.assert_blocked(self.verify(commit="d" * 40))
        self.assert_blocked(self.verify(pin="f" * 64))

    def test_swapping_one_package_fails(self):
        (self.directory / WEB).write_bytes(b"another synthetic web")
        self.assert_blocked(self.verify())

    def test_missing_index_and_extra_file_fail(self):
        unexpected = self.directory / "additional"
        unexpected.touch()
        self.assert_blocked(self.verify())
        unexpected.unlink()
        (self.directory / INDEX).unlink()
        self.assert_blocked(self.verify())

    def test_symlink_is_not_read_even_for_the_expected_bytes(self):
        archive = self.directory / CORE
        other = self.directory.parent / "other"
        archive.rename(other)
        archive.symlink_to(other)
        self.assert_blocked(self.verify())

    def test_oversized_index_fails_before_parse(self):
        (self.directory / INDEX).write_bytes(b" " * 8193)
        self.assert_blocked(self.verify())

    def test_pinned_index_with_inconsistent_scope_or_record_is_rejected(self):
        self.index["web"]["backend"] = "connected"
        self.seal()
        self.assert_blocked(self.verify())
        self.index["web"]["backend"] = "not-connected"
        self.index["web"]["name"] = CORE
        self.seal()
        self.assert_blocked(self.verify())

    def test_build_will_not_overwrite_existing_directory(self):
        result = subprocess.run(
            [sys.executable, "-B", str(SCRIPT), "build", "--repo", str(self.directory.parent),
             "--commit", COMMIT, "--output-dir", str(self.directory)],
            capture_output=True, text=True, timeout=5,
        )
        self.assert_blocked(result)
        self.assertEqual(self.verify().returncode, 0)
