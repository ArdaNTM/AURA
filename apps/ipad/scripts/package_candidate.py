"""Build the clean AURA Swift Playground source archive; no provisioning or network."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import zipfile

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "AURA.swiftpm"
SWIFT = {"ContentView.swift", "ConversationLayout.swift", "Emblem.swift", "Import.swift", "MyApp.swift", "MobileRequestScope.swift", "MobileChatContract.swift", "Package.swift", "PilotReply.swift", "Voice.swift"}
ALLOWED_ASSETS = {
    "Assets.xcassets/Contents.json",
    "Assets.xcassets/AppIcon.appiconset/AppIcon.png",
    "Assets.xcassets/AppIcon.appiconset/Contents.json",
    "Assets.xcassets/Halo.imageset/Halo.png",
    "Assets.xcassets/Halo.imageset/Contents.json",
    "Assets.xcassets/Waves.imageset/Waves.png",
    "Assets.xcassets/Waves.imageset/Contents.json",
}
# Artwork bytes from the 0.3.4 candidate are retained unchanged.
ART = {
    'Assets.xcassets/AppIcon.appiconset/AppIcon.png':'97c851051e35ca29b3353a639fedd1a572bc5858fbba4cf23f55dc9ee14d1caf',
    'Assets.xcassets/Halo.imageset/Halo.png':'6a16dfde3a923e744731037c162a5f5c371817e3cca6225892567d9679d4da16',
    'Assets.xcassets/Waves.imageset/Waves.png':'ca8c2ddcb5b3a917b050a60bec4945b2228d64d7817ed8efc7cf0ffabbd92601',
}


def collect() -> dict[str, bytes]:
    files = {}
    for path in PACKAGE.rglob("*"):
        if path.is_symlink():
            raise ValueError(f"Unexpected symlink: {path.name}")
        if path.is_file():
            name = path.relative_to(PACKAGE).as_posix()
            if name not in SWIFT | ALLOWED_ASSETS:
                raise ValueError(f"Unexpected file: {name}")
            files[name] = path.read_bytes()
    if set(files) != SWIFT | ALLOWED_ASSETS:
        raise ValueError("Missing package files")
    for name, digest in ART.items():
        if hashlib.sha256(files[name]).hexdigest() != digest:
            raise ValueError(f"Artwork mismatch: {name}")
    for name in ALLOWED_ASSETS:
        if not name.endswith(".json"):
            continue
        folder = PurePosixPath(name).parent
        catalog = json.loads(files[name])
        for asset in catalog.get("images", []):
            filename = asset.get("filename")
            if filename and str(folder / filename) not in files:
                raise ValueError(f"Missing catalog image: {filename}")
    for name in SWIFT:
        source = files[name].decode("utf-8")
        if re.search(r"https?://[^\s]+\.ts\.net|(?i:Bearer) [A-Za-z0-9_-]{30,}|@(?:gmail|outlook)\.com", source):
            raise ValueError(f"Private connection details in {name}")
    return files


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("archive", type=Path)
    args = parser.parse_args()
    files = collect()
    version = re.search(rb'displayVersion: "([^"]+)"', files["Package.swift"])
    if not version:
        raise SystemExit("Package display version is missing")
    with zipfile.ZipFile(args.archive, "x", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, data in sorted(files.items()):
            info = zipfile.ZipInfo(f"AURA.swiftpm/{name}", date_time=(2026, 12, 25, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o100644 << 16
            archive.writestr(info, data)
    with zipfile.ZipFile(args.archive) as archive:
        if archive.testzip() is not None or any(archive.read("AURA.swiftpm/" + n) != data for n, data in files.items()):
            raise RuntimeError("Archive verification failed")
    print(f"AURA {version[1].decode()} | {len(files)} files | SHA-256 {hashlib.sha256(args.archive.read_bytes()).hexdigest()}")


if __name__ == "__main__":
    main()
