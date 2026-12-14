"""Read-only comparison of the staged and installed OCI A1 systemd service."""
from __future__ import annotations

import argparse
import hashlib
import hmac
import json
from pathlib import Path
import stat
import subprocess
from collections.abc import Callable

UNIT = "aura-core-a1.service"
STAGED_UNIT = Path(__file__).absolute().with_name(UNIT)
INSTALLED_UNIT = Path("/etc/systemd/system") / UNIT
CONFIG = Path("/etc/aura/core-a1.env")
SYSTEMCTL = "/usr/bin/systemctl"
MAX_UNIT_BYTES = 64 * 1024
EXPECTED = {
    "LoadState": "loaded",
    "NeedDaemonReload": "no",
    "DropInPaths": "",
    "User": "aura-core",
    "Group": "aura-core",
    "WorkingDirectory": "/var/lib/aura-core",
    "StateDirectory": "aura-core",
    "StateDirectoryMode": "0700",
    "RuntimeDirectory": "aura-core",
    "RuntimeDirectoryMode": "0700",
    "UMask": "0077",
    "NoNewPrivileges": "yes",
    "PrivateTmp": "yes",
    "ProtectHome": "yes",
    "ProtectSystem": "strict",
    "MemoryAccounting": "yes",
    "MemoryHigh": str(6 * 1024**3),
    "MemoryMax": str(8 * 1024**3),
}


def _protected(path: Path, *, directory: bool, mode: int | None = None) -> bool:
    """Check original directory entries, not resolved links."""
    try:
        for component in (*reversed(path.parents), path):
            info = component.lstat()
            is_dir = component != path or directory
            if (info.st_uid != 0 or info.st_mode & 0o022
                    or not (stat.S_ISDIR(info.st_mode) if is_dir else stat.S_ISREG(info.st_mode))):
                return False
        return mode is None or stat.S_IMODE(info.st_mode) == mode
    except OSError:
        return False


def _digest(path: Path) -> bytes:
    with path.open("rb") as stream:
        raw = stream.read(MAX_UNIT_BYTES + 1)
    if not raw or len(raw) > MAX_UNIT_BYTES:
        raise ValueError("invalid unit size")
    return hashlib.sha256(raw).digest()


def _manager(command: list[str]) -> str:
    completed = subprocess.run(
        command, stdin=subprocess.DEVNULL, capture_output=True, timeout=5,
        env={"LANG": "C", "LC_ALL": "C", "PATH": "/usr/sbin:/usr/bin:/sbin:/bin"},
        text=True, encoding="utf-8", check=True,
    )
    if len(completed.stdout) > MAX_UNIT_BYTES:
        raise ValueError("invalid manager response")
    return completed.stdout


def _loaded_properties(run: Callable[[list[str]], str], names: set[str]) -> dict[str, str]:
    output = run([SYSTEMCTL, "--system", "--no-pager", "--no-ask-password", "show", "--all",
                  *(f"--property={name}" for name in sorted(names)), UNIT])
    result = {}
    for line in output.splitlines():
        key, sep, value = line.partition("=")
        if sep != "=" or key not in names or key in result:
            raise ValueError("invalid manager property")
        result[key] = value
    if set(result) != names:
        raise ValueError("incomplete manager response")
    return result


def verify(
    staged: Path = STAGED_UNIT,
    installed: Path = INSTALLED_UNIT,
    config: Path = CONFIG,
    *, run: Callable[[list[str]], str] = _manager,
) -> dict[str, object]:
    blockers: list[str] = []
    if not _protected(staged, directory=False):
        blockers.append("staged_unit_unverified")
    if not _protected(installed, directory=False, mode=0o644):
        blockers.append("installed_unit_unverified")
    # Inspect only metadata: do not open, hash, print, or parse this file.
    if not (_protected(config.parent, directory=True, mode=0o750)
            and _protected(config, directory=False, mode=0o600)):
        blockers.append("private_configuration_unverified")
    if not blockers:
        try:
            if not hmac.compare_digest(_digest(staged), _digest(installed)):
                blockers.append("installed_unit_differs")
        except (OSError, ValueError):
            blockers.append("unit_digest_unverified")
    if not blockers:
        expected = {**EXPECTED, "FragmentPath": str(installed)}
        try:
            current = _loaded_properties(run, set(expected))
        except (OSError, ValueError, subprocess.SubprocessError):
            blockers.append("systemd_properties_unverified")
        else:
            blockers.extend(f"systemd:{key}" for key, value in expected.items() if current[key] != value)
    return {
        "status": "blocked" if blockers else "installation_verified",
        "scope": "installed_files_and_loaded_unit_not_live_service",
        "blockers": blockers,
    }


def main() -> int:
    argparse.ArgumentParser(
        description="AURA A1 kurulu servis dosyasını ve systemd ayarlarını salt okunur doğrula"
    ).parse_args()
    report = verify()
    print(json.dumps(report, sort_keys=True))
    return 0 if report["status"] == "installation_verified" else 1


if __name__ == "__main__":
    raise SystemExit(main())
