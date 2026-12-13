"""Static web artifact checks. Network use is restricted to fixture loopback."""

import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import urllib.error
import urllib.request
from zipfile import ZipFile

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "deployment/oci/oci_a1_web_bundle.py"
SPEC = importlib.util.spec_from_file_location("oci_a1_web_bundle", SCRIPT)
web = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(web)


@pytest.fixture
def files():
    return {
        "index.html": b'<html lang="tr-TR"><title>AURA</title></html>',
        "aura.webmanifest": b'{"name":"AURA"}',
        "app-icons/aura-192.png": b"synthetic-icon",
        "app-icons/aura-512.png": b"synthetic-icon",
        "assets/index-fixture.js": b"globalThis.fixture = true;",
    }


def test_deterministic_zip_and_no_clobber(tmp_path, files):
    first, second = tmp_path / "first.zip", tmp_path / "second.zip"
    meta = {"commit": "a" * 40, "node": "v24.fixture", "npm": "fixture",
            "package_lock_sha256": "b" * 64}
    before = web.write_bundle(first, files, meta)
    assert web.write_bundle(second, dict(reversed(list(files.items()))), meta) == before
    assert first.read_bytes() == second.read_bytes()
    assert web.read_bundle(first) == files
    with pytest.raises(FileExistsError):
        web.write_bundle(first, files, meta)
    assert first.read_bytes() == second.read_bytes()


def test_rejects_changed_file_in_structurally_valid_zip(tmp_path, files):
    accepted, modified = tmp_path / "accepted.zip", tmp_path / "modified.zip"
    web.write_bundle(accepted, files, {})
    with ZipFile(accepted) as src, ZipFile(modified, "w") as dst:
        for name in src.namelist():
            dst.writestr(web.zip_entry(name), b"changed" if name == "index.html" else src.read(name))
    with pytest.raises(ValueError, match="SHA-256"):
        web.read_bundle(modified)


@pytest.mark.parametrize("name", ["../outside.js", "/absolute.js", ".env.html", "api/fake.js",
                                  "ws/tasks.js", "_aura/local-hand-runtime/bootstrap.mjs",
                                  "public/.env", "assets/source.js.map", "assets/sub//path.js"])
def test_declines_non_static_artifact_names(name):
    assert not web.asset_name(name)


def test_build_environment_does_not_inherit_vite_or_owner_secret(tmp_path, monkeypatch):
    for key in ["VITE_API_BASE_URL", "AURA_API_BEARER_TOKEN", "NODE_OPTIONS", "NPM_TOKEN"]:
        monkeypatch.setenv(key, "secret-sentinel")
    result = web.clean_build_env(tmp_path, None, "1")
    assert result["HOME"] == str(tmp_path)
    assert result["SOURCE_DATE_EPOCH"] == "1"
    assert "secret-sentinel" not in result.values()


def test_real_preview_no_api_proxy_or_caching(tmp_path, files):
    path = tmp_path / "aura.zip"
    web.write_bundle(path, files, {})
    with subprocess.Popen([sys.executable, "-B", str(SCRIPT), "preview", "--bundle", str(path),
                           "--port", "0"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                          env={**os.environ, "PYTHONUNBUFFERED": "1"}) as server:
        try:
            origin = server.stdout.readline().strip().split()[-1].rstrip("/")
            assert origin.startswith("http://127.0.0.1:")
            client = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            with client.open(origin, timeout=3) as response:
                assert response.read() == files["index.html"]
                assert response.headers["Cache-Control"] == "no-store"
                assert "camera=()" in response.headers["Permissions-Policy"]
            with client.open(origin + "/aura.webmanifest", timeout=3) as response:
                assert response.headers.get_content_type() == "application/manifest+json"
            for endpoint in ["/api/assistant/respond", "/api/device/conversation", "/ws/tasks",
                             "/v1/anything", "/AURA-WEB-BUNDLE.json", "/assets/missing.js", "/%2e%2e/outside.js"]:
                with pytest.raises(urllib.error.HTTPError) as rejected:
                    client.open(origin + endpoint, timeout=3)
                assert rejected.value.code == 404
                assert not rejected.value.read()
            with pytest.raises(urllib.error.HTTPError) as denied:
                client.open(urllib.request.Request(origin, headers={"Host": "not-local.test"}), timeout=3)
            assert denied.value.code == 403
        finally:
            server.terminate()
            server.wait(timeout=5)
