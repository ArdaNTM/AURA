"""Standard-library A1 backup entry-point acceptance with real SQLite files."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import subprocess
import sys

CLI = Path(__file__).resolve().parents[1] / "deployment/oci/oci_a1_state.py"


def call(action, source, target=None, *options):
    argv = [sys.executable, str(CLI), action, str(source)]
    if target is not None:
        argv.append(str(target))
    return subprocess.run([*argv, *options], text=True, capture_output=True, check=False)


def test_backup_includes_committed_wal_and_ignores_non_database_files(tmp_path):
    state = tmp_path / "state"
    (state / ".aura").mkdir(parents=True)
    (state / ".env").write_text("SECRET=keep-private")
    dataset = state / ".aura" / "episodic-memory.sqlite3"
    with sqlite3.connect(dataset) as live:
        live.execute("PRAGMA journal_mode=WAL")
        live.execute("CREATE TABLE entry(text)")
        live.execute("INSERT INTO entry VALUES (?)", ("Türkçe",))
        live.commit()
        result = call("backup-sqlite", state, tmp_path / "backup")
        assert result.returncode == 0, result.stderr
        assert sorted((tmp_path / "backup").rglob("*")) == [
            tmp_path / "backup/.aura",
            tmp_path / "backup/.aura/episodic-memory.sqlite3",
        ]
        assert (tmp_path / "backup").stat().st_mode & 0o777 == 0o700
        assert (tmp_path / "backup/.aura/episodic-memory.sqlite3").stat().st_mode & 0o777 == 0o600
    result = call("restore-sqlite", tmp_path / "backup", tmp_path / "restored")
    assert result.returncode == 0, result.stderr
    with sqlite3.connect(tmp_path / "restored/.aura/episodic-memory.sqlite3") as restored:
        assert restored.execute("SELECT text FROM entry").fetchall() == [("Türkçe",)]


def test_restore_never_overwrites_or_restores_unexpected_files(tmp_path):
    backup = tmp_path / "backup"
    backup.mkdir()
    (backup / "unknown.sqlite3").write_bytes(b"not valid")
    assert call("restore-sqlite", backup, tmp_path / "new").returncode != 0
    existing = tmp_path / "existing"
    existing.mkdir()
    assert call("restore-sqlite", backup, existing).returncode != 0
    assert not list(existing.iterdir())
    assert not (tmp_path / "new").exists()


def test_symlink_and_corrupt_database_fail_without_partial_backup(tmp_path):
    state = tmp_path / "state"
    (state / "AURA").mkdir(parents=True)
    db = state / "AURA/tasks.sqlite3"
    db.symlink_to(tmp_path / "outside")
    dest = tmp_path / "backup"
    assert call("backup-sqlite", state, dest).returncode != 0
    assert not dest.exists()
    db.unlink()
    db.write_bytes(b"not sqlite database")
    assert call("backup-sqlite", state, dest).returncode != 0
    assert not dest.exists()


def test_sidecar_symlink_and_nested_target_rejected(tmp_path):
    state = tmp_path / "state"
    (state / "AURA").mkdir(parents=True)
    with sqlite3.connect(state / "AURA/tasks.sqlite3") as conn:
        conn.execute("CREATE TABLE task(id)")
    (state / "AURA/tasks.sqlite3-wal").symlink_to(tmp_path / "outside")
    assert call("backup-sqlite", state, tmp_path / "new").returncode != 0
    assert not (tmp_path / "new").exists()
    assert call("backup-sqlite", state, state / "new").returncode != 0
    assert not (state / "new").exists()


def test_restore_corrupt_allowlisted_database_rolls_back(tmp_path):
    backup = tmp_path / "backup"
    (backup / "AURA").mkdir(parents=True)
    good = backup / "AURA/approvals.sqlite3"
    with sqlite3.connect(good) as conn:
        conn.execute("CREATE TABLE approvals(id)")
    (backup / "AURA/tasks.sqlite3").write_bytes(b"corrupt")
    result = call("restore-sqlite", backup, tmp_path / "new")
    assert result.returncode != 0
    assert sorted(tmp_path.iterdir()) == [backup]


def test_restore_rehearsal_checks_closed_wal_snapshot_without_touching_original(tmp_path):
    if sys.platform == "win32":
        return
    scratch = tmp_path / "scratch"
    scratch.mkdir(mode=0o700)
    original_state = tmp_path / "live"
    (original_state / "AURA").mkdir(parents=True)
    live_path = original_state / "AURA/tasks.sqlite3"
    label = "fixture-private-value"
    with closing(sqlite3.connect(live_path)) as live:
        live.execute("PRAGMA journal_mode=WAL")
        live.executescript(
            "PRAGMA user_version=9; PRAGMA application_id=16;"
            "CREATE TABLE task (id PRIMARY KEY, message TEXT, attachment BLOB);"
            "CREATE INDEX task_message ON task(message);"
            "CREATE VIEW visible_task AS SELECT id FROM task;"
        )
        live.execute("INSERT INTO task VALUES (1, ?, ?)", (label, b"x" * 50_000))
        live.commit()
        assert live_path.with_name("tasks.sqlite3-wal").exists()
        assert call("backup-sqlite", original_state, tmp_path / "backup").returncode == 0
    backup = tmp_path / "backup"
    snapshot = backup / "AURA/tasks.sqlite3"
    original_bytes = snapshot.read_bytes()
    before = sorted(path.relative_to(backup) for path in backup.rglob("*"))
    result = call("rehearse-sqlite", backup, scratch)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == {
        "backup_bytes_unchanged": True, "copied_pages_match": True, "databases_checked": 1,
        "scope": "closed_backup_disposable_roundtrip_not_live_restore",
        "scratch_copy_removed": True, "status": "sqlite_restore_rehearsed",
    }
    assert label not in result.stdout + result.stderr and "CREATE" not in result.stdout + result.stderr
    assert snapshot.read_bytes() == original_bytes
    assert sorted(path.relative_to(backup) for path in backup.rglob("*")) == before
    assert not list(scratch.iterdir())


def test_restore_rehearsal_blocks_corruption_sidecars_and_unsafe_scratch(tmp_path):
    if sys.platform == "win32":
        return
    scratch = tmp_path / "scratch"
    scratch.mkdir(mode=0o700)
    backup = tmp_path / "backup"
    (backup / "AURA").mkdir(parents=True)
    database = backup / "AURA/tasks.sqlite3"
    database.write_bytes(b"corrupt")
    assert call("rehearse-sqlite", backup, scratch).returncode == 1
    assert not list(scratch.iterdir())
    database.unlink()
    with closing(sqlite3.connect(database)) as conn:
        conn.execute("CREATE TABLE task (id)")
    sidecar = database.with_name("tasks.sqlite3-wal")
    sidecar.write_bytes(b"not a closed snapshot")
    assert call("rehearse-sqlite", backup, scratch).returncode == 1
    assert sidecar.read_bytes() == b"not a closed snapshot"
    assert not list(scratch.iterdir())
    sidecar.unlink()
    scratch.chmod(0o755)
    assert call("rehearse-sqlite", backup, scratch).returncode == 1
    assert not list(scratch.iterdir())


def test_restore_rehearsal_rejects_virtual_tables_before_staging(tmp_path):
    if sys.platform == "win32":
        return
    scratch = tmp_path / "scratch"
    scratch.mkdir(mode=0o700)
    backup = tmp_path / "backup"
    (backup / "AURA").mkdir(parents=True)
    database = backup / "AURA/tasks.sqlite3"
    with closing(sqlite3.connect(database)) as conn:
        # Use a normal virtual table fixture when SQLite supplies FTS5; no
        # extension is loaded. Skip only this test on builds without FTS5.
        if not conn.execute("SELECT sqlite_compileoption_used('ENABLE_FTS5')").fetchone()[0]:
            return
        conn.execute("CREATE VIRTUAL TABLE documents USING fts5(title)")
    before = database.read_bytes()
    result = call("rehearse-sqlite", backup, scratch)
    assert result.returncode == 1 and "sıradan SQLite tabloları" in result.stderr
    assert "documents" not in result.stderr
    assert database.read_bytes() == before and not list(scratch.iterdir())


def test_restore_rehearsal_removes_copy_when_valid_sqlite_pages_differ(tmp_path):
    if sys.platform == "win32":
        return
    import importlib.util
    from unittest.mock import patch

    spec = importlib.util.spec_from_file_location("a1_state_rehearsal", CLI)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    scratch = tmp_path / "scratch"
    scratch.mkdir(mode=0o700)
    backup = tmp_path / "backup"
    (backup / "AURA").mkdir(parents=True)
    database = backup / "AURA/tasks.sqlite3"
    with closing(sqlite3.connect(database)) as conn:
        conn.execute("CREATE TABLE task (id PRIMARY KEY)")
        conn.execute("INSERT INTO task VALUES (1)")
        conn.commit()
    before = database.read_bytes()
    copy = module.copy_database

    def change_only_disposable_copy(source, destination, **options):
        copy(source, destination, **options)
        with closing(sqlite3.connect(destination)) as conn:
            conn.execute("UPDATE task SET id = 2")
            conn.commit()

    with patch.object(module, "copy_database", change_only_disposable_copy):
        try:
            module.rehearse(backup, scratch)
        except ValueError as exc:
            assert "sayfaları yedekle eşleşmedi" in str(exc)
        else:
            raise AssertionError("Mismatched copy passed the rehearsal")
    assert database.read_bytes() == before and not list(scratch.iterdir())


def test_pinned_snapshot_rejects_different_valid_sqlite_backup_without_writes(tmp_path):
    if sys.platform == "win32":
        return
    scratch = tmp_path / "scratch"
    scratch.mkdir(mode=0o700)
    original = tmp_path / "original"
    substitute = tmp_path / "substitute"
    for snapshot, value in ((original, "private-fixture-a"), (substitute, "private-fixture-b")):
        (snapshot / "AURA").mkdir(parents=True)
        with closing(sqlite3.connect(snapshot / "AURA/tasks.sqlite3")) as conn:
            conn.execute("CREATE TABLE task (label)")
            conn.execute("INSERT INTO task VALUES (?)", (value,))
            conn.commit()
    assert call("rehearse-sqlite", substitute, scratch).returncode == 0
    report = call("fingerprint-sqlite", original)
    assert report.returncode == 0, report.stderr
    fact = json.loads(report.stdout)
    assert set(fact) == {"status", "scope", "databases_checked", "snapshot_fingerprint"}
    assert fact["status"] == "sqlite_backup_fingerprinted"
    assert fact["databases_checked"] == 1
    assert "private-fixture" not in report.stdout + report.stderr
    receipt = fact["snapshot_fingerprint"]
    assert receipt.startswith("sha256:") and len(receipt) == 71
    assert json.loads(call("fingerprint-sqlite", original).stdout) == fact
    assert json.loads(call("fingerprint-sqlite", substitute).stdout)["snapshot_fingerprint"] != receipt
    pinned = call("rehearse-sqlite", original, scratch, "--expected-fingerprint", receipt)
    assert pinned.returncode == 0 and json.loads(pinned.stdout)["expected_fingerprint_matches"] is True
    assert receipt not in pinned.stdout
    blocked = call("rehearse-sqlite", substitute, scratch, "--expected-fingerprint", receipt)
    assert blocked.returncode == 1 and "güvenilen özetle eşleşmiyor" in blocked.stderr
    assert receipt not in blocked.stderr and not list(scratch.iterdir())
    refused_path = tmp_path / "refused"
    refused = call("restore-sqlite", substitute, refused_path, "--expected-fingerprint", receipt)
    assert refused.returncode == 1 and not refused_path.exists()
    destination = tmp_path / "restore-copy"
    copied = call("restore-sqlite", original, destination, "--expected-fingerprint", receipt)
    assert copied.returncode == 0, copied.stderr
    with closing(sqlite3.connect(destination / "AURA/tasks.sqlite3")) as conn:
        assert conn.execute("SELECT label FROM task").fetchall() == [("private-fixture-a",)]


def test_snapshot_fingerprint_binds_inventory_and_refuses_incomplete_sources(tmp_path):
    if sys.platform == "win32":
        return
    original = tmp_path / "original"
    (original / "AURA").mkdir(parents=True)
    data = original / "AURA/tasks.sqlite3"
    with closing(sqlite3.connect(data)) as conn:
        conn.execute("CREATE TABLE task (id)")
    expected = json.loads(call("fingerprint-sqlite", original).stdout)["snapshot_fingerprint"]
    moved = original / "AURA/workflows.sqlite3"
    data.rename(moved)
    renamed = json.loads(call("fingerprint-sqlite", original).stdout)["snapshot_fingerprint"]
    assert renamed != expected, "identical bytes under a different profile path are a different backup"
    extra = moved.with_name(moved.name + "-wal")
    extra.write_bytes(b"synthetic stale wal")
    bad = call("fingerprint-sqlite", original)
    assert bad.returncode == 1 and "snapshot_fingerprint" not in bad.stdout
    assert extra.read_bytes() == b"synthetic stale wal"
    extra.unlink()
    moved.write_bytes(b"corrupt")
    bad = call("fingerprint-sqlite", original)
    assert bad.returncode == 1 and not bad.stdout


def test_installer_help_syntax_and_unsupported_host():
    installer = CLI.with_name("aura-a1-install.sh")
    subprocess.run(["bash", "-n", str(installer)], check=True)
    for args, code in ((["--help"], 0), (["--unknown"], 2), (["--check"], 1)):
        result = subprocess.run(["bash", str(installer), *args], text=True, capture_output=True)
        assert result.returncode == code
    # The test checkout is not the fixed installation path. The probe never
    # creates accounts, services or files, even when the runner is ARM64.


def test_installer_stages_files_without_start_in_isolated_fixture(tmp_path):
    """Only platform and privilege checks are simulated, file creation is real."""
    import os

    original = CLI.with_name("aura-a1-install.sh")
    release = tmp_path / "opt/aura/JAS"
    deployment = release / "core/deployment/oci"
    deployment.mkdir(parents=True)
    (release / "core/.venv/bin").mkdir(parents=True)
    interpreter = release / "core/.venv/bin/python"
    interpreter.write_text("#!/bin/sh\nexit 0\n")
    interpreter.chmod(0o755)
    for name in ("core-a1.env.example", "aura-core-a1.service"):
        (deployment / name).write_bytes((CLI.parent / name).read_bytes())
    for directory in ("etc/systemd/system", "run/systemd/system", "var/lib", "bin"):
        (tmp_path / directory).mkdir(parents=True)

    def stub(name, lines):
        path = tmp_path / "bin" / name
        path.write_text("#!/bin/sh\n" + lines)
        path.chmod(0o755)

    stub("uname", '[ "$1" = -s ] && echo Linux || echo aarch64')
    stub("getent", """
