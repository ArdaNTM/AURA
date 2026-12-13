from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys

import pytest

DEPLOY = Path(__file__).resolve().parents[1] / "deployment" / "oci"
sys.path.insert(0, str(DEPLOY))
try:
    import oci_a1_candidate_rollout_rehearse as rollout
finally:
    sys.path.remove(str(DEPLOY))


@pytest.fixture
def releases(tmp_path, monkeypatch):
    pins = [
        rollout.Release(tmp_path / "input-one", "a" * 40, "1" * 64),
        rollout.Release(tmp_path / "input-two", "b" * 40, "2" * 64),
    ]
    snapshots = []
    calls = []

    def snapshot(directory, private, commit, expected):
        assert rollout.Release(directory, commit, expected) in pins
        assert private.stat().st_mode & 0o777 == 0o700
        snapshots.append(private)
        (private / "verified").write_text(commit, encoding="ascii")

    def probe(directory, commit, digest):
        assert (directory / "verified").read_text(encoding="ascii") == commit
        assert (directory.parent / "current").read_text(encoding="ascii").strip() == directory.name
        assert len(snapshots) == 2
        calls.append(directory.name)
        return {"status": "passed", "commit": commit, "index_sha256": digest}

    monkeypatch.setattr(rollout.rehearsal, "_snapshot", snapshot)
    monkeypatch.setattr(rollout.rehearsal, "run", probe)
    return pins, snapshots, calls


@pytest.mark.parametrize("simulated", [False, True])
def test_candidate_and_rollback_are_probed_from_private_selected_copies(releases, simulated):
    pins, snapshots, calls = releases
    report = rollout.run(*pins, simulate_health_failure=simulated)
    assert calls == ["baseline", "candidate", "baseline"]
    assert report["status"] == "passed"
    assert report["candidate_check"] == ("simulated_failure" if simulated else "passed")
    assert report["rollback_check"] == "passed"
    assert not any(path.exists() for path in snapshots)


def test_wrong_candidate_result_fails_and_rollback_is_verified(monkeypatch, releases):
    pins, snapshots, calls = releases
    original = rollout.rehearsal.run

    def wrong_result(directory, commit, digest):
        report = original(directory, commit, digest)
        if directory.name == "candidate":
            report["index_sha256"] = pins[0].index_sha256
        return report

    monkeypatch.setattr(rollout.rehearsal, "run", wrong_result)
    report = rollout.run(*pins)
    assert calls == ["baseline", "candidate", "baseline"]
    assert report["status"] == "candidate_failed_rolled_back"
    assert report["rollback_check"] == "passed"
    assert not any(path.exists() for path in snapshots)


def test_baseline_failure_prevents_candidate_probe(monkeypatch, releases):
    pins, snapshots, calls = releases

    def failed(*args):
        calls.append(args[0].name)
        raise ValueError("fixture failure")

    monkeypatch.setattr(rollout.rehearsal, "run", failed)
    with pytest.raises(ValueError):
        rollout.run(*pins)
    assert calls == ["baseline"]
    assert not any(path.exists() for path in snapshots)


def test_rollback_probe_failure_cannot_report_success(monkeypatch, releases):
    pins, snapshots, calls = releases
    original = rollout.rehearsal.run

    def failed(directory, commit, digest):
        report = original(directory, commit, digest)
        if len(calls) == 3:
            raise TimeoutError("fixture failure")
        return report

    monkeypatch.setattr(rollout.rehearsal, "run", failed)
    with pytest.raises(TimeoutError):
        rollout.run(*pins)
    assert calls == ["baseline", "candidate", "baseline"]
    assert not any(path.exists() for path in snapshots)


def test_bad_input_rejects_before_activation_and_does_not_log_path(tmp_path):
    result = subprocess.run(
        [sys.executable, "-B", str(DEPLOY / "oci_a1_candidate_rollout_rehearse.py"),
         "--baseline-directory", str(tmp_path / "private-baseline"),
         "--baseline-commit", "a" * 40, "--baseline-index-sha256", "0" * 64,
         "--candidate-directory", str(tmp_path / "private-candidate"),
         "--candidate-commit", "b" * 40, "--candidate-index-sha256", "1" * 64],
        capture_output=True, text=True, timeout=5,
    )
    assert result.returncode == 2
    assert json.loads(result.stdout) == {"status": "failed", "scope": rollout.SCOPE}
    assert "private-" not in result.stdout + result.stderr
