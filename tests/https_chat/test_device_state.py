"""Portable device records, with no transfer of the device credential registry."""
import fcntl
from hashlib import sha256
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

    def test_file_device_export_reads_only_chosen_account_and_publishes_sealed(self):
        try:
            import cryptography.hazmat.primitives.ciphers.aead  # noqa: F401
        except ImportError:
            self.skipTest("Encrypted device archives require cryptography")
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            tasks, clips, keys, output = (root / name for name in ("tasks", "clips", "keys", "backup"))
            for directory in (tasks, clips, keys, output):
                directory.mkdir(mode=0o700)
            other = clips / (sha256(b"other-account").hexdigest() + ".json")
            other.write_bytes(b"malformed unrelated account is not part of this migration")
            other.chmod(0o600)
            task = tasks / ("tasks-" + sha256(b"my-account").hexdigest() + ".json")
            task.write_text(TASKS, encoding="utf-8")
            task.chmod(0o600)
            key = keys / "device.key"
            key.write_bytes(os.urandom(32))
            key.chmod(0o600)
            archive = output / "device.auraenc"
            export = ["export-file-device-for-postgres", "--tasks-dir", tasks, "--saved-chat-dir", clips,
                      "--target", archive, "--encryption-key-file", key, "--account"]
            self.assertEqual(self.command(*export, "missing-account").returncode, 2)
            self.assertFalse(archive.exists())
            busy = os.open(tasks, os.O_RDONLY | os.O_DIRECTORY)
            try:
                fcntl.flock(busy, fcntl.LOCK_EX | fcntl.LOCK_NB)
                self.assertEqual(self.command(*export, "my-account").returncode, 2)
                self.assertFalse(archive.exists())
            finally:
                os.close(busy)
            proof = self.command(*export, "my-account")
            self.assertEqual(proof.returncode, 0, proof.stderr)
            manifest = json.loads(proof.stdout)
            self.assertEqual(manifest["groups"], {"tasks": 1, "clips": 0})
            self.assertEqual(archive.stat().st_mode & 0o777, 0o600)
            ciphertext = archive.read_bytes()
            self.assertNotIn(TASKS.encode(), ciphertext)
            self.assertNotIn("my-account".encode(), proof.stdout + proof.stderr)
            self.assertEqual(self.command(*export, "my-account").returncode, 2)
            self.assertEqual(archive.read_bytes(), ciphertext)
            self.assertEqual(task.read_text(encoding="utf-8"), TASKS)
            verified = self.command("verify-postgres-device", "--source", archive, "--expected-fingerprint",
                                    manifest["fingerprint"], "--encryption-key-file", key, "--account", "my-account")
            self.assertEqual(verified.returncode, 0, verified.stderr)
            rotated = output / "rotated.auraenc"
            rotate = ("rotate-postgres-device-key", "--source", archive, "--target", rotated, "--account", "my-account",
                      "--expected-fingerprint", manifest["fingerprint"], "--encryption-key-file", key,
                      "--new-encryption-key-file")
            self.assertEqual(self.command(*rotate, key).returncode, 2)
            wrong_location = output / "unsafe.key"
            wrong_location.write_bytes(os.urandom(32))
            wrong_location.chmod(0o600)
            self.assertEqual(self.command(*rotate, wrong_location).returncode, 2)
            next_key = keys / "next.key"
            next_key.write_bytes(os.urandom(32))
            next_key.chmod(0o600)
            blocked = list(rotate)
            blocked[blocked.index(manifest["fingerprint"])] = "sha256:" + "0" * 64
            self.assertEqual(self.command(*blocked, next_key).returncode, 2)
            self.assertFalse(rotated.exists())
            result = self.command(*rotate, next_key)
            self.assertEqual(result.returncode, 0, result.stderr)
            receipt = json.loads(result.stdout)
            self.assertEqual(receipt["status"], "backup_key_rotated_offline")
            self.assertEqual(receipt["groups"], manifest["groups"])
            self.assertEqual(archive.read_bytes(), ciphertext)
            self.assertNotEqual(rotated.read_bytes(), ciphertext)
            verify = ("verify-postgres-device", "--source", rotated, "--expected-fingerprint",
                      receipt["fingerprint"], "--account", "my-account", "--encryption-key-file")
            self.assertEqual(self.command(*verify, key).returncode, 2)
            self.assertEqual(self.command(*verify, next_key).returncode, 0)
            self.assertEqual(self.command(*rotate, next_key).returncode, 2)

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
