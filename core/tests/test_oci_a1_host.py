"""Contract checks for the operator's read-only OCI Ampere A1 preflight."""

from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / "deployment" / "oci" / "oci_a1_host.py"
SPEC = importlib.util.spec_from_file_location("oci_a1_host", SCRIPT)
assert SPEC is not None and SPEC.loader is not None
PROBE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(PROBE)
GIB = PROBE.GIB


class TestHostReadiness(unittest.TestCase):
    def setUp(self):
        isolated = tempfile.TemporaryDirectory()
        self.addCleanup(isolated.cleanup)
        self.root = Path(isolated.name)
        self.proc = self.root / "proc"
        (self.proc / "self").mkdir(parents=True)
        self.cg = self.root / "cgroup"
        self.group = self.cg / "parent" / "session"
        self.group.mkdir(parents=True)
        (self.proc / "meminfo").write_text(
            "MemTotal: 11800000 kB\nMemAvailable: 6000000 kB\n", encoding="ascii"
        )
        self.membership = self.proc / "self" / "cgroup"
        self.membership.write_text("0::/parent/session\n", encoding="ascii")
        (self.cg / "cgroup.controllers").write_text("cpu memory\n", encoding="ascii")
        self.set_cgroup(self.group, "max 100000", "max")
        self.set_cgroup(self.group.parent, "max 100000", "max")

    @staticmethod
    def set_cgroup(group, cpu, memory, used=None):
        (group / "cpu.max").write_text(cpu + "\n", encoding="ascii")
        (group / "memory.max").write_text(str(memory) + "\n", encoding="ascii")
        if used is not None:
            (group / "memory.current").write_text(str(used) + "\n", encoding="ascii")

    def inspect(self, *, cpu=2, machine="aarch64", disk=None, **options):
        default_disk = [PROBE.Filesystem(1, 45 * GIB, False), PROBE.Filesystem(2, 41 * GIB, False)]
        with patch.object(PROBE, "_filesystem", side_effect=disk or default_disk):
            return PROBE.inspect(
                self.root, self.root, 15 * GIB, operating_system="Linux",
                machine=machine, logical_affinity=cpu, proc=self.proc, cgroup_mount=self.cg, **options,
            )

    def test_guest_ram_allows_firmware_overhead_for_twelve_gb_shape(self):
        result = self.inspect()
        self.assertEqual(result["status"], "host_profile_ready")
        self.assertEqual(result["effective_cpu_millicores"], 2000)
        self.assertIsNone(result["cgroup"]["memory_limit_bytes"])
        self.assertEqual(result["effective_ram_bytes"], 11800000 * 1024)
        self.assertEqual(result["blockers"], [])
        self.assertEqual(result["scope"], "current_linux_shell_not_oracle_or_systemd_acceptance")

    def test_ancestor_limits_are_enforced_and_parent_pressure_is_visible(self):
        self.set_cgroup(self.group, "400000 100000", 12 * GIB, GIB)
        self.set_cgroup(self.group.parent, "150000 100000", 8 * GIB, 7 * GIB)
        result = self.inspect(cpu=8)
        self.assertEqual(result["status"], "blocked")
        self.assertEqual(result["effective_cpu_millicores"], 1500)
        self.assertEqual(result["effective_ram_bytes"], 8 * GIB)
        self.assertEqual(result["current_ram_headroom_bytes"], GIB)
        self.assertCountEqual(result["blockers"], [
            "effective_cpu_below_profile", "effective_memory_below_profile",
        ])
        self.assertEqual(result["notices"], ["current_memory_headroom_low"])

    def test_affinity_can_be_more_restrictive_than_cgroup(self):
        self.set_cgroup(self.group, "200000 100000", "max")
        result = self.inspect(cpu=1)
        self.assertEqual(result["effective_cpu_millicores"], 1000)
        self.assertIn("effective_cpu_below_profile", result["blockers"])

    def test_unsupported_cgroup_or_invisible_membership_never_passes(self):
        for membership in ("1:memory:/parent\n", "0::/missing\n", "0::/../../outside\n"):
            with self.subTest(membership=membership):
                self.membership.write_text(membership, encoding="ascii")
                self.assertIn("cgroup_v2_unverified", self.inspect()["blockers"])

    def test_missing_current_counter_prevents_claiming_cgroup_verified(self):
        self.set_cgroup(self.group, "200000 100000", 12 * GIB)
        self.assertIn("cgroup_v2_unverified", self.inspect()["blockers"])

    def test_disk_checks_are_separate_and_missing_is_not_zero(self):
        result = self.inspect(disk=[PROBE.Filesystem(1, 14 * GIB, False), None])
        self.assertEqual(result["status"], "blocked")
        self.assertCountEqual(result["blockers"], [
            "release_filesystem_low_free", "state_filesystem_unverified",
        ])
        self.assertEqual(result["release_filesystem_free_bytes"], 14 * GIB)
        self.assertIsNone(result["state_filesystem_free_bytes"])

    def test_explicit_budgets_sum_only_on_shared_filesystem(self):
        for state_device, expected in ((1, "blocked"), (2, "host_profile_ready")):
            with self.subTest(state_device=state_device):
                result = self.inspect(
                    disk=[PROBE.Filesystem(1, 20 * GIB, False),
                          PROBE.Filesystem(state_device, 20 * GIB, False)],
                    disk_budgets=(12 * GIB, 10 * GIB),
                )
                self.assertEqual(result["status"], expected)
                self.assertEqual(result["release_and_state_share_filesystem"], state_device == 1)
                self.assertEqual(result["shared_minimum_free_bytes"], 22 * GIB if state_device == 1 else None)
                self.assertEqual(result["blockers"], ["shared_filesystem_low_free"] if state_device == 1 else [])

    def test_shared_budget_boundary_uses_lower_snapshot(self):
        for state_free, expected in ((22, "host_profile_ready"), (21, "blocked")):
            with self.subTest(state_free=state_free):
                result = self.inspect(
                    disk=[PROBE.Filesystem(1, 24 * GIB, False),
                          PROBE.Filesystem(1, state_free * GIB, False)],
                    disk_budgets=(12 * GIB, 10 * GIB),
                )
                self.assertEqual(result["status"], expected)

    def test_default_threshold_is_not_additive_on_shared_filesystem(self):
        result = self.inspect(disk=[PROBE.Filesystem(1, 16 * GIB, False)] * 2)
        self.assertEqual(result["status"], "host_profile_ready")
        self.assertIsNone(result["shared_minimum_free_bytes"])
        self.assertIn("release_and_state_share_filesystem", result["notices"])

    def test_required_separate_and_read_only_are_independent_blockers(self):
        result = self.inspect(
            disk=[PROBE.Filesystem(1, 45 * GIB, True), PROBE.Filesystem(1, 45 * GIB, False)],
            require_separate_state=True,
        )
        self.assertEqual(result["blockers"], [
            "release_filesystem_read_only", "state_filesystem_not_separate",
        ])

    def test_real_cli_recognizes_same_backing_filesystem(self):
        release = self.root / "private-release-name"
        state = self.root / "private-state-name"
        release.mkdir()
        state.mkdir()
        run = subprocess.run(
            [sys.executable, str(SCRIPT), "--release-dir", str(release),
             "--state-dir", str(state), "--release-budget-gib", "1",
             "--state-budget-gib", "1", "--require-separate-state-filesystem"],
            text=True, capture_output=True, timeout=5,
        )
        self.assertEqual(run.returncode, 1)
        if platform.system() == "Linux":
            result = json.loads(run.stdout)
            self.assertTrue(result["release_and_state_share_filesystem"])
            self.assertEqual(result["shared_minimum_free_bytes"], 2 * GIB)
            self.assertIn("state_filesystem_not_separate", result["blockers"])
        self.assertEqual(list(release.iterdir()) + list(state.iterdir()), [])
        self.assertNotIn(release.name, run.stdout + run.stderr)
        self.assertNotIn(state.name, run.stdout + run.stderr)

    def test_cli_rejects_ambiguous_budget_flags(self):
        for flags in (
            ["--release-budget-gib", "1"],
            ["--release-budget-gib", "1", "--state-budget-gib", "201"],
            ["--release-budget-gib", "1", "--state-budget-gib", "1", "--min-free-gib", "5"],
        ):
            with self.subTest(flags=flags):
                run = subprocess.run([sys.executable, str(SCRIPT), *flags],
                                     text=True, capture_output=True, timeout=5)
                self.assertEqual(run.returncode, 2)
                self.assertEqual(run.stdout, "")

    def test_unknown_cpu_affinity_is_blocker(self):
        result = self.inspect(cpu=None)
        self.assertIn("cpu_affinity_unverified", result["blockers"])

    def test_real_cli_missing_paths_fail_without_creating_them(self):
        missing = self.root / "owner-private-label"
        run = subprocess.run(
            [sys.executable, str(SCRIPT), "--release-dir", str(missing),
             "--state-dir", str(missing), "--min-free-gib", "1"],
            text=True, capture_output=True, timeout=5,
        )
        self.assertEqual(run.returncode, 1)
        self.assertFalse(missing.exists())
        self.assertNotIn(missing.name, run.stdout + run.stderr)
        result = json.loads(run.stdout)
        self.assertIn("release_filesystem_unverified", result["blockers"])
        if platform.machine().lower() not in {"aarch64", "arm64"}:
            self.assertIn("linux_arm64_required", result["blockers"])

    def test_shell_requires_exact_runtime_family_and_working_utf8_encodings(self):
        compatible = dict(implementation="cpython", version=(3, 13), bits=64,
                          filesystem_encoding="utf_8", input_encoding="UTF-8", output_encoding="UTF8")
        self.assertEqual(PROBE.inspect_shell(**compatible), [])
        for field, value, code in (
            ("implementation", "pypy", "shell_python_313_64_required"),
            ("version", (3, 14), "shell_python_313_64_required"),
            ("bits", 32, "shell_python_313_64_required"),
            ("filesystem_encoding", None, "shell_utf8_required"),
            ("input_encoding", "ascii", "shell_utf8_required"),
            ("output_encoding", "invalid-encoding", "shell_utf8_required"),
        ):
            with self.subTest(field=field):
                self.assertEqual(PROBE.inspect_shell(**{**compatible, field: value}), [code])

    def test_text_format_renders_every_code_and_scope(self):
        known = sorted(PROBE.ACTIONS)
        rendered = PROBE._text_report({"status": "blocked", "blockers": known, "notices": []})
        for code in known:
            self.assertIn(f"Engel [{code}]: ", rendered)
        self.assertIn("Oracle kurulumu veya systemd servisi doğrulanmadı", rendered)

    def test_cli_shell_gate_and_turkish_guidance_without_disclosing_paths(self):
        command = [sys.executable, "-B", str(SCRIPT), "--release-dir",
                   str(self.root / "private-operator-path"), "--state-dir", str(self.root),
                   "--min-free-gib", "1", "--check-shell"]
        env = dict(os.environ, LC_ALL="C", PYTHONUTF8="0", PYTHONCOERCECLOCALE="0",
                   PYTHONIOENCODING="ascii")
        result = subprocess.run(command, env=env, capture_output=True, timeout=5)
        self.assertEqual(result.returncode, 1)
        report = json.loads(result.stdout)
        self.assertFalse(report["shell_toolchain_ready"])
        self.assertIn("shell_utf8_required", report["blockers"])
        env.update(PYTHONUTF8="1", PYTHONIOENCODING="utf-8")
        result = subprocess.run(command + ["--format", "text"], env=env, capture_output=True, timeout=5)
        self.assertEqual(result.returncode, 1)
        text = result.stdout.decode("utf-8")
        self.assertIn("Engel [release_filesystem_unverified]: Sürüm dizinini", text)
        self.assertNotIn("private-operator-path", text)
        self.assertNotIn("shell_utf8_required", text)
        env.update(PYTHONUTF8="0", PYTHONIOENCODING="ascii")
        result = subprocess.run(command + ["--format", "text"], env=env, capture_output=True, timeout=5)
        self.assertEqual(result.returncode, 1)
        self.assertIn(b"shell_utf8_required", result.stdout)
        self.assertEqual(result.stderr, b"")
