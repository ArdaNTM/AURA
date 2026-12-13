"""Read-only, isolated verification of an AURA Core virtualenv after uv sync."""

from __future__ import annotations

import argparse
from email.parser import BytesParser
from email.policy import compat32
import json
from pathlib import Path
import platform
import re
import stat
import sys
import tomllib
from urllib.parse import unquote, urlsplit

LOCK_MAX = 8 * 1024 * 1024
METADATA_MAX = 1024 * 1024
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")
DIRECT_REQUIREMENT = re.compile(r"([A-Za-z0-9][A-Za-z0-9._-]*)([<>=!,~0-9a-zA-Z.+*-]+)")
VERSION = re.compile(r"[0-9][0-9A-Za-z.!+_-]{0,127}")
# Core's `python -m aura_core` imports uvicorn directly, although the
# dependency currently arrives through MCP's dependencies.
ENTRYPOINT_DEPENDENCIES = {"uvicorn"}


class RuntimeBlocked(ValueError):
    """Fixed diagnostic message, without file contents or paths from metadata."""


def _name(raw: object) -> str:
    if not isinstance(raw, str) or not NAME.fullmatch(raw):
        raise RuntimeBlocked("Paket adı geçersiz.")
    return re.sub(r"[-_.]+", "-", raw).lower()


def _read(path: Path, limit: int) -> bytes:
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_size > limit:
        raise RuntimeBlocked("Doğrulama girdisi normal, sınırlı bir dosya olmalı.")
    with path.open("rb") as stream:
        raw = stream.read(limit + 1)
    if len(raw) != info.st_size:
        raise RuntimeBlocked("Doğrulama girdisi okunurken değişti.")
    return raw


def _toml(path: Path, limit: int) -> dict:
    try:
        return tomllib.loads(_read(path, limit).decode("utf-8"))
    except (UnicodeError, ValueError, RecursionError) as exc:
        raise RuntimeBlocked("Proje yapılandırması veya bağımlılık kilidi okunamadı.") from exc


def _project_versions(core: Path) -> dict[str, str]:
    project = _toml(core / "pyproject.toml", METADATA_MAX).get("project")
    lock = _toml(core / "uv.lock", LOCK_MAX)
    if (not isinstance(project, dict) or project.get("name") != "aura-core"
            or project.get("requires-python") != ">=3.13,<3.14"
            or lock.get("version") != 1 or lock.get("requires-python") != "==3.13.*"):
        raise RuntimeBlocked("AURA Core ve kilit, Python 3.13 profiline uymuyor.")
    direct = project.get("dependencies")
    if not isinstance(direct, list) or not 1 <= len(direct) <= 128:
        raise RuntimeBlocked("Zorunlu proje bağımlılıkları tanımlı değil.")
    declared: dict[str, str] = {}
    for value in direct:
        matched = DIRECT_REQUIREMENT.fullmatch(value) if isinstance(value, str) else None
        if not matched:
            raise RuntimeBlocked("Koşullu/ekli bağımlılık bu sınırlı profilde doğrulanamıyor.")
        name = _name(matched[1])
        if name in declared:
            raise RuntimeBlocked("Proje bağımlılığı yineleniyor.")
        declared[name] = matched[2]

    packages = lock.get("package")
    if not isinstance(packages, list) or not 1 <= len(packages) <= 4096:
        raise RuntimeBlocked("Bağımlılık kilidi paket kayıtları geçersiz.")
    required = declared.keys() | ENTRYPOINT_DEPENDENCIES | {"aura-core"}
    indexed: dict[str, list[dict]] = {name: [] for name in required}
    for record in packages:
        if not isinstance(record, dict):
            raise RuntimeBlocked("Bağımlılık kilidi kaydı geçersiz.")
        name = _name(record.get("name"))
        if name in indexed:
            indexed[name].append(record)
    if any(len(variants) != 1 for variants in indexed.values()):
        raise RuntimeBlocked("Zorunlu bağımlılığın tek bir kilitli sürümü doğrulanamadı.")

    locked_core = indexed["aura-core"][0]
    if locked_core.get("source") != {"editable": "."} or locked_core.get("version") != project.get("version"):
        raise RuntimeBlocked("Kilit yanlış AURA Core paketini tanımlıyor.")
    locked_metadata = locked_core.get("metadata")
    locked_direct = locked_metadata.get("requires-dist") if isinstance(locked_metadata, dict) else None
    if not isinstance(locked_direct, list):
        raise RuntimeBlocked("Kilitli AURA bağımlılık tanımı eksik.")
    pinned_specs: dict[str, str] = {}
    for requirement in locked_direct:
        if not isinstance(requirement, dict) or set(requirement) != {"name", "specifier"}:
            raise RuntimeBlocked("Platform koşullu doğrudan bağımlılık doğrulanamıyor.")
        name, specifier = _name(requirement["name"]), requirement["specifier"]
        if name in pinned_specs or not isinstance(specifier, str):
            raise RuntimeBlocked("Kilitli doğrudan bağımlılık tanımı geçersiz.")
        pinned_specs[name] = specifier
    if pinned_specs != declared:
        raise RuntimeBlocked("pyproject.toml ve uv.lock doğrudan bağımlılıkları farklı.")

    versions = {}
    for name, records in indexed.items():
        record = records[0]
        version = record.get("version")
        if not isinstance(version, str) or not VERSION.fullmatch(version):
            raise RuntimeBlocked("Zorunlu bağımlılığın kilitli sürümü geçersiz.")
        # An unconditional direct requirement must not silently select one
        # of several platform-dependent alternatives or a different checkout.
        if name != "aura-core" and (
            "resolution-markers" in record
            or record.get("source") != {"registry": "https://pypi.org/simple"}
        ):
            raise RuntimeBlocked("Zorunlu bağımlılık için koşullu veya yerel kaynak doğrulanamıyor.")
        versions[name] = version
    return versions