case "$1" in
group) echo 'aura-core:x:997:' ;;
passwd) echo "aura-core:x:997:997::${FIXTURE}/var/lib/aura-core:/usr/sbin/nologin" ;;
esac
""")
    stub("systemctl", 'printf "%s\n" "$*" >>"${FIXTURE}/calls"')
    # Replace fixed production roots only within the scratch copy; verify
    # real permissions/Bash branches and leaving the service stopped.
    install = deployment / original.name
    install.write_text(
        original.read_text()
        .replace("PATH=/usr", f"PATH={tmp_path}/bin:/usr", 1)
        .replace("/opt", f"{tmp_path}/opt")
        .replace("/etc", f"{tmp_path}/etc")
        .replace("/var/lib", f"{tmp_path}/var/lib")
        .replace("/run/systemd", f"{tmp_path}/run/systemd")
        .replace("owner == 0", "owner == EUID")
        .replace(" == 0:750", ' == "${EUID}:750"')
        .replace("EUID == 0", f"EUID == {os.geteuid()}")
    )

    def run(option):
        return subprocess.run(
            ["bash", install, option], env={**os.environ, "FIXTURE": str(tmp_path)},
            text=True, capture_output=True,
        )

    preflight = run("--check")
    assert preflight.returncode == 0, preflight.stderr
    config = tmp_path / "etc/aura/core-a1.env"
    assert not config.exists()
    installed = run("--install")
    assert installed.returncode == 0, installed.stderr
    unit = tmp_path / "etc/systemd/system/aura-core-a1.service"
    assert unit.read_bytes() == (deployment / unit.name).read_bytes()
    assert unit.stat().st_mode & 0o777 == 0o644
    assert config.stat().st_mode & 0o777 == 0o600
    initial = config.read_text()
    assert len(initial.split("AURA_API_BEARER_TOKEN=")[1].strip()) == 64
    assert initial.split("AURA_API_BEARER_TOKEN=")[1].strip() not in installed.stdout
    assert (tmp_path / "calls").read_text() == "daemon-reload\n"
    assert run("--install").returncode != 0
    assert config.read_text() == initial


if __name__ == "__main__":
    from tempfile import TemporaryDirectory

    tests = [fn for name, fn in globals().copy().items() if name.startswith("test_")]
    for test in tests:
        with TemporaryDirectory() as context:
            if test.__code__.co_argcount:
                test(Path(context))
            else:
                test()
    print(f"{len(tests)} A1 CLI checks passed")
