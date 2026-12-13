import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

from test_worker import ANSWER, DIGEST, TAG, endpoint

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "local_gpu_handoff.py"
PAYLOAD = '{"message":"Gizli yerel örnek."}'
BAD_SHA = "e" * 64


@unittest.skipUnless(sys.platform == "linux", "Linux directory lease")
class HandoffCLI(unittest.TestCase):
    def invoke(self, action, directory, *flags, payload=None):
        return subprocess.run([sys.executable, "-B", str(SCRIPT), action, "--directory", str(directory), *flags],
                              input=payload, text=True, capture_output=True, timeout=9)

    def prepare(self, directory, payload=PAYLOAD):
        proc = self.invoke("prepare", directory, payload=payload)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertNotIn("Gizli", proc.stdout)
        return json.loads(proc.stdout)["request_sha256"]

    def run_job(self, directory, port, sha, model_sha=DIGEST):
        return self.invoke("run", directory, "--port", str(port),
                           "--request-sha256", sha, "--model", TAG, "--model-sha256", model_sha)

    def test_explicit_safe_job_receipt_uses_real_worker_and_never_replays(self):
        with tempfile.TemporaryDirectory() as name, endpoint("warm") as (port, calls):
            p = Path(name)
            request_sha = self.prepare(p)
            self.assertEqual(calls, [])
            self.assertEqual((p / "request.json").stat().st_mode & 0o777, 0o600)
            result = self.run_job(p, port, request_sha)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertNotIn(ANSWER, result.stdout)
            self.assertEqual([path for path, _ in calls], ["/api/tags", "/api/ps", "/api/chat", "/api/tags", "/api/ps"])
            result_sha = json.loads(result.stdout)["result_sha256"]
            self.assertEqual(hashlib.sha256((p / "result.json").read_bytes()).hexdigest(), result_sha)
            self.assertEqual((p / "result.json").stat().st_mode & 0o777, 0o600)
            read = self.invoke("read", p, "--result-sha256", result_sha, "--request-sha256", request_sha)
            self.assertEqual(read.returncode, 0, read.stderr)
            self.assertEqual(json.loads(read.stdout)["reply"]["text"], ANSWER)
            self.assertEqual(self.invoke("read", p, "--result-sha256", result_sha,
                                         "--request-sha256", BAD_SHA).returncode, 2)
            self.assertEqual(self.run_job(p, port, request_sha).returncode, 2)
            self.assertEqual(len(calls), 5)

    def test_wrong_unapproved_request_shared_dir_or_job_fields_fail_before_network(self):
        with tempfile.TemporaryDirectory() as name, endpoint("warm") as (port, calls):
            p = Path(name)
            self.assertEqual(self.invoke("prepare", p, payload='{"model":"aura-test:q4","message":"hi"}').returncode, 2)
            sha = self.prepare(p)
            self.assertEqual(self.run_job(p, port, BAD_SHA).returncode, 2)
            p.chmod(0o755)
            self.assertEqual(self.run_job(p, port, sha).returncode, 2)
            p.chmod(0o700)
            target = p / "untouched"
            (p / "request.json").rename(target)
            (p / "request.json").symlink_to(target)
            fail = self.run_job(p, port, sha)
            self.assertEqual(fail.returncode, 2)
            self.assertNotIn("Gizli", fail.stdout + fail.stderr)
            self.assertEqual(calls, [])
            self.assertTrue(target.is_file())

    def test_two_processes_cannot_send_same_request(self):
        with tempfile.TemporaryDirectory() as name, endpoint("timeout") as (port, calls):
            p = Path(name)
            sha = self.prepare(p)
            with subprocess.Popen([sys.executable, "-B", str(SCRIPT), "run", "--directory", str(p),
                                   "--port", str(port), "--request-sha256", sha, "--model", TAG,
                                   "--model-sha256", DIGEST],
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE) as first:
                until = time.monotonic() + 4
                while not any(path == "/api/chat" for path, _ in calls) and time.monotonic() < until:
                    time.sleep(.025)
                self.assertIn("/api/chat", [path for path, _ in calls])
                competing = self.run_job(p, port, sha)
                self.assertEqual(competing.returncode, 2)
                self.assertIn("zaten çalışıyor", competing.stderr)
                first.communicate(timeout=6)
                self.assertEqual(first.returncode, 0)
            self.assertEqual(sum(path == "/api/chat" for path, _ in calls), 1)

    def test_worker_refusal_leaves_no_result_or_text(self):
        with tempfile.TemporaryDirectory() as name, endpoint("cpu") as (port, calls):
            p = Path(name)
            sha = self.prepare(p)
            result = self.run_job(p, port, sha)
            self.assertEqual(result.returncode, 2)
            self.assertEqual(result.stdout, "")
            self.assertNotIn("Gizli", result.stderr)
            self.assertFalse((p / "result.json").exists())
            self.assertEqual([path for path, _ in calls], ["/api/tags", "/api/ps"])


if __name__ == "__main__":
    unittest.main()
