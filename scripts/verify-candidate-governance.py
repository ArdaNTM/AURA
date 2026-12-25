"""Read-only preflight for ordinary AURA candidate pull requests."""
from __future__ import annotations

import argparse
from fnmatch import fnmatchcase
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
FROZEN = (
    "docs/22_IMPLEMENTATION/AURA_FEATURE_TRACKER.json",
    "docs/22_IMPLEMENTATION/AURA_ACCEPTANCE_GROUPS.json",
    "docs/22_IMPLEMENTATION/AURA_CORE_PROVENANCE_RECONCILIATION.json",
    "release-manifest.f26.json",
    "core/src/aura_core/osworld/audit_broker_f27_*",
    "core/src/aura_core/osworld/audit_broker_ubuntu_transport.py",
    "core/scripts/aura_ubuntu_broker_*",
    "core/scripts/aura_docker_broker_service.py",
    "core/scripts/run_osworld_v2_live.py",
    "core/tests/test_audit_broker_f27_*",
    "core/tests/test_audit_broker_ubuntu_transport.py",
    "core/tests/test_osworld_secure_live.py",
    "scripts/*AuraF27*",
    "scripts/verify_f27_runtime_imports.py",
    "docs/aura-f27-operator-acceptance.md",
    ".github/workflows/aura-f27-offline.yml",
)


def frozen_changes(paths):
    return tuple(sorted({name for name in paths if any(fnmatchcase(name, pattern) for pattern in FROZEN)}))


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", required=True, help="Event-provided base commit SHA")
    args = parser.parse_args()
    if not re.fullmatch(r"[a-f0-9]{40}", args.base):
        parser.error("base must be a full Git commit SHA")
    def git(*args):
        return subprocess.check_output(["git", *args], cwd=ROOT, text=True)
    if git("status", "--porcelain", "--untracked-files=no").strip():
        raise SystemExit("FAIL: require a clean tracked candidate checkout")
    names = git("diff", "--name-only", "--no-renames", "-z", args.base + "...HEAD", "--").split("\0")
    denied = frozen_changes(names)
    if denied:
        raise SystemExit("FAIL: ordinary candidate includes frozen changes: " + ", ".join(denied))
    for audit in ("core/scripts/verify_final_lock.py", "scripts/audit_aura_117_completion.py"):
        subprocess.run([sys.executable, audit], cwd=ROOT, check=True)
    print("PASS: feature evidence and sealed F2.7 components unchanged; release contents verified")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
