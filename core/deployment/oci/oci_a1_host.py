"""Read-only resource check before staging the AURA Ampere A1 profile."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path, PurePosixPath
import platform
import shutil

GIB = 1024**3
MIN_CPU_MILLICORES = 2000
MIN_TOTAL_RAM = 10 * GIB
MIN_IDLE_HEADROOM = 2 * GIB
_MAX_SYSTEM_FILE = 64 * 1024


def _read(path: Path) -> str:
    with path.open(encoding="ascii") as stream:
        data = stream.read(_MAX_SYSTEM_FILE + 1)
    if len(data) > _MAX_SYSTEM_FILE:
        raise ValueError("system file too large")
    return data


def _meminfo(path: Path) -> tuple[int, int]:
    values: dict[str, int] = {}
    for line in _read(path).splitlines():
        key, _, content = line.partition(":")
        if key in {"MemTotal", "MemAvailable"}:
            amount, unit = content.split()
            if unit != "kB" or int(amount) < 0:
                raise ValueError("invalid proc memory")
            values[key] = int(amount) * 1024
    total, available = values["MemTotal"], values["MemAvailable"]
    if not 0 <= available <= total:
        raise ValueError("invalid proc memory")
    return total, available


def _limit(path: Path, *, cpu: bool = False) -> int | None:
    raw = _read(path).split()
    if cpu:
        quota, period = raw
        period = int(period)
        if period <= 0:
            raise ValueError("invalid cgroup period")
        return None if quota == "max" else _nonnegative(quota) * 1000 // period
    (value,) = raw
    return None if value == "max" else _nonnegative(value)


def _nonnegative(value: str) -> int:
    result = int(value)
    if result < 0:
        raise ValueError("invalid cgroup counter")
    return result


def _read_optional_limit(path: Path, *, cpu: bool = False) -> int | None:
    try:
        return _limit(path, cpu=cpu)
    except FileNotFoundError:
        # The controller can be disabled at this layer. Ancestors are still checked.
        return None


def _cgroup_limits(proc: Path, mount: Path) -> dict[str, int | None]:
    lines = _read(proc / "self" / "cgroup").splitlines()
    if len(lines) != 1 or not lines[0].startswith("0::"):
        raise ValueError("expected unified cgroup v2")
    membership = PurePosixPath(lines[0][3:])
    if membership.root != "/" or ".." in membership.parts:
        raise ValueError("invalid cgroup membership")
    if not (mount / "cgroup.controllers").is_file():
        raise ValueError("cgroup v2 mount not found")
    group = mount.joinpath(*membership.parts[1:])
    if not group.is_dir():
        raise ValueError("cgroup membership not visible")
    cpu_limits: list[int] = []
    memory_limits: list[int] = []
    memory_headroom: list[int] = []
    while True:
        cpu_limit = _read_optional_limit(group / "cpu.max", cpu=True)
        if cpu_limit is not None:
            cpu_limits.append(cpu_limit)
        memory_limit = _read_optional_limit(group / "memory.max")
        if memory_limit is not None:
            memory_limits.append(memory_limit)
            used = _nonnegative(_read(group / "memory.current").strip())
            memory_headroom.append(max(0, memory_limit - used))
        if group == mount:
            break
        group = group.parent
    return {
        "cpu_quota_millicores": min(cpu_limits, default=None),
        "memory_limit_bytes": min(memory_limits, default=None),
        "memory_headroom_bytes": min(memory_headroom, default=None),
    }


def _min_defined(*values: int | None) -> int | None:
    defined = [value for value in values if value is not None]
    return min(defined, default=None)


def _disk_free(path: Path) -> int | None:
    try:
        return shutil.disk_usage(path).free if path.is_dir() else None
    except OSError:
        return None


def inspect(
    release_dir: Path,
    state_dir: Path,
    minimum_disk: int,
    *,
    operating_system: str,
    machine: str,
    logical_affinity: int | None,
    proc: Path = Path("/proc"),
    cgroup_mount: Path = Path("/sys/fs/cgroup"),
) -> dict[str, object]:
    blockers: list[str] = []
    notices: list[str] = []
    if operating_system != "Linux" or machine.lower() not in {"aarch64", "arm64"}:
        blockers.append("linux_arm64_required")
    try:
        host_total, host_available = _meminfo(proc / "meminfo")
    except (OSError, KeyError, ValueError):
        host_total = host_available = None
        blockers.append("host_memory_unverified")
    try:
        limits = _cgroup_limits(proc, cgroup_mount)
    except (OSError, ValueError):
        limits = dict.fromkeys(("cpu_quota_millicores", "memory_limit_bytes", "memory_headroom_bytes"))
        blockers.append("cgroup_v2_unverified")
    if logical_affinity is None or logical_affinity <= 0:
        blockers.append("cpu_affinity_unverified")
        affinity_millicores = None
    else:
        affinity_millicores = logical_affinity * 1000
    effective_cpu = _min_defined(affinity_millicores, limits["cpu_quota_millicores"])
    effective_ram = _min_defined(host_total, limits["memory_limit_bytes"])
    headroom = _min_defined(host_available, limits["memory_headroom_bytes"])
    if effective_cpu is not None and effective_cpu < MIN_CPU_MILLICORES:
        blockers.append("effective_cpu_below_profile")
    if effective_ram is not None and effective_ram < MIN_TOTAL_RAM:
        blockers.append("effective_memory_below_profile")
    if headroom is not None and headroom < MIN_IDLE_HEADROOM:
        notices.append("current_memory_headroom_low")
    free_release = _disk_free(release_dir)
    free_state = _disk_free(state_dir)
    for name, space in (("release", free_release), ("state", free_state)):
        if space is None:
            blockers.append(f"{name}_filesystem_unverified")
        elif space < minimum_disk:
            blockers.append(f"{name}_filesystem_low_free")
    return {
        "status": "blocked" if blockers else "host_profile_ready",
        "scope": "current_linux_shell_not_oracle_or_systemd_acceptance",
        "blockers": blockers,
        "notices": notices,
        "effective_cpu_millicores": effective_cpu,
        "effective_ram_bytes": effective_ram,
        "current_ram_headroom_bytes": headroom,
        "release_filesystem_free_bytes": free_release,
        "state_filesystem_free_bytes": free_state,
        "minimum_free_bytes_per_filesystem": minimum_disk,
        "cgroup": limits,
    }


def _affinity_count() -> int | None:
    try:
        return len(os.sched_getaffinity(0))
    except (OSError, AttributeError):
        return None


def main() -> int:
    parser = argparse.ArgumentParser(description="Salt okunur AURA A1 sunucu kaynak ön kontrolü")
    parser.add_argument("--release-dir", type=Path, default=Path("/opt/aura/JAS"))
    parser.add_argument("--state-dir", type=Path, default=Path("/var/lib"))
    parser.add_argument("--min-free-gib", type=int, default=15)
    args = parser.parse_args()
    if not 1 <= args.min_free_gib <= 200:
        parser.error("--min-free-gib 1 ile 200 arasında olmalı.")
    report = inspect(
        args.release_dir, args.state_dir, args.min_free_gib * GIB,
        operating_system=platform.system(), machine=platform.machine(),
        logical_affinity=_affinity_count(),
    )
    print(json.dumps(report, sort_keys=True))
    return 0 if report["status"] == "host_profile_ready" else 1


if __name__ == "__main__":
    raise SystemExit(main())
