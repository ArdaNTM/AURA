"""Rehearse the two verified AURA packages locally without provisioning anything."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import selectors
import signal
import subprocess
import sys
import tarfile
import tempfile
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, ProxyHandler, build_opener
from zipfile import BadZipFile

import oci_a1_candidate as paired
import oci_a1_source_bundle as core
import oci_a1_verify_stage as stage

HERE = Path(__file__).resolve().parent
SCOPE = "local_linux_static_web_and_extracted_core_fixture_only"
PREVIEW_PREFIX = re.compile(rb"AURA .*http://127\.0\.0\.1:([1-9][0-9]{0,4})/\n")
FIXTURE = HERE.parents[1] / "tests" / "test_oci_a1_core_launch.py"


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _snapshot(directory: Path, private: Path, commit: str, expected: str) -> dict:
    report = paired._verify(directory, commit, expected)
    for name, limit, digest in (
        (paired.INDEX, paired.INDEX_LIMIT, expected),
        (paired.CORE, paired.ARCHIVE_LIMIT, report["core"]["archive_sha256"]),
        (paired.WEB, paired.ARCHIVE_LIMIT, report["web"]["archive_sha256"]),
    ):
        # Verify the exact bytes that will be opened/executed; never re-open
        # the caller's archive after allowing a path/hash check to pass.
        actual, payload = paired._read_regular(directory / name, limit, keep=True)
        if actual != digest:
            raise ValueError("Aday, özel prova kopyası oluşturulurken değişti.")
        (private / name).write_bytes(payload)
    return report


def _extract(source: Path, target: Path) -> None:
    target.mkdir(mode=0o700)
    members = []
    names = set()
    total = 0
    with tarfile.open(source, "r:gz") as archive:
        for entry in archive:
            total += entry.size
            if (len(members) >= core.MAX_PATHS + 2 or total > core.MAX_BYTES + 1024 * 1024
                    or entry.size < 0 or entry.name in names
                    or not core._safe_path(entry.name)
                    or not (entry.isfile() or entry.isdir() and entry.name == "test-data")
                    or getattr(entry, "sparse", None) is not None):
                raise ValueError("Core arşivinde beklenmeyen dosya veya boyut.")
            members.append(entry)
            names.add(entry.name)
        archive.extractall(target, members=members, filter="data")


def _isolated_env(work: Path) -> dict[str, str]:
    return {
        "PATH": os.defpath, "HOME": str(work), "TMPDIR": str(work),
        "LC_ALL": "C.UTF-8", "PYTHONDONTWRITEBYTECODE": "1",
        "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1",
    }


def _static_preview(archive: Path, work: Path) -> None:
    with subprocess.Popen(
        [sys.executable, "-B", str(HERE / "oci_a1_web_bundle.py"), "preview",
         "--bundle", str(archive), "--port", "0"],
        cwd=work, env=_isolated_env(work), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
    ) as process:
        try:
            assert process.stdout is not None
            with selectors.DefaultSelector() as selector:
                selector.register(process.stdout, selectors.EVENT_READ)
                if not selector.select(10):
                    raise ValueError("Statik önizleme başlamadı.")
            match = PREVIEW_PREFIX.fullmatch(process.stdout.readline(1024))
            if not match:
                raise ValueError("Statik önizleme doğrulanamadı.")
            root = f"http://127.0.0.1:{int(match[1])}"
            opener = build_opener(ProxyHandler({}), NoRedirect())
            with opener.open(root + "/", timeout=4) as response:
                if (response.status != 200 or response.headers.get("Cache-Control") != "no-store"
                        or b'lang="tr-TR"' not in response.read(64 * 1024)):
                    raise ValueError("Türkçe statik giriş sayfası doğrulanamadı.")
            try:
                with opener.open(root + "/api/assistant/respond", timeout=4):
                    raise ValueError("Statik pakette API bulunmamalı.")
            except HTTPError as exc:
                if exc.code != 404:
                    raise
        finally:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)


def run(directory: Path, commit: str, expected: str) -> dict:
    if sys.platform != "linux" or not FIXTURE.is_file():
        raise ValueError("Güvenilir kaynak ağacında Linux ve yerel Core test bağımlılıkları gerekli.")
    with tempfile.TemporaryDirectory(prefix="aura-a1-rehearse-") as root:
        work = Path(root)
        private = work / "packages"
        private.mkdir(mode=0o700)
        report = _snapshot(directory, private, commit, expected)
        extracted = work / "stage"
        _extract(private / paired.CORE, extracted)
        core_report = stage.verify(extracted, commit, report["core"]["bundle_manifest_sha256"])
        if core_report["release_digest"] != report["core"]["release_digest"]:
            raise ValueError("Core sürüm özeti eşleşmiyor.")
        _static_preview(private / paired.WEB, work)
        env = _isolated_env(work)
        env["PYTHONPATH"] = str(extracted / "core" / "src")
        # Use the same true Core entrypoint and synthetic local provider as
        # native ARM64 smoke. No third-party pytest plugins/checkout conftest.
        # Keep the fixture in its known layout to resolve the trusted probe.
        test_dir = work / "trusted" / "core" / "tests"
        test_dir.mkdir(parents=True)
        fixture = test_dir / FIXTURE.name
        fixture.write_bytes(FIXTURE.read_bytes())
        deployment = test_dir.parent / "deployment" / "oci"
        deployment.mkdir(parents=True)
        (deployment / "oci_core_probe.py").write_bytes((HERE / "oci_core_probe.py").read_bytes())
        with subprocess.Popen(
            [sys.executable, "-B", "-m", "pytest", "-q", "-p", "no:cacheprovider",
             str(fixture) + "::test_real_core_entrypoint_and_turkish_response_transport"],
            cwd=work, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            start_new_session=True,
        ) as process:
            try:
                status = process.wait(timeout=85)
            except (subprocess.TimeoutExpired, KeyboardInterrupt):
                os.killpg(process.pid, signal.SIGKILL)
                raise
        if status:
            raise ValueError("Core Türkçe prova testi geçmedi veya pytest/Core bağımlılıkları eksik.")
    return {
        "status": "passed", "scope": SCOPE, "commit": commit, "index_sha256": expected,
        "core_source_files": core_report["file_count"],
        "core": "authenticated_turkish_fixture_reply", "web": "turkish_home_api_disconnected",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Doğrulanmış AURA paket çiftini yerel Linux'ta prova et.")
    parser.add_argument("--directory", type=Path, required=True)
    parser.add_argument("--commit", required=True)
    parser.add_argument("--index-sha256", required=True)
    args = parser.parse_args()
    try:
        report = run(args.directory, args.commit, args.index_sha256)
    except (OSError, ValueError, RecursionError, tarfile.TarError, BadZipFile,
            subprocess.SubprocessError, stage.StageBlocked, KeyboardInterrupt):
        print(json.dumps({"status": "failed", "scope": SCOPE}))
        return 2
    print(json.dumps(report, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
