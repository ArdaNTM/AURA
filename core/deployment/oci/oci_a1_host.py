"""Read-only resource check before staging the AURA Ampere A1 profile."""

from __future__ import annotations

import argparse
import codecs
import json
import os
from pathlib import Path, PurePosixPath
import platform
import struct
import sys
from typing import NamedTuple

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


class Filesystem(NamedTuple):
    device: int
    free: int
    readonly: bool


def _filesystem(path: Path) -> Filesystem | None:
    try:
        # Query identity and capacity on the same open directory, even if a mount
        # changes while this snapshot is collected. No files are created.
        fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
        try:
            stats = os.fstatvfs(fd)
            return Filesystem(
                os.fstat(fd).st_dev,
                stats.f_bavail * stats.f_frsize,
                bool(stats.f_flag & os.ST_RDONLY),
            )
        finally:
            os.close(fd)
    except (OSError, AttributeError):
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
    disk_budgets: tuple[int, int] | None = None,
    require_separate_state: bool = False,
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
    release, state = _filesystem(release_dir), _filesystem(state_dir)
    release_budget, state_budget = disk_budgets or (minimum_disk, minimum_disk)
    shared = release.device == state.device if release is not None and state is not None else None
    for name, fs, budget in (
        ("release", release, release_budget), ("state", state, state_budget)
    ):
        if fs is None:
            blockers.append(f"{name}_filesystem_unverified")
            continue
        if fs.free < budget:
            blockers.append(f"{name}_filesystem_low_free")
        if fs.readonly:
            blockers.append(f"{name}_filesystem_read_only")
    shared_budget = sum(disk_budgets) if shared and disk_budgets is not None else None
    if shared:
        if require_separate_state:
            blockers.append("state_filesystem_not_separate")
        else:
            notices.append("release_and_state_share_filesystem")
        assert release is not None and state is not None
        if shared_budget is not None and min(release.free, state.free) < shared_budget:
            blockers.append("shared_filesystem_low_free")
    return {
        "status": "blocked" if blockers else "host_profile_ready",
        "scope": "current_linux_shell_not_oracle_or_systemd_acceptance",
        "blockers": blockers,
        "notices": notices,
        "effective_cpu_millicores": effective_cpu,
        "effective_ram_bytes": effective_ram,
        "current_ram_headroom_bytes": headroom,
        "release_filesystem_free_bytes": None if release is None else release.free,
        "state_filesystem_free_bytes": None if state is None else state.free,
        "minimum_free_bytes_per_filesystem": minimum_disk if disk_budgets is None else None,
        "release_minimum_free_bytes": release_budget,
        "state_minimum_free_bytes": state_budget,
        "release_and_state_share_filesystem": shared,
        "shared_minimum_free_bytes": shared_budget,
        "state_requires_separate_filesystem": require_separate_state,
        "cgroup": limits,
    }



# Fixed remediation text never interpolates paths, environment values or secrets.
ACTIONS = {
    "linux_arm64_required": "Linux ARM64 (aarch64) imajı ve Ampere A1 makine seç; x86 üzerinde kurma.",
    "host_memory_unverified": "Hedef Linux kabuğunda /proc/meminfo erişimini kontrol et.",
    "cgroup_v2_unverified": "Hedef makinenin kabuğunda cgroup v2 üyeliğinin ve üst kotaların göründüğünü doğrula.",
    "cpu_affinity_unverified": "Hedef Linux kabuğunda işlemci yakınlığının okunabildiğini doğrula.",
    "effective_cpu_below_profile": "Makine ve cgroup kotalarında en az 2 CPU kapasitesi ayır.",
    "effective_memory_below_profile": "Makine ve cgroup sınırlarında en az 10 GiB toplam kullanılabilir bellek bırak.",
    "current_memory_headroom_low": "İlk başlatmadan önce diğer iş yüklerini değerlendir; anlık bellek payı 2 GiB altında.",
    "release_filesystem_unverified": "Sürüm dizinini oluşturduktan ve beklenen diski bağladıktan sonra yolu yeniden kontrol et.",
    "state_filesystem_unverified": "Veri yolunun erişilebilir ve doğru diske bağlı olduğunu doğrula.",
    "release_filesystem_low_free": "Sürüm diskinin ölçülen boş alanını belirtilen bütçeye çıkar.",
    "state_filesystem_low_free": "Veri diskinin ölçülen boş alanını belirtilen bütçeye çıkar.",
    "release_filesystem_read_only": "Sürüm dosya sisteminin salt okunur olma nedenini incele; yanlış diskte kurma.",
    "state_filesystem_read_only": "Veri dosya sisteminin salt okunur olma nedenini incele; yanlış diskte kurma.",
    "state_filesystem_not_separate": "Ayrı veri diskini bağla ve veri yolunun o diskte olduğunu doğrula.",
    "release_and_state_share_filesystem": "Disk aynı; boş alan değerlerini toplama.",
    "shared_filesystem_low_free": "Ortak diskte sürüm ve veri bütçelerinin toplamına yer ayır.",
    "shell_python_313_64_required": "Bu kontrolü 64 bit CPython 3.13 ile yeniden çalıştır.",
    "shell_utf8_required": "Kabukta mevcut bir UTF-8 yereli (ör. C.UTF-8) seç ve kontrolü yeniden çalıştır.",
}