def _isolated_site(core: Path) -> Path:
    if not (sys.flags.isolated and sys.flags.no_site and sys.flags.dont_write_bytecode):
        raise RuntimeBlocked("Doğrulayıcıyı -I -S -B ile çalıştır.")
    if sys.version_info[:2] != (3, 13):
        raise RuntimeBlocked("AURA Core için Python 3.13 gerekli.")
    venv = core / ".venv"
    # Do not resolve the interpreter's common symlink to the base Python.
    invoked = Path(sys.executable).absolute()
    if invoked.parent != venv / "bin" or invoked.name not in {"python", "python3", "python3.13"}:
        raise RuntimeBlocked("Bu sürümün core/.venv/bin/python yorumlayıcısını kullan.")
    components = (venv, venv / "bin", venv / "lib", venv / "lib/python3.13",
                  venv / "lib/python3.13/site-packages")
    if any(not stat.S_ISDIR(path.lstat().st_mode) for path in components):
        raise RuntimeBlocked("Sanal ortam dizini eksik ya da bağlantılı.")
    try:
        config = _read(venv / "pyvenv.cfg", 16384).decode("utf-8")
    except UnicodeError as exc:
        raise RuntimeBlocked("Sanal ortam ayarı okunamadı.") from exc
    entries = [v.strip().lower() for line in config.splitlines()
               for k, sep, v in (line.partition("="),)
               if sep and k.strip().lower() == "include-system-site-packages"]
    if entries != ["false"]:
        raise RuntimeBlocked("Sistem Python paketlerini kullanan sanal ortam doğrulanmaz.")
    return components[-1]


def _installed(site: Path, required: dict[str, str]) -> dict[str, tuple[str, Path]]:
    seen: dict[str, tuple[str, Path]] = {}
    for index, info in enumerate(site.iterdir()):
        if index >= 4096:
            raise RuntimeBlocked("Sanal ortam paket kaydı sınırı aşıyor.")
        if not info.name.endswith(".dist-info"):
            continue
        match = re.fullmatch(r"([A-Za-z0-9_.-]+?)-([0-9][0-9A-Za-z.!+_-]*)\.dist-info", info.name)
        if not match:
            continue
        inferred = _name(match[1])
        if inferred not in required:
            continue
        if not stat.S_ISDIR(info.lstat().st_mode):
            raise RuntimeBlocked(f"Zorunlu paketin yerel kaydı bağlantılı: {inferred}")
        metadata = BytesParser(policy=compat32).parsebytes(_read(info / "METADATA", METADATA_MAX), headersonly=True)
        names = metadata.get_all("Name", [])
        versions = metadata.get_all("Version", [])
        if (len(names) != 1 or len(versions) != 1 or _name(names[0]) != inferred
                or versions[0] != match[2] or inferred in seen):
            raise RuntimeBlocked(f"Zorunlu paket kaydı çelişkili veya yinelenmiş: {inferred}")
        seen[inferred] = (versions[0], info)
    return seen


def _editable_source(info: Path, core: Path) -> bool:
    try:
        record = json.loads(_read(info / "direct_url.json", 16384))
        if not isinstance(record, dict) or record.get("dir_info") != {"editable": True}:
            return False
        url = urlsplit(record.get("url", ""))
        path = Path(unquote(url.path, errors="strict"))
        return (url.scheme == "file" and not url.netloc and not url.query and not url.fragment
                and path.is_absolute() and path.resolve(strict=True) == core)
    except (OSError, ValueError, TypeError, RecursionError):
        return False


def verify(release: Path) -> dict[str, object]:
    core = (release / "core").resolve(strict=True)
    site = _isolated_site(core)
    required = _project_versions(core)
    installed = _installed(site, required)
    missing = sorted(required.keys() - installed.keys())
    mismatched = sorted(name for name, (version, _) in installed.items() if required[name] != version)
    editable = "aura-core" in installed and _editable_source(installed["aura-core"][1], core)
    native_a1 = sys.platform == "linux" and platform.machine().lower() in {"aarch64", "arm64"}
    metadata_ok = not missing and not mismatched and editable
    return {
        "status": "a1_runtime_metadata_verified" if metadata_ok and native_a1 else "blocked",
        "scope": "required_dependency_metadata_only_not_import_or_install",
        "native_linux_arm64": native_a1,
        "dependency_metadata_matches": metadata_ok,
        "checked_distribution_count": len(required),
        "missing_distributions": missing,
        "version_mismatches": mismatched,
        "aura_editable_source_matches": editable,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="AURA Core sanal ortamını kurulumdan önce salt okunur doğrula.")
    parser.add_argument("--release-dir", required=True, type=Path, help="Kaynak sürümün JAS kök dizini")
    args = parser.parse_args()
    try:
        result = verify(args.release_dir)
    except (OSError, RuntimeBlocked) as exc:
        reason = str(exc) if isinstance(exc, RuntimeBlocked) else "Kurulum girdisi eksik veya okunamadı."
        print(json.dumps({"status": "blocked", "reason": reason}, ensure_ascii=False))
        return 1
    print(json.dumps(result, sort_keys=True))
    return 0 if result["status"] == "a1_runtime_metadata_verified" else 1


if __name__ == "__main__":
    sys.exit(main())
