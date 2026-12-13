"""Portable device records, with no transfer of the device credential registry."""
import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

TOOL = Path(__file__).resolve().parents[2] / "core/deployment/oci/oci_a1_device_state.py"
ACCOUNT_FILE = "a" * 64 + ".json"
SNIPPETS = '[{"id":"' + "b" * 32 + '","message":"Merhaba","answer":"Günaydın."}]\n'
TASKS = '[{"id":"' + "c" * 32 + '","title":"Çarşamba planı","completed":true}]'


@unittest.skipUnless(sys.platform == "linux", "The A1 operator tool requires Linux")
class DeviceState(unittest.TestCase):
    def command(self, *args):
        return subprocess.run([sys.executable, "-IB", str(TOOL), *map(str, args)],
                              capture_output=True, timeout=10)

    def test_roundtrip_busy_tamper_and_no_clobber(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td).resolve()
            saved, tasks = root / "saved", root / "task"
            saved.mkdir(mode=0o700)
            tasks.mkdir(mode=0o700)
            bodies = {"saved-chat": {ACCOUNT_FILE: SNIPPETS}, "tasks": {"tasks-" + ACCOUNT_FILE: TASKS}}
            for group, directory in [("saved-chat", saved), ("tasks", tasks)]:
                for name, raw in bodies[group].items():
                    path = directory / name
                    path.write_text(raw, encoding="utf-8")
                    path.chmod(0o600)
            backup, restored = root / "backup", root / "restored"
            base = ("backup", "--saved-chat-dir", saved, "--tasks-dir", tasks, "--target")
            busy = os.open(tasks, os.O_RDONLY | os.O_DIRECTORY)
            try:
                fcntl.flock(busy, fcntl.LOCK_EX | fcntl.LOCK_NB)
                self.assertEqual(self.command(*base, backup).returncode, 2)
                self.assertFalse(backup.exists())
            finally:
                os.close(busy)
            result = self.command(*base, backup)
            self.assertEqual(result.returncode, 0, result.stderr)
            manifest = json.loads(result.stdout)
            self.assertEqual(manifest["files"], 2)
            self.assertNotIn(ACCOUNT_FILE.encode(), result.stdout)
            self.assertNotIn("Çarşamba".encode(), result.stdout)
            self.assertEqual(self.command(*base, backup).returncode, 2)
            restore = ("restore", "--source", backup, "--target", restored, "--expected-fingerprint")
            self.assertEqual(self.command(*restore, "sha256:" + "0" * 64).returncode, 2)
            self.assertFalse(restored.exists())
            result = self.command(*restore, manifest["fingerprint"])
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(result.stdout)["fingerprint"], manifest["fingerprint"])
            self.assertEqual(self.command(*restore, manifest["fingerprint"]).returncode, 2)
            for root in (backup, restored):
                for group, records in bodies.items():
                    self.assertEqual((root / group).stat().st_mode & 0o777, 0o700)
                    for name, raw in records.items():
                        path = root / group / name
                        self.assertEqual(path.read_bytes(), raw.encode())
                        self.assertEqual(path.stat().st_mode & 0o777, 0o600)

    def test_reject_registry_files_symlink_and_invalid_schema(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td).resolve()
            source = root / "saved"
            source.mkdir(mode=0o700)
            output = root / "backup"
            raw = source / "devices.json"
            raw.write_text('{"private":"not a device record"}')
            raw.chmod(0o600)
            command = ("backup", "--saved-chat-dir", source, "--target", output)
            self.assertEqual(self.command(*command).returncode, 2)
            target = source / ACCOUNT_FILE
            target.symlink_to(raw)
            raw.rename(root / "devices.json")
            self.assertEqual(self.command(*command).returncode, 2)
            target.unlink()
            target.write_bytes(b'{"not":"records"}')
            target.chmod(0o600)
            self.assertEqual(self.command(*command).returncode, 2)
            self.assertFalse(output.exists())
