from __future__ import annotations

import hashlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tarfile

import pytest

DEPLOY = Path(__file__).resolve().parents[1] / "deployment" / "oci"
sys.path.insert(0, str(DEPLOY))
try:
    import oci_a1_candidate as paired
    import oci_a1_candidate_rehearse as rehearsal
finally:
    sys.path.remove(str(DEPLOY))


def test_bad_candidate_does_not_log_path_or_start_preview(tmp_path):
    bad = tmp_path / "private-path"
    bad.mkdir()
    with (bad / paired.INDEX).open("w") as stream:
        stream.write("private fixture text")
    result = subprocess.run(
        [sys.executable, "-B", str(DEPLOY / "oci_a1_candidate_rehearse.py"),
         "--directory", str(bad), "--commit", "a" * 40, "--index-sha256", "0" * 64],
        capture_output=True, text=True, timeout=5,
    )
    assert result.returncode == 2
    assert json.loads(result.stdout) == {"status": "failed", "scope": rehearsal.SCOPE}
    assert "private" not in result.stdout + result.stderr


@pytest.mark.parametrize("name, type_", [
    ("../escape", tarfile.REGTYPE),
    ("/escape", tarfile.REGTYPE),
    ("linked", tarfile.SYMTYPE),
    ("hardlinked", tarfile.LNKTYPE),
    ("other-directory", tarfile.DIRTYPE),
])
def test_extract_rejects_non_candidate_members(tmp_path, name, type_):
    tar = tmp_path / "archive.tar.gz"
    with tarfile.open(tar, "w:gz") as archive:
        entry = tarfile.TarInfo(name)
        entry.type = type_
        archive.addfile(entry, io.BytesIO())
    with pytest.raises(ValueError):
        rehearsal._extract(tar, tmp_path / "stage")
    assert not list((tmp_path / "stage").iterdir())


def test_read_back_happens_from_a_verified_private_snapshot(tmp_path, monkeypatch):
    raw = b"pinned file"
    expected = hashlib.sha256(raw).hexdigest()
    report = {"core": {"archive_sha256": expected}, "web": {"archive_sha256": expected}}
    monkeypatch.setattr(paired, "_verify", lambda *args: report)
    monkeypatch.setattr(paired, "_read_regular", lambda *_, **kw: ("0"*64, raw))
    with pytest.raises(ValueError, match="değişti"):
        rehearsal._snapshot(tmp_path, tmp_path, "a"*40, expected)
    assert not list(tmp_path.iterdir())
