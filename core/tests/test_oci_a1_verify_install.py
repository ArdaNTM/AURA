"""Read-only installed unit verification with a fixed systemd property fixture."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / "deployment" / "oci" / "oci_a1_verify_install.py"
SPEC = importlib.util.spec_from_file_location("oci_a1_verify_install", SCRIPT)
assert SPEC is not None and SPEC.loader is not None
PROBE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(PROBE)


class InstallVerificationTests(unittest.TestCase):
    def setUp(self):
        isolated = tempfile.TemporaryDirectory()
        self.addCleanup(isolated.cleanup)
        root = Path(isolated.name)
        self.staged = root / "staged.service"
        self.installed = root / "installed.service"
        config_dir = root / "private"
        config_dir.mkdir()
        self.config = config_dir / "core-a1.env"
        self.secret = "TEST_OWNER_TOKEN_PRIVATE_00000"
        self.config.write_text(self.secret, encoding="utf-8")
        self.staged.write_text("[Service]\nUser=aura-core\n", encoding="utf-8")
        self.installed.write_bytes(self.staged.read_bytes())
        self.properties = {**PROBE.EXPECTED, "FragmentPath": str(self.installed)}
        self.commands = []

    def fixture(self, command):
        self.commands.append(command)
        return "".join(f"{key}={value}\n" for key, value in self.properties.items()
                       if value or "--all" in command)

    def verify(self, run=None):
        with patch.object(PROBE, "_protected", return_value=True):
            return PROBE.verify(self.staged, self.installed, self.config, run=run or self.fixture)

    def test_exact_installed_content_and_loaded_sandbox_pass_without_opening_config(self):
        opened = []
        open_file = Path.open

        def record(path, *args, **kwargs):
            opened.append(path)
            return open_file(path, *args, **kwargs)

        with patch.object(Path, "open", record):
            result = self.verify()
        self.assertEqual(opened, [self.staged, self.installed])
        self.assertEqual(result["status"], "installation_verified")
        self.assertEqual(result["scope"], "installed_files_and_loaded_unit_not_live_service")
        self.assertEqual(result["blockers"], [])
        self.assertEqual(len(self.commands), 1)
        self.assertEqual(self.commands[0][:6], [
            "/usr/bin/systemctl", "--system", "--no-pager", "--no-ask-password", "show", "--all",
        ])
        self.assertNotIn("--property=Environment", self.commands[0])
        self.assertNotIn("--property=ExecStart", self.commands[0])

    def test_modified_unit_is_rejected_without_querying_manager(self):
        self.installed.write_text("[Service]\nUser=root\n", encoding="utf-8")
        result = self.verify()
        self.assertEqual(result["blockers"], ["installed_unit_differs"])
        self.assertEqual(self.commands, [])

    def test_loaded_limits_and_override_paths_are_checked_without_echoing_them(self):
        self.properties.update(MemoryMax="infinity", NeedDaemonReload="yes")
        self.properties["DropInPaths"] = "/etc/systemd/system/" + self.secret
        result = self.verify()
        self.assertCountEqual(result["blockers"], [
            "systemd:MemoryMax", "systemd:NeedDaemonReload", "systemd:DropInPaths",
        ])
        self.assertNotIn(self.secret, json.dumps(result))

    def test_incomplete_or_duplicate_manager_data_fails_closed(self):
        for reply in ("LoadState=loaded\n", "LoadState=loaded\nLoadState=loaded\n",
                      "Environment=TEST_OWNER_TOKEN_PRIVATE_00000\n"):
            with self.subTest(reply=reply):
                result = self.verify(lambda _command: reply)
                self.assertEqual(result["blockers"], ["systemd_properties_unverified"])
                self.assertNotIn(self.secret, json.dumps(result))

    def test_manager_timeout_becomes_generic_blocker(self):
        def slow(_command):
            raise subprocess.TimeoutExpired("synthetic systemctl", timeout=5, stderr=self.secret)
        result = self.verify(slow)
        self.assertEqual(result["blockers"], ["systemd_properties_unverified"])
        self.assertNotIn(self.secret, json.dumps(result))

    def test_lstat_rejects_symbolic_links_writable_ancestors_and_public_config(self):
        base = Path("/fixture")
        target = base / "config"
        for owner, parent_mode, file_mode, expected in (
            (0, stat.S_IFDIR | 0o750, stat.S_IFREG | 0o600, True),
            (0, stat.S_IFDIR | 0o770, stat.S_IFREG | 0o600, False),
            (0, stat.S_IFLNK | 0o777, stat.S_IFREG | 0o600, False),
            (0, stat.S_IFDIR | 0o750, stat.S_IFLNK | 0o600, False),
            (0, stat.S_IFDIR | 0o750, stat.S_IFREG | 0o640, False),
            (123, stat.S_IFDIR | 0o750, stat.S_IFREG | 0o600, False),
        ):
            with self.subTest(parent_mode=parent_mode, file_mode=file_mode, owner=owner):
                modes = {Path("/"): stat.S_IFDIR | 0o755, base: parent_mode, target: file_mode}

                def metadata(path):
                    return SimpleNamespace(st_uid=owner if path == target else 0, st_mode=modes[path])

                with patch.object(Path, "lstat", metadata):
                    self.assertIs(PROBE._protected(target, directory=False, mode=0o600), expected)

    def test_cli_executes_read_only_and_returns_machine_readable_blocker_before_install(self):
        if PROBE.INSTALLED_UNIT.exists():
            self.skipTest("An operator installation is present; do not make test assumptions about it.")
        run = subprocess.run([sys.executable, str(SCRIPT)], text=True, capture_output=True, timeout=8)
        self.assertEqual(run.returncode, 1)
        result = json.loads(run.stdout)
        self.assertEqual(result["status"], "blocked")
        self.assertIn("installed_unit_unverified", result["blockers"])
        self.assertFalse(PROBE.INSTALLED_UNIT.exists())
