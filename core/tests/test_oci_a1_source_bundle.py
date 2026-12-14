"""User-entry-point tests for the OCI source archive (no installation)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import shutil
import stat
import socket
import ssl
import time
from urllib.request import HTTPSHandler, ProxyHandler, build_opener
import subprocess
import sys
import tarfile
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "core/deployment/oci/oci_a1_source_bundle.py"
OCI = "core/deployment/oci/"
ENTRY = "core/src/aura_core/__main__.py"
LOCK = "release-manifest.final.json"
METADATA = "AURA-OCI-BUNDLE.json"

SOURCES = {
    "core/pyproject.toml", "core/uv.lock", "scripts/aura_device_chat.py",
    "core/scripts/local_research_mcp.py", "core/scripts/aura_local_filesystem_mcp.py",
    "core/scripts/kokoro_tts_mcp.py",
    *(OCI + name for name in (
        "README.tr.md", "aura-a1-install.sh", "aura-core-a1.service",
        "core-a1.env.example", "oci_a1_host.py", "oci_a1_state.py",
        "oci_a1_verify_install.py", "oci_core_probe.py",
    )),
    ENTRY, "core/src/aura_core/application/feature_index.json",
}


PREVIEW = {"scripts/local_chat_demo/" + name for name in (
    "preview.py", "local_http.py", "preview.html", "demo.css", "demo.js",
)}


HTTPS_CHAT = {"scripts/https_chat/" + name for name in (
    "gateway.py", "index.html", "chat.js", "README.tr.md",
)}


@unittest.skipUnless(shutil.which("git"), "Git is needed for fixture commits")
class A1SourceBundleTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.repo = self.root / "fixture"
        self.repo.mkdir()
        self.git("init", "--quiet")
        self.git("config", "user.name", "AURA test fixture")
        self.git("config", "user.email", "test@example.invalid")
        for path in SOURCES:
            self.write(path, f"source fixture:{path}\n".encode())
        self.write("aura-ui/test.js", b"non-runtime locked input")
        self.write(".env", b"dummy unshippable file")
        self.write("models/example.gguf", b"example model fixture")
        self.write("data/state.json", b"example private state fixture")
        self.write("test-data/never-package.txt", b"unshippable fixture")
        self.write(OCI + "unexpected.py", b"non-allowlisted helper")
        self.files = SOURCES | {"aura-ui/test.js"}

    def git(self, *args):
        return subprocess.check_output(
            ["git", "-C", str(self.repo), *args], stderr=subprocess.PIPE, text=True,
        ).strip()

    def write(self, name, content):
        path = self.repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)

    def lock(self, files=None):
        paths = self.files if files is None else files
        entries = [
            {"path": path, "sha256": hashlib.sha256((self.repo / path).read_bytes()).hexdigest()}
            for path in sorted(paths, key=str.lower)
        ]
        identity = "".join(f"{e['path']}\t{e['sha256']}\n" for e in entries).encode("ascii")
        manifest = {
            "algorithm": "SHA-256", "files": entries, "file_count": len(entries),
            "release_digest": "sha256:" + hashlib.sha256(identity).hexdigest(),
        }
        self.write(LOCK, json.dumps(manifest).encode())
        return manifest

    def commit(self):
        self.git("add", "--all")
        self.git("commit", "--quiet", "-m", "Exact packaging fixture")
        return self.git("rev-parse", "HEAD")

    def pack(self, commit, file, expected=0):
        report = subprocess.run(
            [sys.executable, str(SCRIPT), "--repo", str(self.repo), "--commit", commit,
             "--output", str(file)],
            capture_output=True, text=True, timeout=15,
        )
        self.assertEqual(report.returncode, expected, report.stdout + report.stderr)
        return json.loads(report.stdout)

    def test_optional_paired_voice_ships_only_with_both_locked_sources(self):
        voice = {"core/src/aura_core/application/paired_device_voice.py", "core/scripts/piper_tts_mcp.py"}
        for path in voice:
            self.write(path, b"source fixture")
        self.lock(self.files | voice)
        commit = self.commit()
        output = self.root / "voice.tar.gz"
        self.pack(commit, output)
        with tarfile.open(output) as packed:
            self.assertTrue(voice.issubset(packed.getnames()))
        self.lock(self.files | {"core/src/aura_core/application/paired_device_voice.py"})
        rejected = subprocess.run(
            [sys.executable, str(SCRIPT), "--repo", str(self.repo), "--commit", self.commit(),
             "--output", str(self.root / "missing.tar.gz")],
            capture_output=True, text=True, timeout=15,
        )
        self.assertEqual(rejected.returncode, 1)
        self.assertFalse((self.root / "missing.tar.gz").exists())

    def test_exact_commit_reproduces_bytes_and_ships_only_verified_sources(self):
        manifest = self.lock()
        commit = self.commit()
        self.write(ENTRY, b"unstaged change must not ship")
        self.write("core/src/aura_core/untracked.py", b"untracked source must not ship")
        self.write(".env.local", b"untracked fixture must not ship")
        self.git("add", ".env.local")
        first = self.root / "one.tar.gz"
        second = self.root / "two.tar.gz"
        report = self.pack(commit, first)
        self.assertEqual(report, self.pack(commit, second))
        self.assertEqual(first.read_bytes(), second.read_bytes())
        self.assertEqual(report["archive_sha256"], hashlib.sha256(first.read_bytes()).hexdigest())
        self.assertEqual(report["release_digest"], manifest["release_digest"])
        self.assertEqual(report["file_count"], len(SOURCES))
        with tarfile.open(first, "r:gz") as archive:
            self.assertEqual(archive.getnames(), [METADATA, "test-data", *sorted(SOURCES)])
            self.assertTrue(archive.getmember("test-data").isdir())
            metadata = json.load(archive.extractfile(METADATA))
            self.assertEqual(metadata["commit"], commit)
            self.assertEqual(metadata["empty_runtime_directories"], ["test-data"])
            self.assertEqual(metadata["release_digest"], report["release_digest"])
            self.assertEqual(set(item["path"] for item in metadata["files"]), SOURCES)
            for identity in metadata["files"]:
                member = archive.getmember(identity["path"])
                self.assertTrue(member.isfile())
                self.assertEqual((member.uid, member.gid, member.mtime), (0, 0, 0))
                payload = archive.extractfile(member).read()
                self.assertEqual(hashlib.sha256(payload).hexdigest(), identity["sha256"])
            archive.extractall(self.root / "source", filter="data")
        self.assertEqual((self.root / "source" / ENTRY).read_bytes(), f"source fixture:{ENTRY}\n".encode())
        self.assertEqual(list((self.root / "source/test-data").iterdir()), [])

    def test_preview_group_is_exact_and_demo_entrypoints_are_never_shipped(self):
        for path in PREVIEW:
            self.write(path, b"local opt-in fixture")
        for path in ("serve.py", "index.html", "core_fixture.py", "test-secret.txt"):
            self.write("scripts/local_chat_demo/" + path, b"must not ship")
        self.lock(self.files | PREVIEW)
        output = self.root / "preview.tar.gz"
        report = self.pack(self.commit(), output)
        self.assertEqual(report["file_count"], len(SOURCES | PREVIEW))
        with tarfile.open(output, "r:gz") as archive:
            self.assertEqual(set(archive.getnames()), SOURCES | PREVIEW | {METADATA, "test-data"})

    def test_old_development_preview_rows_do_not_enter_historical_archives(self):
        for path in PREVIEW - {"scripts/local_chat_demo/local_http.py"}:
            self.write(path, b"old development asset")
        self.lock()
        output = self.root / "historical.tar.gz"
        report = self.pack(self.commit(), output)
        self.assertEqual(report["file_count"], len(SOURCES))
        with tarfile.open(output, "r:gz") as archive:
            self.assertFalse(PREVIEW.intersection(archive.getnames()))

    def test_locked_https_chat_is_all_or_none_and_unlocked_git_files_are_excluded(self):
        for name in HTTPS_CHAT:
            self.write(name, b"example gateway fixture")
        self.write("scripts/https_chat/private.key", b"unshippable fixture")
        self.lock()
        output = self.root / "legacy-gateway.tar.gz"
        report = self.pack(self.commit(), output)
        self.assertEqual(report["file_count"], len(SOURCES))
        self.lock(self.files | {"scripts/https_chat/gateway.py"})
        output = self.root / "partial-gateway.tar.gz"
        self.assertIn("dosya grubu eksik", self.pack(self.commit(), output, expected=1)["reason"])
        self.assertFalse(output.exists())
        self.lock(self.files | HTTPS_CHAT)
        output = self.root / "complete-gateway.tar.gz"
        self.pack(self.commit(), output)
        with tarfile.open(output, "r:gz") as archive:
            self.assertEqual(set(archive.getnames()), SOURCES | HTTPS_CHAT | {METADATA, "test-data"})

    @unittest.skipUnless(sys.platform == "linux", "stage verification is Linux-only")
    def test_locked_gpu_tool_group_is_exact_and_runs_isolated_help(self):
        gpu = {"scripts/local_gpu_exchange.py", "scripts/local_gpu_handoff.py", "scripts/local_gpu_worker.py"}
        for path in gpu:
            self.write(path, (ROOT / path).read_bytes())
        self.write("scripts/local_gpu_private.key", b"unshippable fixture")
        self.lock()
        legacy = self.root / "legacy-gpu.tar.gz"
        self.pack(self.commit(), legacy)
        with tarfile.open(legacy, "r:gz") as archive:
            self.assertFalse(gpu.intersection(archive.getnames()))
        self.lock(self.files | {"scripts/local_gpu_exchange.py"})
        partial = self.root / "partial-gpu.tar.gz"
        self.assertIn("dosya grubu eksik", self.pack(self.commit(), partial, expected=1)["reason"])
        self.assertFalse(partial.exists())
        self.lock(self.files | gpu)
        complete = self.root / "gpu.tar.gz"
        commit = self.commit()
        report = self.pack(commit, complete)
        stage = self.root / "gpu-stage"
        stage.mkdir(mode=0o700)
        with tarfile.open(complete, "r:gz") as archive:
            self.assertEqual(set(archive.getnames()), SOURCES | gpu | {METADATA, "test-data"})
            archive.extractall(stage, filter="data")
        self.assertEqual(self.verify_stage(stage, commit, report["bundle_manifest_sha256"])["file_count"],
                         len(SOURCES | gpu))
        help_run = subprocess.run([sys.executable, "-IB", str(stage / "scripts/local_gpu_exchange.py"), "--help"],
                                  capture_output=True, timeout=5)
        self.assertEqual(help_run.returncode, 0, help_run.stderr)
        # Keep the exact packaged CLI contract as the supported batch commands
        # are added; older one-off commands must remain present.
        self.assertIn(b"{prepare-batch,partition-batch,reconcile-partition,inventory-partition,plan-inventoried-placement,relocate-untouched-shard,preflight-batch-worker,batch-maintenance,pull-batch,inspect-batch,recover-batch-result,offer-batch,collect-batch,collect-partition-results,prepare-follow-up,prepare-partition-follow-up,offer,pull,inspect}", help_run.stdout)

    @unittest.skipUnless(sys.platform == "linux" and shutil.which("openssl"), "Needs Linux/openssl")
    def test_trusted_launcher_verifies_and_starts_extracted_loopback_https_gateway(self):
        for name in HTTPS_CHAT | {"scripts/aura_device_chat.py"}:
            self.write(name, (ROOT / name).read_bytes())
        self.lock(self.files | HTTPS_CHAT)
        commit = self.commit()
        output = self.root / "real-gateway.tar.gz"
        report = self.pack(commit, output)
        stage = self.root / "stage"
        stage.mkdir(mode=0o700)
        with tarfile.open(output, "r:gz") as archive:
            archive.extractall(stage, filter="data")
        cert, key = self.root / "tls.crt", self.root / "tls.key"
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
                        "-subj", "/CN=127.0.0.1", "-addext", "subjectAltName=IP:127.0.0.1",
                        "-out", str(cert), "-keyout", str(key)], check=True, capture_output=True)
        core, devices = self.root / "core-key", self.root / "devices.json"
        core.write_text("aura-chat-" + "x" * 43)
        devices.write_text('{"device_sha256":[]}')
        for file in (key, core, devices):
            file.chmod(0o600)
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        args = [sys.executable, "-B", str(SCRIPT.with_name("oci_a1_launch_local_https.py")),
                "--stage-dir", str(stage), "--commit", commit, "--cert", str(cert),
                "--tls-key", str(key), "--core-key-file", str(core), "--devices", str(devices),
                "--port", str(port), "--bundle-manifest-sha256"]
        self.assertEqual(subprocess.run(args + ["0" * 64], capture_output=True, timeout=5).returncode, 2)
        key.chmod(0o644)
        self.assertEqual(subprocess.run(args + [report["bundle_manifest_sha256"]], capture_output=True,
                                        timeout=5).returncode, 2)
        key.chmod(0o600)
        digest = report["bundle_manifest_sha256"]
        with subprocess.Popen(args + [digest], stdout=subprocess.PIPE, stderr=subprocess.PIPE) as runner:
            try:
                context = ssl.create_default_context(cafile=str(cert))
                opener = build_opener(ProxyHandler({}), HTTPSHandler(context=context))
                for _ in range(50):
                    if runner.poll() is not None:
                        self.fail(runner.communicate()[1].decode())
                    try:
                        with opener.open(f"https://127.0.0.1:{port}/", timeout=1) as page:
                            self.assertIn(b"AURA", page.read())
                        break
                    except OSError:
                        time.sleep(.05)
                else:
                    self.fail("Yerel HTTPS ağ geçidi hazır olmadı.")
            finally:
                runner.terminate()
                runner.wait(timeout=5)

    def test_partial_preview_group_cannot_build(self):
        path = "scripts/local_chat_demo/preview.py"
        self.write(path, b"partial")
        self.lock(self.files | {path})
        output = self.root / "partial.tar.gz"
        self.assertIn("dosya grubu eksik", self.pack(self.commit(), output, expected=1)["reason"])
        self.assertFalse(output.exists())

    def test_full_lock_payload_must_match_even_outside_packaged_paths(self):
        self.lock()
        self.write("aura-ui/test.js", b"drift in a lock entry not in the archive")
        output = self.root / "mismatch.tar.gz"
        report = self.pack(self.commit(), output, expected=1)
        self.assertIn("aura-ui/test.js", report["reason"])
        self.assertFalse(output.exists())

    def test_every_runtime_path_must_be_locked(self):
        self.lock(self.files - {ENTRY})
        output = self.root / "missing.tar.gz"
        self.assertIn("kilidinde", self.pack(self.commit(), output, expected=1)["reason"])
        self.assertFalse(output.exists())

    def test_aggregate_lock_digest_and_commit_must_be_pinned(self):
        manifest = self.lock()
        manifest["release_digest"] = "sha256:" + ("e" * 64)
        self.write(LOCK, json.dumps(manifest).encode())
        commit = self.commit()
        output = self.root / "blocked.tar.gz"
        self.assertIn("40", self.pack(commit[:12], output, expected=1)["reason"])
        self.assertIn("birleşik özeti", self.pack(commit, output, expected=1)["reason"])
        self.assertFalse(output.exists())

    def test_destinations_including_dangling_links_are_never_overwritten(self):
        self.lock()
        commit = self.commit()
        output = self.root / "existing.tar.gz"
        output.write_bytes(b"keep")
        self.assertIn("üzerine yazılmadı", self.pack(commit, output, expected=1)["reason"])
        self.assertEqual(output.read_bytes(), b"keep")
        if sys.platform != "win32":
            link = self.root / "dangling.tar.gz"
            link.symlink_to(self.root / "missing")
            self.assertIn("üzerine yazılmadı", self.pack(commit, link, expected=1)["reason"])
            self.assertTrue(link.is_symlink())
            self.assertFalse(link.exists())

    def test_private_asset_inside_runtime_directory_fails_closed(self):
        self.write("core/src/aura_core/cache/state.json", b"dummy state")
        self.lock(self.files | {"core/src/aura_core/cache/state.json"})
        output = self.root / "forbidden.tar.gz"
        self.assertIn("izin listesi", self.pack(self.commit(), output, expected=1)["reason"])
        self.assertFalse(output.exists())

    @unittest.skipIf(sys.platform == "win32", "fixture symlink requires POSIX")
    def test_locked_source_link_is_rejected(self):
        self.lock()
        path = self.repo / ENTRY
        path.unlink()
        path.symlink_to("elsewhere.py")
        output = self.root / "symlink.tar.gz"
        self.assertIn("normal kilitli dosya", self.pack(self.commit(), output, expected=1)["reason"])
        self.assertFalse(output.exists())

    @unittest.skipIf(sys.platform == "win32", "POSIX mode assertions")
    def test_output_is_private_and_retains_git_executable_bit(self):
        self.lock()
        installer = OCI + "aura-a1-install.sh"
        path = self.repo / installer
        path.chmod(0o755)
        output = self.root / "private.tar.gz"
        self.pack(self.commit(), output)
        self.assertEqual(stat.S_IMODE(output.stat().st_mode), 0o600)
        with tarfile.open(output, "r:gz") as archive:
            self.assertEqual(archive.getmember(installer).mode, 0o755)

    def extracted_fixture(self):
        self.lock()
        commit = self.commit()
        output = self.root / "stage.tar.gz"
        report = self.pack(commit, output)
        stage = self.root / "staging"
        stage.mkdir(mode=0o700)
        with tarfile.open(output, "r:gz") as archive:
            metadata = archive.extractfile(METADATA).read()
            self.assertEqual(report["bundle_manifest_sha256"], hashlib.sha256(metadata).hexdigest())
            archive.extractall(stage, filter="data")
        return stage, commit, report["bundle_manifest_sha256"]

    def verify_stage(self, stage, commit, digest, expected=0):
        script = SCRIPT.with_name("oci_a1_verify_stage.py")
        report = subprocess.run(
            [sys.executable, "-B", str(script), "--stage-dir", str(stage), "--commit", commit,
             "--bundle-manifest-sha256", digest],
            capture_output=True, text=True, timeout=15,
        )
        self.assertEqual(report.returncode, expected, report.stdout + report.stderr)
        return json.loads(report.stdout)

    @unittest.skipUnless(sys.platform == "linux", "stage verification is Linux-only")
    def test_verified_archive_can_be_staged_and_checked_without_writes(self):
        stage, commit, digest = self.extracted_fixture()
        before = {p.relative_to(stage): p.lstat().st_mtime_ns for p in stage.rglob("*")}
        verified = self.verify_stage(stage, commit, digest)
        self.assertEqual(verified["status"], "a1_source_stage_verified")
        self.assertEqual(verified["commit"], commit)
        self.assertEqual(verified["file_count"], len(SOURCES))
        self.assertGreater(verified["source_bytes"], 0)
        self.assertEqual(before, {p.relative_to(stage): p.lstat().st_mtime_ns for p in stage.rglob("*")})

    @unittest.skipUnless(sys.platform == "linux", "stage verification is Linux-only")
    def test_staged_file_mutation_missing_and_mode_change_are_blocked(self):
        stage, commit, digest = self.extracted_fixture()
        path = stage / ENTRY
        original = path.read_bytes()
        path.write_bytes(b"modified source")
        self.assertIn("özeti", self.verify_stage(stage, commit, digest, 1)["reason"])
        path.write_bytes(original)
        path.chmod(0o666)
        self.assertIn("kipi", self.verify_stage(stage, commit, digest, 1)["reason"])
        path.unlink()
        self.assertIn("eksik", self.verify_stage(stage, commit, digest, 1)["reason"])

    @unittest.skipUnless(sys.platform == "linux", "stage verification is Linux-only")
    def test_trusted_commit_and_manifest_pins_reject_modified_inventory(self):
        stage, commit, digest = self.extracted_fixture()
        self.assertIn("commit kimliği", self.verify_stage(stage, "0" * 40, digest, 1)["reason"])
        metadata = stage / METADATA
        manifest = json.loads(metadata.read_bytes())
        changed = stage / ENTRY
        changed.write_bytes(b"modified source")
        for record in manifest["files"]:
            if record["path"] == ENTRY:
                record["sha256"] = hashlib.sha256(changed.read_bytes()).hexdigest()
        metadata.write_text(json.dumps(manifest), encoding="utf-8")
        self.assertIn("güvenilen kayıt", self.verify_stage(stage, commit, digest, 1)["reason"])

    @unittest.skipUnless(sys.platform == "linux", "stage verification is Linux-only")
    def test_links_and_unexpected_provider_data_are_never_accepted(self):
        stage, commit, digest = self.extracted_fixture()
        path = stage / ENTRY
        outside = self.root / "outside.py"
        outside.write_bytes(path.read_bytes())
        path.unlink()
        path.symlink_to(outside)
        self.assertEqual(self.verify_stage(stage, commit, digest, 1)["status"], "blocked")
        path.unlink()
        import os
        os.link(outside, path)
        self.assertEqual(self.verify_stage(stage, commit, digest, 1)["status"], "blocked")
        path.unlink()
        path.write_bytes(outside.read_bytes())
        path.chmod(0o644)  # Match the bundle regardless of prior tests' process umask.
        unexpected = stage / "test-data" / "ignored.txt"
        unexpected.write_bytes(b"fixture")
        self.assertIn("paket dışı", self.verify_stage(stage, commit, digest, 1)["reason"])
        unexpected.unlink()
        link = self.root / "linked-stage"
        link.symlink_to(stage, target_is_directory=True)
        self.assertEqual(self.verify_stage(link, commit, digest, 1)["status"], "blocked")


if __name__ == "__main__":
    unittest.main()
