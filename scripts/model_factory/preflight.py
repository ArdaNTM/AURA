"""Read-only Windows/WSL storage and NVIDIA readiness probe; no training."""
import argparse
import configparser
import csv
import ctypes
from ctypes import wintypes
import io
import json
import ntpath
import os
import platform
from pathlib import Path, PureWindowsPath
import re
import shutil
import stat
import subprocess
import sys

GIB = 1024**3
ROOT = PureWindowsPath(r"D:\aura-model-factory")


def under_root(value):
    """Reject drive-relative, aliases, traversal, ADS, and dubious NT names."""
    if not isinstance(value, str) or not re.fullmatch(r"[dD]:\\[^/]+", value):
        return False
    if any(not p or p.endswith((" ", ".")) or ":" in p or
           not p.isprintable() or re.search(r'[<>|?*"]', p) or
           PureWindowsPath(p).is_reserved() for p in value[3:].split("\\")):
        return False
    path = PureWindowsPath(value)
    return path != ROOT and ROOT in path.parents


def clean_existing_path(value, expected_kind):
    """Reject symlinks, junctions and mounted-folder redirects at every level."""
    path = Path(value)
    try:
        for component in (*reversed(path.parents), path):
            info = component.lstat()
            if getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                return False
            if component != path and not stat.S_ISDIR(info.st_mode):
                return False
        return (stat.S_ISDIR if expected_kind == "dir" else stat.S_ISREG)(info.st_mode)
    except OSError:
        return False


def swap_mode(config, existing_regular):
    parser = configparser.ConfigParser(interpolation=None, strict=True)
    try:
        parser.read_string(config)
        if not parser.has_section("wsl2"):
            return "unverified"
        if parser.get("wsl2", "swap", fallback="").lower() in {"0", "0mb", "0gb"}:
            return "disabled"
        path = parser.get("wsl2", "swapFile", fallback="").replace(r"\\", "\\")
        if under_root(path) and existing_regular(path):
            return "verified-d"
    except (configparser.Error, ValueError):
        pass
    return "unverified"


def evaluate(report, required_free):
    failures = []
    for condition, code in (
        (report.get("fixed_d") is True, "D_NOT_FIXED"),
        (report.get("root_directory") is True, "ROOT_MISSING_OR_REDIRECTED"),
        (type(report.get("free_bytes")) is int and report["free_bytes"] >= required_free,
         "FREE_SPACE_INSUFFICIENT"),
        (report.get("wsl_version") == 2, "WSL2_DISTRO_NOT_VERIFIED"),
        (under_root(report.get("vhdx")) and report.get("vhdx_regular") is True,
         "WSL_VHDX_NOT_VERIFIED_ON_D"),
        (report.get("unsafe_paths") == [], "SHARED_PATH_NOT_VERIFIED"),
        (report.get("swap") in {"disabled", "verified-d"}, "WSL_SWAP_NOT_VERIFIED_ON_D"),
        (bool(report.get("gpus")), "NVIDIA_DRIVER_NOT_VERIFIED"),
    ):
        if not condition:
            failures.append(code)
    return failures


def distro_storage(distro):
    import winreg
    base = r"Software\Microsoft\Windows\CurrentVersion\Lxss"
    matches = []
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, base) as root:
        for idx in range(winreg.QueryInfoKey(root)[0]):
            with winreg.OpenKey(root, winreg.EnumKey(root, idx)) as key:
                try:
                    name = winreg.QueryValueEx(key, "DistributionName")[0]
                    if name.casefold() == distro.casefold():
                        storage = winreg.QueryValueEx(key, "BasePath")[0]
                        version = winreg.QueryValueEx(key, "Version")[0]
                        try:
                            filename = winreg.QueryValueEx(key, "VhdFileName")[0]
                        except FileNotFoundError:
                            filename = "ext4.vhdx"
                        if (not isinstance(filename, str) or ntpath.basename(filename) != filename
                                or not filename.lower().endswith(".vhdx")):
                            return None, None
                        matches.append((version, ntpath.join(storage, filename)))
                except FileNotFoundError:
                    continue
    return (matches[0] if len(matches) == 1 else (None, None))


