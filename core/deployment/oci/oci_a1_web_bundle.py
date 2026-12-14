"""Build and preview a static AURA web artifact, without the Vite API proxy."""

from __future__ import annotations

import argparse
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import mimetypes
import os
from pathlib import Path, PurePosixPath
import re
import subprocess
import tarfile
import tempfile
from urllib.parse import urlsplit
from zipfile import ZIP_STORED, BadZipFile, ZipFile, ZipInfo

MANIFEST = "AURA-WEB-BUNDLE.json"
SCHEMA = "aura.web-static-bundle.v1"
INPUTS = (
    "aura-ui/index.html", "aura-ui/package.json", "aura-ui/package-lock.json",
    "aura-ui/tsconfig.json", "aura-ui/tsconfig.node.json", "aura-ui/tsconfig.app.json",
    "aura-ui/tailwind.config.js", "aura-ui/vite.config.ts",
    "aura-ui/src", "aura-ui/public", "aura-ui/hand-runtime",
    "scripts/check_offline_hand_wasm.mjs", "scripts/offline-hand-asset-pins.json",
)
REQUIRED = {"index.html", "aura.webmanifest", "app-icons/aura-192.png", "app-icons/aura-512.png"}
SUFFIXES = {".css", ".gif", ".html", ".ico", ".jpeg", ".jpg", ".js", ".mjs", ".png", ".svg",
            ".txt", ".webmanifest", ".webp", ".woff", ".woff2"}
MAX_FILES = 1024
MAX_BUNDLE = 64 * 1024 * 1024
ASSET_NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_./-]*")
HEX40 = re.compile(r"[a-f0-9]{40}")
HEX64 = re.compile(r"[a-f0-9]{64}")


