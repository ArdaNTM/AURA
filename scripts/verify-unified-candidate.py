"""Verify built release candidates and emit a source-bound, unsigned compatibility receipt."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import runpy
import subprocess
import tomllib
import zipfile

ROOT = Path(__file__).resolve().parents[1]
UI = ROOT / "aura-ui"
MOBILE = ROOT / "apps/ipad"


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def exact_source() -> str:
    clean = subprocess.check_output(
        ["git", "status", "--porcelain", "--untracked-files=no"], cwd=ROOT, text=True,
    )
    if clean.strip():
        raise ValueError("Tracked candidate inputs are not clean")
    return subprocess.check_output(["git", "rev-parse", "HEAD^{tree}"], cwd=ROOT, text=True).strip()


def apple_receipt(archive_path: Path) -> dict:
    collect = runpy.run_path(str(MOBILE / "scripts/package_candidate.py"))["collect"]
    expected = {"AURA.swiftpm/" + name: contents for name, contents in collect().items()}
    with zipfile.ZipFile(archive_path) as archive:
        actual = archive.infolist()
        if (len(actual) != len(expected) or set(expected) != {entry.filename for entry in actual}
                or any(entry.file_size != len(expected[entry.filename]) for entry in actual)
                or any(archive.read(name) != contents for name, contents in expected.items())):
            raise ValueError("Swift package does not match the candidate checkout")
    package = expected["AURA.swiftpm/Package.swift"].decode("utf-8")
    fields = {
        "swift_tools": re.search(r"swift-tools-version:\s*([0-9.]+)", package),
        "version": re.search(r'displayVersion: "([0-9.]+)"', package),
        "build": re.search(r'bundleVersion: "([0-9]+)"', package),
        "minimum_ios": re.search(r'\.iOS\("([0-9.]+)"\)', package),
    }
    if any(match is None for match in fields.values()) or "supportedDeviceFamilies: [.pad, .phone]" not in package:
        raise ValueError("Compatible iPad/iPhone source declaration missing")
    return {**{key: match[1] for key, match in fields.items()}, "archive_sha256": sha(archive_path),
            "source_files": len(expected), "kind": "unsigned Swift Playground source",
            "device_build_or_install_verified": False}


def windows_receipt(stage: Path) -> dict:
    app = stage / "app"
    trusted_verifier = UI / "packaging/installed-candidate.cjs"
    subprocess.run(["node", "-e", "require(process.argv[1]).verifyInstalledFiles(process.argv[2])",
                    str(trusted_verifier), str(app)], cwd=ROOT, check=True)
    package, lock, manifest = (read_json(UI / "package.json"),
                                read_json(UI / "package-lock.json"), read_json(app / "candidate-files.json"))
    packed = read_json(app / "package.json")
    builder = read_json(stage / "electron-builder.json")
    electron = lock["packages"]["node_modules/electron"]["version"]
    vite = lock["packages"]["node_modules/vite"]["version"]
    if (package["version"] != packed["version"] or package["devDependencies"]["electron"] != electron
            or packed["dependencies"] != {"vite": vite} or builder["electronVersion"] != electron
            or read_json(app / "node_modules/vite/package.json")["version"] != vite):
        raise ValueError("Windows runtime dependencies do not match the lock")
    for item in manifest["files"]:
        name = item["name"]
        origin = {
            "installed-candidate.cjs": trusted_verifier,
            "hand-runtime/handRgbGeometry.mjs": UI / "src/spatial/handRgbGeometry.mjs",
            "hand-runtime/offline-hand-asset-pins.json": ROOT / "scripts/offline-hand-asset-pins.json",
        }.get(name, UI / name)
        if name != "package.json" and sha(origin) != item["sha256"]:
            raise ValueError("Staged Windows artifact did not come from this checkout build")
    return {"version": package["version"], "electron": electron, "vite": vite,
            "inventory_sha256": sha(app / "candidate-files.json"),
            "package_lock_sha256": sha(UI / "package-lock.json"), "payload_files": len(manifest["files"]),
            "kind": "staged unsigned Windows application", "native_install_verified": False}


def build_receipt(windows_stage: Path, apple_zip: Path) -> dict:
    source_tree = exact_source()
    subprocess.run(["python3", str(ROOT / "core/scripts/verify_final_lock.py")], cwd=ROOT, check=True)
    manifest = read_json(ROOT / "release-manifest.final.json")
    core = tomllib.loads((ROOT / "core/pyproject.toml").read_text(encoding="utf-8"))["project"]
    lock = tomllib.loads((ROOT / "core/uv.lock").read_text(encoding="utf-8"))
    locked = {item["name"]: item["version"] for item in lock["package"]}
    if locked.get("aura-core") != core["version"]:
        raise ValueError("Core version does not match uv lock")
    for item in core["dependencies"]:
        match = re.fullmatch(r"([a-z0-9-]+)==([^ ]+)", item)
        if match and locked.get(match[1]) != match[2]:
            raise ValueError(f"Core direct dependency mismatch: {match[1]}")
    mobile = apple_receipt(apple_zip)
    result = {
        "schema": "aura.unified-candidate.v1", "source_tree": source_tree,
        "core": {"version": core["version"], "python": core["requires-python"],
                 "uv_lock_sha256": sha(ROOT / "core/uv.lock"), "release_digest": manifest["release_digest"]},
        "windows": windows_receipt(windows_stage),
        "ipad": mobile, "iphone": mobile,
        "production_attested": False,
    }
    if exact_source() != source_tree:
        raise ValueError("Candidate checkout changed during verification")
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--windows-stage", type=Path, required=True)
    parser.add_argument("--apple-zip", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    receipt = build_receipt(args.windows_stage.resolve(strict=True), args.apple_zip.resolve(strict=True))
    with args.output.open("x", encoding="utf-8") as handle:
        json.dump(receipt, handle, indent=2, ensure_ascii=False)
        handle.write("\n")


if __name__ == "__main__":
    main()
