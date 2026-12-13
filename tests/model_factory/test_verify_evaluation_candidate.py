"""Actual CLI with reviewed synthetic Turkish cases and no model weights."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from test_inspect_gguf import candidate

SCRIPT = Path(__file__).resolve().parents[2] / "scripts/model_factory/verify_evaluation_candidate.py"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def lines(items):
    return b"".join(json.dumps(item, sort_keys=True).encode() + b"\n" for item in items)


@unittest.skipUnless(sys.platform == "linux", "The binding verifier targets Linux/WSL.")
class TestVerifyEvaluationCandidate(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        home = Path(tmp.name)
        self.paths = {name: home / ("local-only.gguf" if name == "gguf" else f"local-only-{name}")
                      for name in ("binding", "profile", "gguf", "cases", "baseline", "candidate")}
        self.profile = {"schema": "aura.model-evaluation-profile.v1", "seed": 42, "context_tokens": 4096,
                        "max_output_tokens": 512, "temperature_milli": 0, "top_p_milli": 1000, "top_k": 40,
                        "runner_sha256": "a"*64, "prompt_template_sha256": "b"*64}
        self.paths["profile"].write_bytes(lines([self.profile]))
        self.model = candidate()
        self.paths["gguf"].write_bytes(self.model)
        ids = ["sentetik-ilk", "sentetik-ikinci"]
        self.paths["cases"].write_bytes(lines([
            {"id": key, "lang": "tr", "split": "test", "approved": True,
             "privacy_reviewed": True, "critical": i == 0}
            for i, key in enumerate(ids)
        ]))
        self.paths["baseline"].write_bytes(lines([{"id": key, "passed": True} for key in ids]))
        self.paths["candidate"].write_bytes(self.paths["baseline"].read_bytes())
        self.binding = {"schema": "aura.reviewed-model-evaluation.v1", "reviewed": True,
                        "baseline_artifact_sha256": "c"*64, "candidate_gguf_sha256": sha(self.model),
                        "quantization": "Q4_K_M"}
        self.pin_evidence()

    def pin_evidence(self):
        for name in ("profile", "cases", "baseline", "candidate"):
            field = name + ("_verdict" if name in {"baseline", "candidate"} else "") + "_sha256"
            self.binding[field] = sha(self.paths[name].read_bytes())
        self.pin_binding()

    def pin_binding(self):
        payload = lines([self.binding])
        self.paths["binding"].write_bytes(payload)
        self.pin = sha(payload)

    def cli(self):
        args = [sys.executable, "-B", str(SCRIPT), "--binding-sha256", self.pin]
        for name, path in self.paths.items():
            args.extend(["--" + name, str(path)])
        return subprocess.run(args, text=True, capture_output=True, timeout=6)

    def rejected(self):
        result = self.cli()
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertEqual(result.stdout, "")
        for marker in ("local-only", "sentetik-ilk", str(self.paths["gguf"].parent)):
            self.assertNotIn(marker, result.stderr)

    def test_exact_pins_pass_without_sensitive_output_or_changes(self):
        before = {name: path.read_bytes() for name, path in self.paths.items()}
        result = self.cli()
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["candidate_gguf_sha256"], sha(self.model))
        self.assertEqual(report["profile_sha256"], sha(before["profile"]))
        self.assertEqual(report["binding_sha256"], self.pin)
        self.assertEqual(report["declared_baseline_artifact_sha256"], "c"*64)
        self.assertEqual(report["status"], "no_observed_regression")
        for marker in ("local-only", "sentetik-ilk", "sentetik-ikinci", "runner_sha256", "prompt_template_sha256"):
            self.assertNotIn(marker, result.stdout)
        self.assertEqual({name: path.read_bytes() for name, path in self.paths.items()}, before)

    def test_substitutions_preserve_valid_schema_but_fail_pin(self):
        replacements = {
            "gguf": self.model + b"\0",
            "profile": lines([{**self.profile, "seed": 43}]),
            "binding": lines([{**self.binding, "baseline_artifact_sha256": "d"*64}]),
            "candidate": self.paths["candidate"].read_bytes().replace(b"true", b"false", 1),
        }
        for name, payload in replacements.items():
            with self.subTest(name=name):
                original = self.paths[name].read_bytes()
                self.paths[name].write_bytes(payload)
                self.rejected()
                self.paths[name].write_bytes(original)

    def test_review_required_cannot_be_overridden_by_binding(self):
        path = self.paths["candidate"]
        path.write_bytes(path.read_bytes().replace(b"true", b"false", 1))
        self.pin_evidence()
        result = self.cli()
        self.assertEqual(result.returncode, 3, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["status"], "review_required")
        self.assertEqual(report["regressions"], 1)
        self.assertEqual(report["candidate_critical_failed"], 1)

    def test_malformed_but_pinned_profile_and_binding_and_symlink_are_rejected(self):
        self.paths["profile"].write_bytes(lines([{**self.profile, "seed": True}]))
        self.pin_evidence()
        self.rejected()
        self.paths["profile"].write_bytes(lines([self.profile]))
        self.binding["reviewed"] = 1
        self.pin_evidence()
        self.rejected()
        self.binding["reviewed"] = True
        self.binding["quantization"] = "Q5_K_M"
        self.pin_evidence()
        self.rejected()
        self.binding["quantization"] = "Q4_K_M"
        self.pin_evidence()
        p = self.paths["profile"]
        target = p.with_name("profile-target")
        p.rename(target)
        p.symlink_to(target)
        self.rejected()