def _utf8(name: str | None) -> bool:
    try:
        return bool(name) and codecs.lookup(name).name == "utf-8"
    except LookupError:
        return False


def inspect_shell(*, implementation: str, version: tuple[int, int], bits: int,
                  filesystem_encoding: str | None, input_encoding: str | None,
                  output_encoding: str | None) -> list[str]:
    blockers: list[str] = []
    if (implementation, version, bits) != ("cpython", (3, 13), 64):
        blockers.append("shell_python_313_64_required")
    if not all(map(_utf8, (filesystem_encoding, input_encoding, output_encoding))):
        blockers.append("shell_utf8_required")
    return blockers


def _text_report(report: dict[str, object]) -> str:
    lines = ["A1 ön kontrolü: " + ("Uygun" if report["status"] == "host_profile_ready" else "Engel var")]
    for field, title in (("blockers", "Engel"), ("notices", "Not")):
        values = report[field]
        assert isinstance(values, list)
        lines.extend(f"{title} [{code}]: {ACTIONS[code]}" for code in values)
    lines.append("Kapsam: yalnızca mevcut kabuk; Oracle kurulumu veya systemd servisi doğrulanmadı.")
    return "\n".join(lines)


def _affinity_count() -> int | None:
    try:
        return len(os.sched_getaffinity(0))
    except (OSError, AttributeError):
        return None


def main() -> int:
    parser = argparse.ArgumentParser(description="Salt okunur AURA A1 sunucu kaynak ön kontrolü")
    parser.add_argument("--release-dir", type=Path, default=Path("/opt/aura/JAS"))
    parser.add_argument("--state-dir", type=Path, default=Path("/var/lib"))
    parser.add_argument("--min-free-gib", type=int, help="Her dosya sistemi için boş alan eşiği (varsayılan: 15)")
    parser.add_argument("--release-budget-gib", type=int, help="Sürüm dizini için ayrı boş alan bütçesi")
    parser.add_argument("--state-budget-gib", type=int, help="Veri dizini için ayrı boş alan bütçesi")
    parser.add_argument("--require-separate-state-filesystem", action="store_true",
                        help="Veri dizini, sürümden farklı bir dosya sisteminde olmalı")
    parser.add_argument("--format", choices=("json", "text"), default="json",
                        help="Otomasyon için JSON veya çözüm adımlarıyla Türkçe metin")
    parser.add_argument("--check-shell", action="store_true",
                        help="Bu komutta kullanılan Python 3.13 (64 bit) ve UTF-8 giriş ortamını da kontrol et")
    args = parser.parse_args()
    for flag, value in (
        ("--min-free-gib", args.min_free_gib),
        ("--release-budget-gib", args.release_budget_gib),
        ("--state-budget-gib", args.state_budget_gib),
    ):
        if value is not None and not 1 <= value <= 200:
            parser.error(f"{flag} 1 ile 200 arasında olmalı.")
    if (args.release_budget_gib is None) != (args.state_budget_gib is None):
        parser.error("--release-budget-gib ve --state-budget-gib birlikte verilmeli.")
    disk_budgets = None
    if args.release_budget_gib is not None:
        if args.min_free_gib is not None:
            parser.error("Ayrı bütçeler --min-free-gib ile birlikte kullanılamaz.")
        disk_budgets = (args.release_budget_gib * GIB, args.state_budget_gib * GIB)
    report = inspect(
        args.release_dir, args.state_dir, (args.min_free_gib if args.min_free_gib is not None else 15) * GIB,
        operating_system=platform.system(), machine=platform.machine(),
        logical_affinity=_affinity_count(), disk_budgets=disk_budgets,
        require_separate_state=args.require_separate_state_filesystem,
    )
    if args.check_shell:
        shell_blockers = inspect_shell(
            implementation=sys.implementation.name, version=sys.version_info[:2],
            bits=struct.calcsize("P") * 8, filesystem_encoding=sys.getfilesystemencoding(),
            input_encoding=sys.stdin.encoding, output_encoding=sys.stdout.encoding,
        )
        assert isinstance(report["blockers"], list)
        report["blockers"].extend(shell_blockers)
        report["shell_toolchain_ready"] = not shell_blockers
        if shell_blockers:
            report["status"] = "blocked"
    if args.format == "text":
        # A non-UTF-8 shell is itself a diagnosable condition; diagnostics
        # must still print without a UnicodeEncodeError.
        print(_text_report(report).encode(sys.stdout.encoding or "ascii", "replace")
              .decode(sys.stdout.encoding or "ascii"))
    else:
        print(json.dumps(report, sort_keys=True))
    return 0 if report["status"] == "host_profile_ready" else 1


if __name__ == "__main__":
    raise SystemExit(main())
