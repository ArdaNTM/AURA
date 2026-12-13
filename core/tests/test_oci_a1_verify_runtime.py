"""Entry-point coverage for offline A1 venv dependency readiness."""

from __future__ import annotations

import json
from pathlib import Path
import platform
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "deployment/oci/oci_a1_verify_runtime.py"
PYPROJECT = """[project]
name = "aura-core"
version = "0.1.0"
requires-python = ">=3.13,<3.14"
dependencies = ["approved-lib>=2,<3"]
"""
LOCK = """version = 1
requires-python = "==3.13.*"

[[package]]
name = "aura-core"
version = "0.1.0"
source = { editable = "." }

[package.metadata]
requires-dist = [{ name = "approved-lib", specifier = ">=2,<3" }]

[[package]]
name = "approved-lib"
version = "2.3.4"
source = { registry = "https://pypi.org/simple" }

[[package]]
name = "uvicorn"
version = "0.1.2"
source = { registry = "https://pypi.org/simple" }

[[package]]
name = "optional-lib"
version = "1.0"
source = { registry = "https://pypi.org/simple" }
resolution-markers = ["sys_platform == 'darwin'"]

[[package]]
name = "optional-lib"
version = "2.0"
source = { registry = "https://pypi.org/simple" }
resolution-markers = ["sys_platform == 'win32'"]
"""


@unittest.skipUnless(sys.platform == "linux" and sys.version_info[:2] == (3, 13),
                     "A1 checks an actual Linux Python 3.13 venv")
class A1RuntimeTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.release = Path(temp.name) / "staged"
        self.core = self.release / "core"
        self.core.mkdir(parents=True)
        self.venv = self.core / ".venv"
        subprocess.run([sys.executable, "-I", "-B", "-m", "venv", "--without-pip", str(self.venv)],
                       capture_output=True, check=True, timeout=15)
        self.site = self.venv / "lib/python3.13/site-packages"
        self.python = self.venv / "bin/python"
        (self.core / "pyproject.toml").write_text(PYPROJECT, encoding="utf-8")
        (self.core / "uv.lock").write_text(LOCK, encoding="utf-8")
        self.editable = self.dist("aura-core", "0.1.0") / "direct_url.json"
        self.editable.write_text(json.dumps({"dir_info": {"editable": True}, "url": self.core.as_uri()}))
        self.dist("approved-lib", "2.3.4")
        self.dist("uvicorn", "0.1.2")

    def dist(self, name, version):
        target = self.site / (name.replace("-", "_") + "-" + version + ".dist-info")
        target.mkdir()
        (target / "METADATA").write_text(f"Metadata-Version: 2.4\nName: {name}\nVersion: {version}\n", encoding="utf-8")
        return target

    def scan(self, *, flags=("-I", "-S", "-B"), python=None):
        call = subprocess.run([str(python or self.python), *flags, str(SCRIPT),
                               "--release-dir", str(self.release)], text=True,
                              capture_output=True, timeout=10)
        return call.returncode, json.loads(call.stdout)

    def test_isolated_cli_checks_direct_and_entrypoint_deps_without_site_code(self):
        marker = self.release / "never-created"
        (self.site / "99-test.pth").write_text(
            f"import pathlib; pathlib.Path({str(marker)!r}).touch()\n", encoding="utf-8")
        status, report = self.scan()
        native = platform.machine().lower() in {"aarch64", "arm64"}
        self.assertEqual(status, 0 if native else 1)
        self.assertIs(report["native_linux_arm64"], native)
        self.assertTrue(report["dependency_metadata_matches"], report)
        self.assertEqual(report["checked_distribution_count"], 3)
        self.assertEqual(report["missing_distributions"], [])
        self.assertEqual(report["scope"], "required_dependency_metadata_only_not_import_or_install")
        self.assertFalse(marker.exists())

    def test_optional_platform_variants_do_not_mask_missing_runtime_dependency(self):
        missing = self.site / "uvicorn-0.1.2.dist-info"
        (missing / "METADATA").unlink()
        missing.rmdir()
        status, report = self.scan()
        self.assertEqual(status, 1)
        self.assertEqual(report["missing_distributions"], ["uvicorn"])
        self.assertFalse(report["dependency_metadata_matches"])

    def test_version_drift_and_foreign_editable_source_are_rejected(self):
        old = self.site / "approved_lib-2.3.4.dist-info"
        (old / "METADATA").unlink()
        old.rmdir()
        self.dist("approved-lib", "1.9.9")
        self.editable.write_text(json.dumps({"dir_info": {"editable": True}, "url": "file:///unrelated-source"}))
        status, report = self.scan()
        self.assertEqual(status, 1)
        self.assertEqual(report["version_mismatches"], ["approved-lib"])
        self.assertFalse(report["aura_editable_source_matches"])

    def test_project_and_lock_alignment_checked_before_report(self):
        (self.core / "pyproject.toml").write_text(PYPROJECT.replace(">=2,<3", ">=2.2,<3"))
        status, report = self.scan()
        self.assertEqual(status, 1)
        self.assertIn("doğrudan bağımlılıkları farklı", report["reason"])

    def test_wrong_python_and_missing_flags_fail(self):
        status, report = self.scan(python=sys.executable)
        self.assertEqual(status, 1)
        self.assertIn("core/.venv/bin/python", report["reason"])
        status, report = self.scan(flags=("-B",))
        self.assertEqual(status, 1)
        self.assertIn("-I -S -B", report["reason"])

    def test_site_sharing_is_rejected(self):
        config = self.venv / "pyvenv.cfg"
        raw = config.read_text(encoding="utf-8")
        config.write_text(raw.replace("include-system-site-packages = false",
                                      "include-system-site-packages = true"))
        status, report = self.scan()
        self.assertEqual(status, 1)
        self.assertIn("Sistem Python paketlerini", report["reason"])


if __name__ == "__main__":
    unittest.main()
