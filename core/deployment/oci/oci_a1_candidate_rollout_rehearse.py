"""Rehearse release selection and rollback entirely in private local scratch."""
from __future__ import annotations

import argparse
from dataclasses import dataclass
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
from zipfile import BadZipFile

import oci_a1_candidate_rehearse as rehearsal
import oci_a1_verify_stage as stage

SCOPE = "local_disposable_release_selection_and_fixture_rollback_only"
FAILURES = (OSError, ValueError, RecursionError, tarfile.TarError, BadZipFile,
            subprocess.SubprocessError, stage.StageBlocked)


@dataclass(frozen=True)
class Release:
    directory: Path
    commit: str
    index_sha256: str


def _select(work: Path, slot: str) -> None:
    """Replace the entire selection marker so readers never see a partial write."""
    pending = work / "next"
    pending.write_text(slot + "\n", encoding="ascii")
    os.replace(pending, work / "current")


def _probe_selected(work: Path, releases: dict[str, Release], expected: str) -> None:
    marker = work / "current"
    with marker.open("rb") as stream:
        active = stream.read(16)
    if active != expected.encode("ascii") + b"\n":
        raise ValueError("Prova seçim işaretçisi beklenen sürümü göstermiyor.")
    release = releases[expected]
    result = rehearsal.run(release.directory, release.commit, release.index_sha256)
    if (result["status"] != "passed" or result["commit"] != release.commit
            or result["index_sha256"] != release.index_sha256):
        raise ValueError("Prova sonucu seçilen sürüme ait değil.")


def run(baseline: Release, candidate: Release, *, simulate_health_failure: bool = False) -> dict:
    if sys.platform != "linux" or baseline.commit == candidate.commit:
        raise ValueError("Linux ve iki farklı sürüm gerekli.")
    with tempfile.TemporaryDirectory(prefix="aura-a1-rollout-rehearse-") as root:
        work = Path(root)
        releases = {}
        # Authenticate both caller-supplied packages before selecting either.
        # All runtime checks then operate exclusively on the verified copy.
        for slot, release in (("baseline", baseline), ("candidate", candidate)):
            snapshot = work / slot
            snapshot.mkdir(mode=0o700)
            rehearsal._snapshot(release.directory, snapshot, release.commit, release.index_sha256)
            releases[slot] = Release(snapshot, release.commit, release.index_sha256)

        _select(work, "baseline")
        _probe_selected(work, releases, "baseline")

        _select(work, "candidate")
        candidate_status = "passed"
        try:
            _probe_selected(work, releases, "candidate")
            if simulate_health_failure:
                candidate_status = "simulated_failure"
        except FAILURES:
            candidate_status = "failed"
        finally:
            # Even a healthy candidate is rolled back here, to exercise both
            # transitions. This marker is never a live server or service.
            _select(work, "baseline")
            _probe_selected(work, releases, "baseline")

    return {
        "status": "passed" if candidate_status != "failed" else "candidate_failed_rolled_back",
        "scope": SCOPE,
        "baseline_commit": baseline.commit,
        "candidate_commit": candidate.commit,
        "candidate_check": candidate_status,
        "rollback_check": "passed",
        "final_selection": "baseline",
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="İki doğrulanmış AURA paketinin geçiş ve geri dönüş provasını yerel Linux'ta yap."
    )
    for slot in ("baseline", "candidate"):
        parser.add_argument(f"--{slot}-directory", type=Path, required=True)
        parser.add_argument(f"--{slot}-commit", required=True)
        parser.add_argument(f"--{slot}-index-sha256", required=True)
    parser.add_argument("--simulate-candidate-health-failure", action="store_true",
                        help="Aday çalışsa bile karar aşamasında bir sağlık hatasını canlandır.")
    args = parser.parse_args()
    try:
        report = run(
            Release(args.baseline_directory, args.baseline_commit, args.baseline_index_sha256),
            Release(args.candidate_directory, args.candidate_commit, args.candidate_index_sha256),
            simulate_health_failure=args.simulate_candidate_health_failure,
        )
    except (*FAILURES, KeyboardInterrupt):
        print(json.dumps({"status": "failed", "scope": SCOPE}))
        return 2
    print(json.dumps(report, sort_keys=True))
    return 3 if report["status"] == "candidate_failed_rolled_back" else 0


if __name__ == "__main__":
    sys.exit(main())