def nvidia_gpus(system_root):
    command = system_root / "System32" / "nvidia-smi.exe"
    if not command.is_file():
        fixed_programs = system_root.parent / "Program Files"
        command = fixed_programs / "NVIDIA Corporation" / "NVSMI" / "nvidia-smi.exe"
    try:
        result = subprocess.run(
            [str(command), "--query-gpu=name,memory.total,driver_version", "--format=csv,noheader,nounits"],
            capture_output=True, timeout=10, check=True, encoding="utf-8", errors="replace",
        )
        return [
            {"name": name.strip(), "memory_mib": int(memory), "driver": driver.strip()}
            for name, memory, driver in csv.reader(io.StringIO(result.stdout))
            if memory.strip().isdigit() and int(memory) > 0
        ]
    except (OSError, subprocess.SubprocessError, ValueError):
        return []


class MemoryStatus(ctypes.Structure):
    _fields_ = [
        ("length", wintypes.DWORD), ("load", wintypes.DWORD),
        ("total_physical", ctypes.c_uint64), ("available_physical", ctypes.c_uint64),
        ("total_page", ctypes.c_uint64), ("available_page", ctypes.c_uint64),
        ("total_virtual", ctypes.c_uint64), ("available_virtual", ctypes.c_uint64),
        ("available_extended_virtual", ctypes.c_uint64),
    ]


def collect(distro):
    kernel = ctypes.windll.kernel32
    # Reject drive-letter substitutions, network mappings, and ambiguous devices.
    target = ctypes.create_unicode_buffer(32768)
    query_d = kernel.QueryDosDeviceW("D:", target, len(target))
    fixed = (kernel.GetDriveTypeW("D:\\") == 3 and bool(query_d) and
             target.value.startswith("\\Device\\HarddiskVolume"))
    try:
        version, vhdx = distro_storage(distro)
    except OSError:
        version, vhdx = None, None
    home_config = Path.home() / ".wslconfig"
    try:
        with home_config.open(encoding="utf-8-sig") as file:
            body = file.read(65537)
        swap = "unverified" if len(body) > 65536 else swap_mode(
            body, lambda p: clean_existing_path(p, "file"))
    except (OSError, UnicodeError):
        swap = "unverified"
    free_bytes = 0
    if fixed:
        try:
            free_bytes = shutil.disk_usage("D:\\").free
        except OSError:
            pass
    system_root_buffer = ctypes.create_unicode_buffer(32768)
    got_system_root = kernel.GetWindowsDirectoryW(system_root_buffer, len(system_root_buffer))
    gpus = nvidia_gpus(Path(system_root_buffer.value)) if 0 < got_system_root < len(system_root_buffer) else []
    unsafe = []
    for name in ("input", "output"):
        path = Path(str(ROOT / name))
        try:
            path.lstat()
        except FileNotFoundError:
            continue  # This inspection never creates directories.
        except OSError:
            unsafe.append(name)
        else:
            if not clean_existing_path(str(path), "dir"):
                unsafe.append(name)
    memory = MemoryStatus()
    memory.length = ctypes.sizeof(memory)
    total_ram = memory.total_physical if kernel.GlobalMemoryStatusEx(ctypes.byref(memory)) else None
    return {
        "fixed_d": fixed, "root_directory": fixed and clean_existing_path(str(ROOT), "dir"),
        "free_bytes": free_bytes, "wsl_version": version, "vhdx": vhdx,
        "vhdx_regular": fixed and under_root(vhdx) and clean_existing_path(vhdx, "file"),
        "swap": swap, "gpus": gpus, "unsafe_paths": unsafe,
        "cpu": platform.processor(), "logical_cpu_count": os.cpu_count(),
        "system_ram_bytes": total_ram,
    }


def main():
    parser = argparse.ArgumentParser(description="Salt okunur Windows Model Factory ön kontrolü")
    parser.add_argument("--distro", required=True, help="Model Factory için ayrılmış mevcut WSL dağıtımı")
    parser.add_argument("--min-free-gib", type=int, default=80)
    args = parser.parse_args()
    if args.min_free_gib < 1:
        parser.error("--min-free-gib en az 1 olmalı")
    if os.name != "nt":
        print(json.dumps({"status": "blocked", "failures": ["WINDOWS_REQUIRED"]}))
        return 2
    report = collect(args.distro)
    failures = evaluate(report, args.min_free_gib * GIB)
    print(json.dumps({"status": "blocked" if failures else "host_checks_pass",
                      "failures": failures, "host": report}, ensure_ascii=True))
    return 2 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
