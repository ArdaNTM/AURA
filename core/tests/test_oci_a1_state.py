"""Standard-library A1 backup entry-point acceptance with real SQLite files."""
from pathlib import Path
import sqlite3
import subprocess
import sys

CLI = Path(__file__).resolve().parents[1] / "deployment/oci/oci_a1_state.py"


def call(action, source, target):
    return subprocess.run(
        [sys.executable, str(CLI), action, str(source), str(target)],
        text=True, capture_output=True, check=False,
    )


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