def digest(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def asset_name(name: str) -> bool:
    path = PurePosixPath(name)
    return (
        ASSET_NAME.fullmatch(name) is not None
        and path.as_posix() == name
        and all(part not in {".", ".."} and not part.startswith(".") for part in path.parts)
        and path.suffix in SUFFIXES
        and path.parts[0] not in {"api", "ws", "v1", "_aura"}
    )


def compiled_files(dist: Path) -> dict[str, bytes]:
    files = {}
    total = 0
    for path in sorted(dist.rglob("*")):
        if path.is_symlink():
            raise ValueError("Sembolik bağlantı paketlenemez.")
        if path.is_dir():
            continue
        name = path.relative_to(dist).as_posix()
        if not path.is_file() or not asset_name(name):
            raise ValueError(f"Beklenmeyen web dosyası: {name}")
        total += path.stat().st_size
        if len(files) >= MAX_FILES or total > MAX_BUNDLE:
            raise ValueError("Web paketi boyut sınırını aştı.")
        files[name] = path.read_bytes()
    if not REQUIRED <= files.keys() or not any(name.startswith("assets/") and name.endswith(".js") for name in files):
        raise ValueError("Derlenmiş AURA arayüzü eksik.")
    return files


def zip_entry(name: str) -> ZipInfo:
    item = ZipInfo(name, (1980, 1, 1, 0, 0, 0))
    item.create_system = 3
    item.external_attr = 0o100644 << 16
    item.compress_type = ZIP_STORED
    return item


def write_bundle(output: Path, files: dict[str, bytes], provenance: dict) -> str:
    output = output.absolute()
    manifest = json.dumps(
        {**provenance, "schema": SCHEMA, "backend": "not-connected",
         "files": {name: digest(payload) for name, payload in files.items()}},
        sort_keys=True, separators=(",", ":"), ensure_ascii=True,
    ).encode() + b"\n"
    with tempfile.TemporaryDirectory(prefix=".aura-web-", dir=output.parent) as temp:
        staging = Path(temp) / "bundle.zip"
        with ZipFile(staging, "w") as archive:
            for name, data in sorted({**files, MANIFEST: manifest}.items()):
                archive.writestr(zip_entry(name), data)
        archive_sha = digest(staging.read_bytes())
        # Atomic publication without replacing a previous artifact.
        os.link(staging, output)
    return archive_sha


def clean_build_env(home: Path, cache: Path | None, epoch: str) -> dict[str, str]:
    # Preserve transport settings only. Neither inherited VITE_* nor any
    # Owner/Core token, .env, user .npmrc or NODE_OPTIONS enters the build.
    env = {key: value for key, value in os.environ.items()
           if key.upper() in {"PATH", "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY",
                              "SSL_CERT_FILE", "SSL_CERT_DIR", "NODE_EXTRA_CA_CERTS"}}
    return {**env, "HOME": str(home), "LC_ALL": "C.UTF-8", "TZ": "UTC", "CI": "true",
            "SOURCE_DATE_EPOCH": epoch, "npm_config_cache": str(cache or home / "cache"),
            "npm_config_userconfig": os.devnull, "npm_config_globalconfig": str(home / "global.npmrc")}


def git(repo: Path, *args: str) -> bytes:
    # Paired candidates read the selected Git objects under the same rules as
    # Core, not another checkout or substituted tree inherited from the shell.
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    env["GIT_NO_LAZY_FETCH"] = "1"
    return subprocess.check_output(
        ["git", "--no-replace-objects", "-C", str(repo), *args], env=env, timeout=30,
    )


def build(repo: Path, commit: str, output: Path, cache: Path | None) -> str:
    if output.exists() or output.is_symlink():
        raise ValueError("Çıktı zaten var; yeni bir dosya adı seçin.")
    if not HEX40.fullmatch(commit) or git(repo, "rev-parse", f"{commit}^{{commit}}").decode().strip() != commit:
        raise ValueError("Tam Git commit kimliği gerekli.")
    snapshot = git(repo, "archive", "--format=tar", commit, "--", *INPUTS)
    epoch = git(repo, "show", "-s", "--format=%ct", commit).decode().strip()
    with tempfile.TemporaryDirectory(prefix="aura-web-build-") as work:
        root = Path(work)
        with tarfile.open(fileobj=io.BytesIO(snapshot), mode="r:") as archive:
            if any(not (entry.isfile() or entry.isdir()) for entry in archive.getmembers()):
                raise ValueError("Web kaynaklarında beklenmeyen dosya türü.")
            archive.extractall(root, filter="data")
        home = root / ".build-home"
        home.mkdir()
        env = clean_build_env(home, cache, epoch)
        ui = root / "aura-ui"
        node = subprocess.check_output(["node", "--version"], env=env, text=True).strip()
        npm = subprocess.check_output(["npm", "--version"], env=env, text=True).strip()
        if not node.startswith("v24."):
            raise ValueError("AURA web derlemesi için Node.js 24 gerekli.")
        subprocess.run(["npm", "ci", "--ignore-scripts", "--no-audit", "--no-fund"], cwd=ui, env=env, check=True)
        subprocess.run(["npm", "run", "build"], cwd=ui, env=env, check=True)
        return write_bundle(output, compiled_files(ui / "dist"), {
            "commit": commit, "node": node, "npm": npm,
            "package_lock_sha256": digest((ui / "package-lock.json").read_bytes()),
        })


def read_bundle(archive_path: Path) -> dict[str, bytes]:
    with ZipFile(archive_path) as archive:
        entries = archive.infolist()
        names = {entry.filename for entry in entries}
        if (
            len(entries) > MAX_FILES + 1 or len(names) != len(entries)
            or not (REQUIRED | {MANIFEST}) <= names
            or sum(entry.file_size for entry in entries) > MAX_BUNDLE + 200_000
            or any(entry.compress_type != ZIP_STORED for entry in entries)
            or any(name != MANIFEST and not asset_name(name) for name in names)
            or archive.getinfo(MANIFEST).file_size > 200_000
        ):
            raise ValueError("Web paketi dosya listesi geçersiz.")
        manifest = json.loads(archive.read(MANIFEST))
        if (
            not isinstance(manifest, dict) or manifest.get("schema") != SCHEMA
            or manifest.get("backend") != "not-connected"
            or not isinstance(manifest.get("files"), dict)
            or set(manifest["files"]) != names - {MANIFEST}
        ):
            raise ValueError("Web paketi bildirimi geçersiz.")
        files = {}
        for name, expected in manifest["files"].items():
            payload = archive.read(name)
            if not isinstance(expected, str) or not HEX64.fullmatch(expected) or digest(payload) != expected:
                raise ValueError(f"Web dosyası SHA-256 doğrulaması başarısız: {name}")
            files[name] = payload
        return files


def preview(files: dict[str, bytes], port: int) -> None:
    class StaticPreview(BaseHTTPRequestHandler):
        def log_message(self, *_args: object) -> None:
            # Preview never logs application requests or query contents.
            pass

        def serve(self, body: bool) -> None:
            host = f"127.0.0.1:{self.server.server_port}"
            origin = self.headers.get("Origin")
            status = 200
            try:
                url = urlsplit(self.path)
                name = "index.html" if url.path == "/" else url.path.lstrip("/")
            except ValueError:
                status, name = 400, ""
            if (self.headers.get("Host") != host or (origin and origin != f"http://{host}")
                    or self.headers.get("Sec-Fetch-Site") == "cross-site"):
                status = 403
            if status == 200 and (not self.path.startswith("/") or self.path.startswith("//") or name not in files):
                status = 404
            payload = files[name] if status == 200 else b""
            media_type = {
                ".js": "text/javascript", ".mjs": "text/javascript",
                ".webmanifest": "application/manifest+json",
            }.get(PurePosixPath(name).suffix, mimetypes.guess_type(name)[0] or "application/octet-stream")
            self.send_response(status)
            self.send_header("Content-Type", media_type)
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Cross-Origin-Resource-Policy", "same-origin")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; connect-src 'self'; object-src 'none'; "
                "base-uri 'none'; frame-ancestors 'none'; form-action 'none'; "
                "style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
                "media-src 'self' blob:; worker-src 'self' blob:",
            )
            self.send_header("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
            self.end_headers()
            if body and payload:
                self.wfile.write(payload)

        def do_GET(self) -> None:
            self.serve(True)

        def do_HEAD(self) -> None:
            self.serve(False)

    with ThreadingHTTPServer(("127.0.0.1", port), StaticPreview) as httpd:
        print(f"AURA statik önizleme (Core bağlı değil): http://127.0.0.1:{httpd.server_port}/", flush=True)
        httpd.serve_forever()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    pack = commands.add_parser("build", help="Tam commit'ten statik ZIP üret")
    pack.add_argument("--repo", type=Path, default=Path.cwd())
    pack.add_argument("--commit", required=True)
    pack.add_argument("--output", type=Path, required=True)
    pack.add_argument("--npm-cache", type=Path)
    inspect = commands.add_parser("verify", help="ZIP içindeki dosya hash'lerini doğrula")
    inspect.add_argument("--bundle", type=Path, required=True)
    serve = commands.add_parser("preview", help="API erişimi olmadan yerel statik önizleme")
    serve.add_argument("--bundle", type=Path, required=True)
    serve.add_argument("--port", type=int, default=5280)
    args = parser.parse_args()
    try:
        if args.command == "build":
            value = build(args.repo, args.commit, args.output, args.npm_cache and args.npm_cache.resolve())
            print(f"AURA web ZIP SHA-256: {value}")
        else:
            files = read_bundle(args.bundle)
            if args.command == "verify":
                print(f"AURA web paketi doğrulandı: {len(files)} dosya; Core bağlı değil.")
            else:
                if not 0 <= args.port <= 65535:
                    raise ValueError("Port 0–65535 arasında olmalı.")
                preview(files, args.port)
    except KeyboardInterrupt:
        if args.command != "preview":
            raise
    except (OSError, ValueError, BadZipFile, subprocess.SubprocessError) as error:
        parser.exit(2, f"AURA web paketi: {error}\n")


if __name__ == "__main__":
    main()
