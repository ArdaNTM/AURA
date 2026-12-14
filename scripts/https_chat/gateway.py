"""TLS-only, conversation-only gateway; no Owner, tools, or generic proxy."""
from __future__ import annotations

import argparse
import asyncio
from collections import OrderedDict
from contextlib import closing, contextmanager
import http.client
import io
import mimetypes
import os
from hashlib import sha256
from ipaddress import IPv4Address
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import secrets
import ssl
import stat
import struct
import sys
import threading
import time
import zlib

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent))
from aura_device_chat import ConversationError, _SERVICE_KEY, _port, _unique_pairs, _KEY_HEADER, _ROUTE, ask, private_binding

DEVICE_KEY = re.compile(r"aura-web-[A-Za-z0-9_-]{43}")
DIGEST = re.compile(r"[0-9a-f]{64}")
ASSETS = {"/": ("index.html", "text/html"), "/chat.js": ("chat.js", "text/javascript")}
MAX_BODY = 17000
SAVED_ROUTES = {"/chat/saved/list", "/chat/saved/save", "/chat/saved/delete", "/chat/saved/replace"}
TASK_ROUTES = {"/chat/tasks/" + operation for operation in ("list", "create", "create-list", "set-list-status", "complete", "reopen", "rename", "delete")}
DEVICE_SESSIONS_ROUTE = "/chat/device-sessions/list"
DEVICE_LOGOUT_ROUTE = "/chat/device-sessions/revoke-current"
TASK_LIMIT = 64
TASK_BATCH_LIMIT = 12
TASK_BYTES = 48000
SNIPPET_ID = re.compile(r"[0-9a-f]{32}")
SAVED_LIMIT = 24
SAVED_BYTES = 440000
MAX_CLIP_BYTES = 8192
MAX_SELECTED_CLIPS = 3
CORE_BODY_BYTES = 24 * 1024
VOICE_STATUS = "/chat/voice/status"
VOICE_SYNTH = "/chat/voice/synthesize"
VOICE_ROUTES = {VOICE_STATUS, VOICE_SYNTH}
TRANSCRIPTION_STATUS = "/chat/voice/transcribe-status"
TRANSCRIPTION = "/chat/voice/transcribe"
WHISPER_TERMS_HEADER = "X-AURA-Whisper-Terms"
VISION_STATUS = "/chat/vision/status"
VISION = "/chat/vision/describe"
MAX_VISION = 2 * 1024 * 1024
MAX_VISION_TEXT = 3000
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
MAX_TRANSCRIPTION = 480044
MAX_TRANSCRIPT_BYTES = 4000
MAX_VOICE_TEXT = 800
MAX_VOICE_AUDIO = 4 * 1024 * 1024


DEVICE_PATH = "/cihaz"
DEVICE_MANIFEST_PATH = "/cihaz.webmanifest"
DEVICE_PCM_WORKLET_PATH = "/aura-pcm-worklet.js"
_STOCK_MANIFEST_LINK = re.compile(rb'<link rel="manifest" href="(?:\./|/)?aura\.webmanifest"\s*/?>')


def canonical_vision_png(raw: bytes | bytearray) -> bytes:
    """Bounded, lossless subset of PNG as produced by a browser canvas."""
    if not raw.startswith(PNG_MAGIC) or len(raw) > MAX_VISION:
        raise ValueError("Invalid image")
    offset, header, pixels, row, height = len(PNG_MAGIC), None, bytearray(), 0, 0
    started, ended, kind = False, False, None
    for _ in range(512):
        if len(raw) - offset < 12:
            break
        size, kind = struct.unpack_from(">I4s", raw, offset)
        end = offset + 12 + size
        if end > len(raw) or not re.fullmatch(rb"[A-Za-z]{4}", kind) or kind[2:3].islower():
            raise ValueError("Invalid PNG chunk")
        body = raw[offset + 8:end - 4]
        if zlib.crc32(body, zlib.crc32(kind)) != struct.unpack_from(">I", raw, end - 4)[0]:
            raise ValueError("Invalid PNG checksum")
        offset = end
        if kind == b"IHDR" and header is None:
            if size != 13:
                raise ValueError("Invalid PNG header")
            width, height, bits, color, compression, filtering, interlaced = struct.unpack(">IIBBBBB", body)
            if (not 1 <= width <= 1024 or not 1 <= height <= 1024
                    or bits != 8 or color not in (2, 6) or any((compression, filtering, interlaced))):
                raise ValueError("Unsupported PNG dimensions or encoding")
            row = width * (3 if color == 2 else 4) + 1
            header = bytes(body)
        elif header is None:
            raise ValueError("Missing PNG header")
        elif kind == b"IDAT" and not ended:
            started = True
            pixels.extend(body)
        elif kind == b"IEND" and started and not size and offset == len(raw):
            break
        elif kind[0:1].islower() and kind not in {b"acTL", b"fcTL", b"fdAT", b"tRNS"}:
            ended |= started  # Reject non-contiguous IDAT; discard metadata.
        else:
            raise ValueError("Unsupported PNG chunk")
    else:
        raise ValueError("Too many PNG chunks")
    if header is None or not pixels or kind != b"IEND" or offset != len(raw):
        raise ValueError("Incomplete PNG")
    codec = zlib.decompressobj()
    try:
        raster = codec.decompress(pixels, row * height + 1)
    except zlib.error as exc:
        raise ValueError("Invalid PNG compression") from exc
    if (len(raster) != row * height or not codec.eof or codec.unused_data or codec.unconsumed_tail
            or any(raster[index] > 4 for index in range(0, len(raster), row))):
        raise ValueError("Invalid PNG raster")
    def chunk(name: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + name + data + struct.pack(">I", zlib.crc32(data, zlib.crc32(name)))
    # Rebuild the validated compressed image without arbitrary metadata or extra streams.
    canonical = PNG_MAGIC + chunk(b"IHDR", header) + chunk(b"IDAT", bytes(pixels)) + chunk(b"IEND", b"")
    if len(canonical) > MAX_VISION:
        raise ValueError("Image too large")
    return canonical


def device_app_assets(index: bytes):
    """Give the device app a separate identity; never install the legacy root."""
    index, count = _STOCK_MANIFEST_LINK.subn(
        b'<link rel="manifest" href="/cihaz.webmanifest" />', index
    )
    if count != 1:
        raise ValueError("Web paketinin manifest bağlantısı doğrulanamadı.")
    manifest = {
        "id": DEVICE_PATH,
        "start_url": DEVICE_PATH,
        "scope": DEVICE_PATH,
        "name": "AURA Cihaz Sohbeti",
        "short_name": "AURA Cihaz",
        "lang": "tr",
        "display": "standalone",
        "background_color": "#080d16",
        "theme_color": "#080d16",
        "icons": [
            {
                "src": f"/app-icons/aura-{size}.png",
                "sizes": f"{size}x{size}",
                "type": "image/png",
                "purpose": "any maskable",
            }
            for size in (192, 512)
        ],
    }
    return {
        DEVICE_PATH: (index, "text/html"),
        DEVICE_MANIFEST_PATH: (json.dumps(manifest, ensure_ascii=False).encode(), "application/manifest+json"),
    }


def load_stock(bundle: Path, expected_digest: str, expected_commit: str, *, device_microphone=False):
    """Reuse the paired Web artifact verifier and serve an immutable snapshot."""
    sys.path.insert(0, str(ROOT.parents[1] / "core" / "deployment" / "oci"))
    from oci_a1_web_bundle import HEX40, MANIFEST, MAX_BUNDLE, read_bundle
    from zipfile import ZipFile, BadZipFile
    if not DIGEST.fullmatch(expected_digest) or not HEX40.fullmatch(expected_commit):
        raise ValueError("Sabit Web paketi kimliği gerekli.")
    with os.fdopen(os.open(bundle, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW), "rb") as source:
        metadata = os.fstat(source.fileno())
        limit = MAX_BUNDLE + 2 * 1024 * 1024
        if not stat.S_ISREG(metadata.st_mode) or not 1 <= metadata.st_size <= limit:
            raise ValueError("Sınırlı normal Web ZIP dosyası gerekli.")
        payload = source.read(limit + 1)
    if len(payload) > limit or not hmac.compare_digest(sha256(payload).hexdigest(), expected_digest):
        raise ValueError("Web paketi özeti uyuşmuyor.")
    try:
        files = read_bundle(io.BytesIO(payload))
        with ZipFile(io.BytesIO(payload)) as archive:
            if json.loads(archive.read(MANIFEST)).get("commit") != expected_commit:
                raise ValueError("Web paketi commit kimliği uyuşmuyor.")
    except (BadZipFile, UnicodeError, RecursionError, RuntimeError) as error:
        raise ValueError("Web arşivi doğrulanamadı.") from error
    if not any(re.fullmatch(r"assets/DeviceChat-[A-Za-z0-9_-]+\.js", name) for name in files):
        raise ValueError("Derlenmiş AURA cihaz görünümü bulunamadı.")
    result = device_app_assets(files["index.html"])
    result["/aura.webmanifest"] = (files["aura.webmanifest"], "application/manifest+json")
    if device_microphone:
        worklet = files.get(DEVICE_PCM_WORKLET_PATH[1:])
        if not worklet or len(worklet) > 32768:
            raise ValueError("Doğrulanmış mikrofon işleyicisi bulunamadı.")
        result[DEVICE_PCM_WORKLET_PATH] = (worklet, "text/javascript")
    for name, body in files.items():
        if not name.startswith(("assets/", "app-icons/")):
            continue
        mime = "text/javascript" if name.endswith((".js", ".mjs")) else mimetypes.guess_type(name)[0]
        if mime:
            result["/" + name] = (body, mime)
    return result


def private_bytes(path: Path) -> bytes:
    # Only the gateway service user may read or replace its configuration.
    flags = os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW
    with os.fdopen(os.open(path, flags), "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise ValueError("Özel yapılandırma dosyası gerekli.")
        data = stream.read(8193)
    if len(data) > 8192:
        raise ValueError("Yapılandırma çok büyük.")
    return data


SESSION_ID = re.compile(r"[a-z0-9][a-z0-9_-]{0,47}")
SESSION_FIELDS = {"device", "digest", "expires"}
MAX_LIFETIME = 7 * 86400


def session_registry(path: Path):
    return parse_session_registry(json.loads(private_bytes(path), object_pairs_hook=_unique_pairs))


def parse_session_registry(values):
    if not isinstance(values, dict) or set(values) != {"version", "account", "sessions"}:
        raise ValueError("Sürüm 1 cihaz kaydı gerekli.")
    account, sessions = values["account"], values["sessions"]
    if (type(values["version"]) is not int or values["version"] != 1
            or not isinstance(account, str) or not SESSION_ID.fullmatch(account)
            or not isinstance(sessions, list) or len(sessions) > 32):
        raise ValueError("Cihaz kaydı geçersiz.")
    devices, digests = set(), set()
    for entry in sessions:
        if not isinstance(entry, dict) or set(entry) != SESSION_FIELDS:
            raise ValueError("Cihaz kaydı geçersiz.")
        device, digest, valid_until = (entry["device"], entry["digest"], entry["expires"])
        if (not isinstance(device, str) or not SESSION_ID.fullmatch(device) or device in devices
                or not isinstance(digest, str) or not DIGEST.fullmatch(digest) or digest in digests
                or type(valid_until) is not int or not 1 <= valid_until <= 2**53 - 1):
            raise ValueError("Cihaz kaydı geçersiz.")
        devices.add(device)
        digests.add(digest)
    return values


def allowed(path: Path, key: str) -> bool:
    if DEVICE_KEY.fullmatch(key) is None:
        return False
    try:
        # Legacy allowlists are supported without silently extending an
        # expired v1 token. They must be explicitly replaced by the operator.
        values = json.loads(private_bytes(path), object_pairs_hook=_unique_pairs)
        digest = sha256(key.encode("ascii")).hexdigest()
        if isinstance(values, dict) and set(values) == {"device_sha256"}:
            entries = values["device_sha256"]
            return (isinstance(entries, list) and len(entries) <= 32
                    and all(isinstance(item, str) and DIGEST.fullmatch(item) for item in entries)
                    and any(hmac.compare_digest(digest, item) for item in entries))
        import time

        registry = parse_session_registry(values)
        now = int(time.time())
        return any(now < item["expires"] and hmac.compare_digest(digest, item["digest"])
                   for item in registry["sessions"])
    except (OSError, ValueError, RecursionError):
        return False


def active_account(path: Path, key: str):
    """Only live v1 sessions confer an account; legacy keys confer chat only."""
    if not DEVICE_KEY.fullmatch(key):
        return None
    try:
        registry = session_registry(path)
        digest = sha256(key.encode("ascii")).hexdigest()
        if any(time.time() < item["expires"] and hmac.compare_digest(digest, item["digest"])
               for item in registry["sessions"]):
            return registry["account"]
    except (OSError, ValueError, RecursionError):
        pass
    return None


def visible_device_sessions(path: Path, key: str):
    """Only public labels and expiry of the current live v1 account."""
    if not DEVICE_KEY.fullmatch(key):
        return None
    try:
        registry = session_registry(path)
        key_digest = sha256(key.encode("ascii")).hexdigest()
        now = time.time()
        rows = [
            {"device": entry["device"], "expires": entry["expires"],
             "current": hmac.compare_digest(key_digest, entry["digest"])}
            for entry in registry["sessions"] if now < entry["expires"]
        ]
        if not any(row["current"] for row in rows):
            return None
        if active_account(path, key) != registry["account"]:
            return None
        return sorted(rows, key=lambda row: (not row["current"], row["device"]))
    except (OSError, ValueError, RecursionError):
        return None


def open_saved_dir(path, *, dir_fd=None):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=dir_fd)
    metadata = os.fstat(fd)
    if metadata.st_uid != os.getuid() or stat.S_IMODE(metadata.st_mode) != 0o700:
        os.close(fd)
        raise ValueError("Sohbet kayıtları için 0700 izinli özel dizin gerekir.")
    return fd


def saved_read(directory, name, *, tasks=False):
    try:
        raw = saved_raw(directory, name, tasks=tasks)
    except FileNotFoundError:
        return []
    return saved_decode(raw, tasks=tasks)


def saved_raw(directory, name, *, tasks=False):
    byte_limit = TASK_BYTES if tasks else SAVED_BYTES
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
    with os.fdopen(fd, "rb") as source:
        info = os.fstat(source.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                or info.st_nlink != 1 or stat.S_IMODE(info.st_mode) != 0o600):
            raise ValueError("Özel kayıt dosyası gerekli.")
        return source.read(byte_limit + 1)


def saved_decode(raw, *, tasks=False):
    byte_limit, row_limit = (TASK_BYTES, TASK_LIMIT) if tasks else (SAVED_BYTES, SAVED_LIMIT)
    if len(raw) > byte_limit:
        raise ValueError("Kayıt çok büyük.")
    rows = json.loads(raw, object_pairs_hook=_unique_pairs)
    if not isinstance(rows, list) or len(rows) > row_limit:
        raise ValueError("Kayıt geçersiz.")
    ids = set()
    for row in rows:
        fields = {"id", "title", "completed"} if tasks else {"id", "message", "answer"}
        if (not isinstance(row, dict) or set(row) != fields
                or not isinstance(row["id"], str) or not SNIPPET_ID.fullmatch(row["id"])
                or row["id"] in ids):
            raise ValueError("Kayıt geçersiz.")
        ids.add(row["id"])
        if tasks:
            if not task_title(row["title"]) or type(row["completed"]) is not bool:
                raise ValueError("Görev kaydı geçersiz.")
        elif not snippet_text(row["message"], 4000) or not snippet_text(row["answer"], 12000):
            raise ValueError("Kayıt geçersiz.")
    return rows


def snippet_text(text, limit):
    return isinstance(text, str) and bool(text.strip()) and len(text.encode("utf-8")) <= limit


def task_title(title):
    return snippet_text(title, 640) and title == title.strip() and len(title) <= 160 and title.isprintable()


def new_task_list(rows, titles):
    """Check under the same account write lock; a repeat never adds duplicates."""
    if len(rows) + len(titles) > TASK_LIMIT or set(titles) & {row["title"] for row in rows}:
        return None
    return [{"id": secrets.token_hex(16), "title": title, "completed": False} for title in titles]


def saved_write(directory, name, rows, *, tasks=False):
    raw = json.dumps(rows, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if len(raw) > (TASK_BYTES if tasks else SAVED_BYTES):
        raise ValueError("Kayıt çok büyük.")
    temporary = (".task-" if tasks else ".snippet-") + secrets.token_hex(16)
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=directory)
    try:
        with os.fdopen(fd, "wb") as target:
            target.write(raw)
            target.flush()
            os.fsync(target.fileno())
        os.replace(temporary, name, src_dir_fd=directory, dst_dir_fd=directory)
        os.fsync(directory)
    finally:
        try:
            os.unlink(temporary, dir_fd=directory)
        except FileNotFoundError:
            pass


def publish_session_key(output, key):
    """Create one private file without following links or replacing any target."""
    path = output.absolute()
    parent = path.parent
    if not path.name or parent.resolve(strict=True) != parent:
        raise ValueError("Anahtar yolu 0700 izinli özel bir dizinde olmalı.")
    directory = open_saved_dir(parent)
    temporary = ".aura-device-key-" + secrets.token_hex(16)
    published = False
    try:
        fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=directory)
        try:
            with os.fdopen(fd, "wb") as file:
                file.write(key.encode("ascii") + b"\n")
                file.flush()
                os.fsync(file.fileno())
            os.link(temporary, path.name, src_dir_fd=directory, dst_dir_fd=directory, follow_symlinks=False)
            published = True
        finally:
            os.unlink(temporary, dir_fd=directory)
        os.fsync(directory)
    except BaseException:
        try:
            if published:
                os.unlink(path.name, dir_fd=directory)
                os.fsync(directory)
        finally:
            os.close(directory)
        raise
    return directory, path.name


@contextmanager
def session_write_lock(path):
    """Serialize device self-revocation and Owner commands with one private flock."""
    import fcntl

    parent = path.parent
    if parent.resolve(strict=True) != parent:
        raise ValueError("Özel kayıt dizini bağlantı olmamalı.")
    info = parent.stat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700:
        raise ValueError("Cihaz kayıt dizini bu hesaba ait ve 0700 kipli olmalı.")
    lock = parent / (path.name + ".lock")
    fd = os.open(lock, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    with os.fdopen(fd, "wb") as lease:
        ls = os.fstat(lease.fileno())
        if not stat.S_ISREG(ls.st_mode) or ls.st_uid != os.getuid() or ls.st_nlink != 1 or ls.st_mode & 0o077:
            raise ValueError("Özel kayıt kilidi geçersiz.")
        fcntl.flock(lease, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def write_session_snapshot(stream, registry):
    payload = (json.dumps(registry, separators=(",", ":"), sort_keys=True) + "\n").encode("ascii")
    if len(payload) > 8192:
        raise ValueError("Cihaz kaydı çok büyük.")
    stream.write(payload)
    stream.flush()
    os.fsync(stream.fileno())


def fsync_session_directory(parent):
    directory = os.open(parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def revoke_current_session(path, key):
    """A device can revoke only the exact live credential it presented."""
    from tempfile import NamedTemporaryFile

    if not DEVICE_KEY.fullmatch(key):
        return False
    path = path.absolute()
    parent = path.parent
    digest = sha256(key.encode("ascii")).hexdigest()
    with session_write_lock(path):
        # Re-read after acquiring the lock: a rotation of this device label
        # must not let an old request remove the newly issued credential.
        registry = session_registry(path)
        now = time.time()
        sessions = registry["sessions"]
        retained = [
            entry for entry in sessions
            if not (now < entry["expires"] and hmac.compare_digest(digest, entry["digest"]))
        ]
        if len(retained) == len(sessions):
            return False
        with NamedTemporaryFile(mode="wb", prefix=".aura-sessions-", dir=parent, delete=False) as out:
            staged = Path(out.name)
            try:
                write_session_snapshot(out, {**registry, "sessions": retained})
                os.replace(staged, path)
                fsync_session_directory(parent)
            finally:
                staged.unlink(missing_ok=True)
        return True


def retain_device_session(args):
    """Owner-local incident recovery: preview or atomically revoke every other credential."""
    from tempfile import NamedTemporaryFile

    path = args.registry.absolute()
    key_path = args.keep_key_file.absolute()
    if not SESSION_ID.fullmatch(args.keep_device) or key_path.parent.resolve(strict=True) != key_path.parent:
        raise ValueError("Cihaz veya özel anahtar yolu geçersiz.")
    with session_write_lock(path):
        key = private_bytes(key_path).decode("ascii").strip()
        if not DEVICE_KEY.fullmatch(key):
            raise ValueError("Cihaz anahtarı geçersiz.")
        digest = sha256(key.encode("ascii")).hexdigest()
        registry = session_registry(path)
        safe_until = time.time() + 60
        keep = next((entry for entry in registry["sessions"] if entry["device"] == args.keep_device
                     and entry["expires"] > safe_until and hmac.compare_digest(digest, entry["digest"])), None)
        if keep is None:
            raise ValueError("Saklanacak cihazın etkin anahtarı doğrulanamadı.")
        remove = sorted(entry["device"] for entry in registry["sessions"] if entry is not keep)
        if not remove:
            return {"status": "no_other_sessions", "keep_device": keep["device"], "revoke_count": 0}
        # Bind the reviewed list to the full record, including same-label
        # rotations and changes to account or expiry. Never print digests of keys.
        reviewed = json.dumps({"registry": registry, "keep_device": args.keep_device},
                              separators=(",", ":"), sort_keys=True).encode("ascii")
        proof = sha256(b"aura-device-retain-review-v1\0" + reviewed).hexdigest()
        if args.approve_sha256 is None:
            return {"status": "review_required", "keep_device": keep["device"], "revoke_devices": remove,
                    "review_sha256": proof}
        if not hmac.compare_digest(args.approve_sha256, proof):
            raise ValueError("Cihaz listesi değişti; yeni önizleme gerekli.")
        with NamedTemporaryFile(mode="wb", prefix=".aura-sessions-", dir=path.parent, delete=False) as out:
            staged = Path(out.name)
            try:
                write_session_snapshot(out, {**registry, "sessions": [keep]})
                os.replace(staged, path)
                fsync_session_directory(path.parent)
            finally:
                staged.unlink(missing_ok=True)
        return {"status": "other_sessions_revoked", "keep_device": keep["device"], "revoke_count": len(remove)}


def session_command(args):
    """Update an owner-private registry without exposing an HTTP admin route."""
    from tempfile import NamedTemporaryFile

    path = args.registry.absolute()
    parent = path.parent
    if not SESSION_ID.fullmatch(args.identity):
        raise ValueError("Kimlik küçük harf, sayı, alt çizgi veya tire olmalı.")
    output = args.key_file if args.command == "issue-session" else None
    if args.command == "issue-session" and output is None and not sys.stdout.isatty():
        raise ValueError("Yeni anahtar yalnızca etkileşimli terminalde gösterilir.")
    with session_write_lock(path):
        key = None
        if args.command == "init-sessions":
            registry = {"version": 1, "account": args.identity, "sessions": []}
        else:
            registry = session_registry(path)
            if args.command == "revoke-session":
                if not any(item["device"] == args.identity for item in registry["sessions"]):
                    raise ValueError("Cihaz kayıtlı değil.")
                registry["sessions"] = [item for item in registry["sessions"] if item["device"] != args.identity]
            else:
                now = int(time.time())
                if not 60 <= args.seconds <= MAX_LIFETIME:
                    raise ValueError("Süre 60–604800 saniye arasında olmalı.")
                registry["sessions"] = [item for item in registry["sessions"]
                                        if item["device"] != args.identity and item["expires"] > now]
                if len(registry["sessions"]) >= 32:
                    raise ValueError("En fazla 32 etkin cihaz oturumu olabilir.")
                key = "aura-web-" + secrets.token_urlsafe(32)
                registry["sessions"].append({"device": args.identity, "digest": sha256(key.encode("ascii")).hexdigest(),
                                             "expires": now + args.seconds})
        with NamedTemporaryFile(mode="wb", prefix=".aura-sessions-", dir=parent, delete=False) as out:
            staged = Path(out.name)
            delivery = None
            preserve_key = False
            try:
                write_session_snapshot(out, registry)
                if output is not None:
                    delivery = publish_session_key(output, key)
                if args.command == "init-sessions":
                    os.link(staged, path, follow_symlinks=False)
                else:
                    # An interrupted rename may already have activated this
                    # key. Never delete its only copy after attempting the swap.
                    preserve_key = True
                    os.replace(staged, path)
                fsync_session_directory(parent)
            finally:
                try:
                    if delivery is not None:
                        directory, name = delivery
                        try:
                            if not preserve_key:
                                os.unlink(name, dir_fd=directory)
                                os.fsync(directory)
                        finally:
                            os.close(directory)
                finally:
                    staged.unlink(missing_ok=True)
        if output is not None:
            print("Cihaz anahtarı özel dosyada oluşturuldu.")
        elif key is not None:
            print("Cihaz sohbet anahtarı:", key)
        else:
            print("Cihaz kaydı güncellendi.")
    return 0


def verify_private_certificate(server_context, cert, address, *, ca=None):
    """Prove the IP SAN against the configured key/cert using no socket."""
    client_context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    client_context.hostname_checks_common_name = False
    if ca is None:
        # Trust the explicitly supplied certificate as the probe anchor. This
        # only checks this operator-selected certificate, not browser trust.
        client_context.verify_flags |= ssl.VERIFY_X509_PARTIAL_CHAIN
    client_context.load_verify_locations(cafile=str(ca or cert))
    client_in, client_out, server_in, server_out = (ssl.MemoryBIO() for _ in range(4))
    client = client_context.wrap_bio(client_in, client_out, server_hostname=address)
    server = server_context.wrap_bio(server_in, server_out, server_side=True)
    ready = set()
    for _ in range(12):
        for endpoint, output, peer in ((client, client_out, server_in), (server, server_out, client_in)):
            if endpoint not in ready:
                try:
                    endpoint.do_handshake()
                    ready.add(endpoint)
                except ssl.SSLWantReadError:
                    pass
            if data := output.read():
                peer.write(data)
        if len(ready) == 2:
            if ("IP Address", address) not in client.getpeercert().get("subjectAltName", ()):
                raise ValueError("TLS sertifikasında seçili özel IPv4 için IP SAN gerekli.")
            return
    raise ValueError("Seçili özel IPv4 için çevrimdışı TLS sertifika denetimi tamamlanamadı.")


PG_NAME = re.compile(r"[a-z][a-z0-9_]{0,62}")


def postgres_task_config(path):
    info = path.lstat()
    if stat.S_IMODE(info.st_mode) != 0o600 or info.st_nlink != 1:
        raise ValueError("Görev veritabanı girdisi tek bağlantılı 0600 kipli dosya olmalı.")
    config = json.loads(private_bytes(path), object_pairs_hook=_unique_pairs)
    if (not isinstance(config, dict) or set(config) != {"version", "port", "database", "user", "password"}
            or type(config["version"]) is not int or config["version"] != 1
            or type(config["port"]) is not int or not 1 <= config["port"] <= 65535
            or any(not isinstance(config[name], str) or not PG_NAME.fullmatch(config[name])
                   for name in ("database", "user"))
            or not isinstance(config["password"], str) or not 24 <= len(config["password"]) <= 256
            or not config["password"].isascii() or not config["password"].isprintable()):
        raise ValueError("Görev veritabanı girdisi geçersiz.")
    return {key: value for key, value in config.items() if key != "version"}


class TaskSessionRevoked(Exception):
    """Raise inside a write transaction to roll back before commit."""


class DevicePostgres:
    """Shared bounded, same-host transport for explicit device data."""
    def __init__(self, path, *, check_ready=True):
        import asyncpg  # Uses the existing pinned Core dependency only in this profile.
        self.driver = asyncpg
        self.config = postgres_task_config(path)
        # Read-only startup proof. Administrators manage schema and passwords.
        if check_ready:
            asyncio.run(self.ready())

    async def connect(self):
        return await self.driver.connect(
            host="127.0.0.1", ssl=False, timeout=3, command_timeout=4,
            server_settings={"application_name": self.application_name, "statement_timeout": "3500",
                             "lock_timeout": "1500", "idle_in_transaction_session_timeout": "4000"},
            **self.config,
        )

    async def ready(self):
        try:
            connection = await self.connect()
            try:
                # The fixed role may use the table, not create schema objects.
                if not await connection.fetchval(
                    "SELECT bool_and(has_table_privilege($1::text, permission)) "
                    "FROM unnest($2::text[]) AS permission", self.table, self.privileges,
                ):
                    raise ValueError("Cihaz veritabanında gerekli tablo izinleri yok.")
                await connection.execute(self.schema_probe)
            finally:
                await connection.close(timeout=2)
        except (self.driver.PostgresError, self.driver.InterfaceError, OSError, TimeoutError):
            raise ValueError("Yerel cihaz veritabanına bağlanılamadı veya tablo hazır değil.") from None

    @classmethod
    async def lock_account(cls, connection, account):
        await connection.execute(
            "SELECT pg_advisory_xact_lock(hashtextextended($1, 0))",
            cls.lock_namespace + account,
        )


def reviewed_task_status_rows(rows, reviews, completed):
    """Match the whole review to one locked, account-scoped snapshot."""
    by_id = {row["id"]: row for row in rows}
    matched = [by_id.get(review["id"]) for review in reviews]
    if any(row is None or row["title"] != review["title"] or row["completed"] is completed
           for row, review in zip(matched, reviews, strict=True)):
        return None
    return matched


class PostgresTasks(DevicePostgres):
    application_name = "aura_device_tasks"
    table = "aura_device.tasks_v1"
    privileges = ["SELECT", "INSERT", "UPDATE", "DELETE"]
    schema_probe = "SELECT id, title, completed FROM aura_device.tasks_v1 LIMIT 0"
    lock_namespace = "aura-device-tasks-v1:"

    async def snapshot(self, connection, account):
        items = await connection.fetch(
            "SELECT id, title, completed FROM aura_device.tasks_v1 "
            "WHERE account = $1 ORDER BY created_at, id LIMIT 65", account,
        )
        rows = [dict(item) for item in items]
        if len(rows) > TASK_LIMIT or any(
            not isinstance(row["id"], str) or not SNIPPET_ID.fullmatch(row["id"])
            or not task_title(row["title"]) or DEVICE_KEY.search(row["title"]) or _SERVICE_KEY.search(row["title"])
            or type(row["completed"]) is not bool for row in rows
        ):
            raise ValueError("Görev kayıtları sınır veya şema dışında.")
        return rows

    async def apply(self, account, operation, data, authorized):
        try:
            connection = await self.connect()
            try:
                async with connection.transaction():
                    if operation != "list":
                        # Only one writer may check the per-account count and
                        # mutate. Unrelated accounts do not share this lock.
                        await self.lock_account(connection, account)
                    if not authorized():
                        return 401, None
                    rows = await self.snapshot(connection, account)
                    if not authorized():
                        return 401, None
                    if operation == "list":
                        return 200, rows
                    if operation == "create":
                        if len(rows) >= TASK_LIMIT:
                            return 409, None
                        entry = {"id": secrets.token_hex(16), "title": data["title"], "completed": False}
                        await connection.execute(
                            "INSERT INTO aura_device.tasks_v1 (account, id, title) VALUES ($1, $2, $3)",
                            account, entry["id"], entry["title"],
                        )
                        if not authorized():
                            raise TaskSessionRevoked
                        return 200, [*rows, entry]
                    if operation == "create-list":
                        entries = new_task_list(rows, data["titles"])
                        if entries is None:
                            return 409, None
                        # Pin row order explicitly: PostgreSQL's statement timestamp
                        # is the same for all rows in a transaction.
                        await connection.execute(
                            "INSERT INTO aura_device.tasks_v1 (account, id, title, created_at) "
                            "SELECT $1, batch.id, batch.title, clock.base + batch.position * INTERVAL '1 microsecond' "
                            "FROM unnest($2::text[], $3::text[]) WITH ORDINALITY AS batch(id, title, position) "
                            "CROSS JOIN (SELECT GREATEST(statement_timestamp(), MAX(created_at)) AS base "
                            "FROM aura_device.tasks_v1 WHERE account = $1) AS clock",
                            account, [entry["id"] for entry in entries], [entry["title"] for entry in entries],
                        )
                        updated = await self.snapshot(connection, account)
                        if not authorized():
                            raise TaskSessionRevoked
                        return 200, updated
                    if operation == "set-list-status":
                        completed = data["completed"]
                        matched = reviewed_task_status_rows(rows, data["reviews"], completed)
                        if matched is None:
                            return 409, None
                        updated = await connection.fetch(
                            "UPDATE aura_device.tasks_v1 AS t SET completed = $4 "
                            "FROM unnest($2::text[], $3::text[]) AS picked(id, title) "
                            "WHERE t.account = $1 AND t.id = picked.id AND t.title = picked.title "
                            "AND t.completed <> $4 RETURNING t.id",
                            account, [row["id"] for row in matched], [row["title"] for row in matched], completed,
                        )
                        if {row["id"] for row in updated} != {row["id"] for row in matched}:
                            raise ValueError("Görev grubunun tamamı güncellenemedi.")
                        if not authorized():
                            raise TaskSessionRevoked
                        for row in matched:
                            row["completed"] = completed
                        return 200, rows
                    item = next((row for row in rows if row["id"] == data["id"]), None)
                    if item is None:
                        return 404, None
                    if operation in {"complete", "reopen"}:
                        completed = operation == "complete"
                        await connection.execute(
                            "UPDATE aura_device.tasks_v1 SET completed = $3 WHERE account = $1 AND id = $2",
                            account, data["id"], completed,
                        )
                        item["completed"] = completed
                    elif operation == "rename":
                        if item["title"] != data["previous_title"]:
                            return 409, None
                        await connection.execute(
                            "UPDATE aura_device.tasks_v1 SET title = $3 WHERE account = $1 AND id = $2",
                            account, data["id"], data["title"],
                        )
                        item["title"] = data["title"]
                    elif operation == "delete":
                        await connection.execute(
                            "DELETE FROM aura_device.tasks_v1 WHERE account = $1 AND id = $2",
                            account, data["id"],
                        )
                        rows.remove(item)
                    if not authorized():
                        raise TaskSessionRevoked
                    return 200, rows
            finally:
                await connection.close(timeout=2)
        except TaskSessionRevoked:
            return 401, None
        except (self.driver.PostgresError, self.driver.InterfaceError, OSError, TimeoutError, ValueError):
            return 503, None


def valid_pg_clip(row):
    return (
        isinstance(row["id"], str) and SNIPPET_ID.fullmatch(row["id"])
        and snippet_text(row["message"], 4000) and snippet_text(row["answer"], 12000)
        and not any(DEVICE_KEY.search(row[field]) or _SERVICE_KEY.search(row[field]) for field in ("message", "answer"))
    )


def replace_saved_clip(rows, data):
    """Return a new immutable clip; stale IDs never resolve to edited text."""
    index = next((i for i, row in enumerate(rows) if row["id"] == data["id"]), None)
    if index is None:
        return 409, None
    item = {"id": secrets.token_hex(16), "message": data["message"], "answer": data["answer"]}
    updated = [*rows[:index], item, *rows[index + 1:]]
    if any(row["id"] == item["id"] for row in rows) or len(
            json.dumps(updated, ensure_ascii=False, separators=(",", ":")).encode("utf-8")) > SAVED_BYTES:
        return 409, None
    return 200, (updated, item)


class PostgresClips(DevicePostgres):
    application_name = "aura_device_clips"
    table = "aura_device.saved_clips_v1"
    privileges = ["SELECT", "INSERT", "DELETE"]
    schema_probe = "SELECT id, message, answer FROM aura_device.saved_clips_v1 LIMIT 0"
    lock_namespace = "aura-device-clips-v1:"

    async def snapshot(self, connection, account):
        items = await connection.fetch(
            "SELECT id, message, answer FROM aura_device.saved_clips_v1 "
            "WHERE account = $1 ORDER BY created_at, id LIMIT 25", account,
        )
        rows = [dict(item) for item in items]
        if (len(rows) > SAVED_LIMIT or any(not valid_pg_clip(row) for row in rows)
                or len(json.dumps(rows, ensure_ascii=False, separators=(",", ":")).encode()) > SAVED_BYTES):
            raise ValueError("Kayıtlar sınır veya şema dışında.")
        return rows

    async def apply(self, account, operation, data, authorized):
        try:
            connection = await self.connect()
            try:
                async with connection.transaction():
                    if operation in {"save", "delete", "replace"}:
                        await self.lock_account(connection, account)
                    if not authorized():
                        return 401, None
                    rows = await self.snapshot(connection, account)
                    if not authorized():
                        return 401, None
                    if operation == "lookup":
                        selected = {row["id"]: row for row in rows}
                        ids = data["ids"]
                        return (200, [selected[i] for i in ids]) if all(i in selected for i in ids) else (404, None)
                    if operation == "list":
                        return 200, rows
                    if operation == "save":
                        entry = {"id": secrets.token_hex(16), **data}
                        serialized = json.dumps([*rows, entry], ensure_ascii=False, separators=(",", ":")).encode()
                        if len(rows) >= SAVED_LIMIT or len(serialized) > SAVED_BYTES:
                            return 409, None
                        await connection.execute(
                            "INSERT INTO aura_device.saved_clips_v1 (account, id, message, answer) VALUES ($1, $2, $3, $4)",
                            account, entry["id"], entry["message"], entry["answer"],
                        )
                    elif operation == "replace":
                        status, replacement = replace_saved_clip(rows, data)
                        if status != 200:
                            return status, None
                        _, item = replacement
                        timestamp = await connection.fetchval(
                            "DELETE FROM aura_device.saved_clips_v1 WHERE account = $1 AND id = $2 "
                            "RETURNING created_at", account, data["id"],
                        )
                        if timestamp is None:
                            return 409, None
                        await connection.execute(
                            "INSERT INTO aura_device.saved_clips_v1 (account, id, message, answer, created_at) "
                            "VALUES ($1, $2, $3, $4, $5)",
                            account, item["id"], item["message"], item["answer"], timestamp,
                        )
                    elif operation == "delete":
                        if not any(row["id"] == data["id"] for row in rows):
                            return 404, None
                        await connection.execute(
                            "DELETE FROM aura_device.saved_clips_v1 WHERE account = $1 AND id = $2",
                            account, data["id"],
                        )
                    else:
                        raise ValueError("Geçersiz kayıt işlemi.")
                    if not authorized():
                        raise TaskSessionRevoked
                    return 200, None
            finally:
                await connection.close(timeout=2)
        except TaskSessionRevoked:
            return 401, None
        except (self.driver.PostgresError, self.driver.InterfaceError, OSError, TimeoutError, ValueError):
            return 503, None


def select_stock_scope(stock, private_origin=None):
    if private_origin is not None:
        # The origin only comes from the fixed, parsed RFC1918 IPv4 and
        # validated integer. Never derive it from request headers.
        marker = ('<meta name="aura-device-origin" content="' + private_origin + '" />').encode("ascii")
        index, kind = stock[DEVICE_PATH]
        target = b'<link rel="manifest" href="/cihaz.webmanifest" />'
        if index.count(target) != 1:
            raise ValueError("Özel ağ cihaz görünümü doğrulanamadı.")
        stock[DEVICE_PATH] = (index.replace(target, target + marker, 1), kind)
        stock.pop("/aura.webmanifest", None)
    return stock


class Gateway(ThreadingHTTPServer):
    daemon_threads = True
    def __init__(self, address, context, *, peer_network=None):
        self.stock_assets = {}
        self.peer_network = peer_network
        super().__init__(address, Handler)
        self.context = context
        self.slots = threading.BoundedSemaphore(16)
        self.inference = threading.BoundedSemaphore(1)
        self.voice_audio = False
        self.vision_image = False
        self.vision_slot = threading.BoundedSemaphore(1)
        self.transcription_audio = False
        self.device_microphone = False
        self.transcription_slot = threading.BoundedSemaphore(1)
        self.voice_inference = threading.BoundedSemaphore(1)
        self.voice_replies = OrderedDict()
        self.voice_lock = threading.Lock()

    def verify_request(self, request, client_address):
        if self.peer_network is not None and IPv4Address(client_address[0]) not in self.peer_network:
            return False
        return self.slots.acquire(blocking=False)

    def process_request_thread(self, request, client_address):
        try:
            request.settimeout(4)
            with self.context.wrap_socket(request, server_side=True) as conn:
                # The fixed upstream client has its own inference timeout.
                self.finish_request(conn, client_address)
        except (OSError, ValueError):
            pass
        finally:
            self.shutdown_request(request)
            self.slots.release()

    def handle_error(self, request, client_address):
        pass


# Require visible next-sentence context; ambiguous punctuation stays in
# the normal completed-reply path. Only one early segment per voice turn.
EARLY_SENTENCE = re.compile(
    r"^([^\W_][^.!?\n]{17,174}?(?:[!?]|(?<=[^\W\d_]{4})\.))\s+(?=[A-ZÇĞİÖŞÜ])",
    re.UNICODE,
)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def start_response(self, code, kind, size=None, *, microphone_page=False, microphone_ready=False, terms_ready=False):
        self.send_response(code)
        if size is not None:
            self.send_header("Content-Length", str(size))
        else:
            self.send_header("Connection", "close")
            self.close_connection = True
        for k, v in {
            "Content-Type": kind if kind == "audio/wav" else kind + "; charset=utf-8",
            "Cache-Control": "no-store",
            "Strict-Transport-Security": "max-age=31536000",
            "Referrer-Policy": "no-referrer",
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "default-src 'none'; script-src 'self'; connect-src 'self'; "
                                       "style-src 'self'; img-src 'self'; font-src 'self'; manifest-src 'self'; "
                                       + ("media-src 'self' blob:; " if self.server.voice_audio and self.path == DEVICE_PATH else "")
                                       + "base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
            "Permissions-Policy": ("camera=(), microphone=(self), geolocation=()" if microphone_page
                                   else "camera=(), microphone=(), geolocation=()"),
        }.items():
            self.send_header(k, v)
        if microphone_ready:
            self.send_header("X-AURA-Device-Microphone", "1")
        if terms_ready:
            self.send_header(WHISPER_TERMS_HEADER, "1")
        self.end_headers()

    def send_data(self, code, payload, kind="application/json", *, microphone_page=False, microphone_ready=False, terms_ready=False):
        self.start_response(code, kind, len(payload), microphone_page=microphone_page,
                            microphone_ready=microphone_ready, terms_ready=terms_ready)
        self.wfile.write(payload)

    def send_event(self, event):
        self.wfile.write((json.dumps(event, ensure_ascii=False, separators=(",", ":")) + "\n").encode())
        self.wfile.flush()

    def stream(self, key, message, *, account=None, clips=None, voice_short=False, voice_context=None, speak_early=False):
        opened = False
        held = ""
        secrets_ = (key, self.server.core_key)
        total_bytes = total_chars = 0
        spoken = []
        early = ""
        completed = False
        receipt = None

        def filtered(text, *, flush=False):
            nonlocal held, early, receipt
            held += text
            for secret in secrets_:
                held = held.replace(secret, "[gizli anahtar]")
            keep = 0
            if not flush:
                for secret in secrets_:
                    for n in range(1, min(len(secret) - 1, len(held)) + 1):
                        if held.endswith(secret[:n]):
                            keep = max(keep, n)
            out = held[:-keep] if keep else held
            held = held[-keep:] if keep else ""
            if out:
                if self.server.voice_audio:
                    spoken.append(out)
                self.send_event({"delta": out})
                if speak_early and not early and not flush:
                    prefix = "".join(spoken).lstrip()
                    match = EARLY_SENTENCE.match(prefix)
                    if match:
                        candidate = match[1]
                        if (not DEVICE_KEY.search(candidate) and not _SERVICE_KEY.search(candidate)
                                and all(secret not in candidate for secret in secrets_)):
                            early = candidate
                            receipt = self.voice_reply(key, early)
                            if receipt is not None:
                                self.send_event({"speech": early})

        def authorized():
            return (self.device_allowed(key) if account is None
                    else active_account(self.server.devices, key) == account)

        try:
            payload = {"message": message}
            if voice_short:
                payload["reply_style"] = "voice_short"
                if voice_context is not None:
                    payload["voice_context"] = voice_context
            if clips:
                if len(clips) == 1:
                    payload["saved_clip"] = clips[0]
                else:
                    payload["saved_clips"] = clips
            body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode()
            if len(body) > CORE_BODY_BYTES:
                self.fail(422)
                return
            if not authorized():
                self.fail(401)
                return
            with closing(http.client.HTTPConnection("127.0.0.1", self.server.core_port, timeout=35)) as upstream:
                upstream.request("POST", _ROUTE, body, {
                    _KEY_HEADER: self.server.core_key,
                    "Content-Type": "application/json",
                    "Accept": "application/x-ndjson",
                    "Accept-Encoding": "identity",
                })
                with upstream.getresponse() as response:
                    if response.status != 200:
                        self.fail(response.status if response.status in {413, 422, 429} else 503)
                        return
                    if (response.getheader("Content-Type", "").split(";", 1)[0].strip().lower()
                            != "application/x-ndjson"
                            or response.getheader("Content-Encoding", "identity") != "identity"):
                        self.fail(503)  # Old Core: no replay or transport downgrade.
                        return
                    if not authorized():
                        self.fail(401)
                        return
                    self.start_response(200, "application/x-ndjson")
                    opened = True
                    while raw := response.readline(65537):
                        if not authorized():
                            self.send_event({"error": "authorization_revoked"})
                            return
                        total_bytes += len(raw)
                        if len(raw) > 65536 or not raw.endswith(b"\n") or total_bytes > 262144:
                            raise ValueError("Invalid stream size")
                        obj = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_pairs)
                        if not isinstance(obj, dict):
                            raise ValueError("Invalid event")
                        if set(obj) == {"delta"} and isinstance(obj["delta"], str) and obj["delta"]:
                            delta = obj["delta"]
                            delta.encode("utf-8")
                            total_chars += len(delta)
                            if total_chars > 8000:
                                raise ValueError("Invalid text size")
                            filtered(delta)
                        elif obj == {"done": True} and obj["done"] is True:
                            filtered("", flush=True)
                            if self.server.voice_audio:
                                full = "".join(spoken).strip()
                                if receipt is not None:
                                    rest = full[len(early):].strip()
                                    if self.extend_voice_receipt(key, receipt, full, rest) and rest:
                                        self.send_event({"speech": rest})
                                else:
                                    self.voice_reply(key, full)
                            self.send_event({"done": True})
                            completed = True
                            return
                        elif obj == {"error": "response_truncated"}:
                            # Never flush a possible credential prefix at an
                            # incomplete terminal. Only normalize the error.
                            self.send_event({"error": "response_truncated"})
                            return
                        else:
                            raise ValueError("Core stream error")
                    raise ValueError("Missing completion")
        except (OSError, ValueError, RecursionError, http.client.HTTPException):
            # A disconnected browser can also make the error frame unwritable.
            try:
                if opened:
                    self.send_event({"error": "stream_interrupted"})
                else:
                    self.fail(503)
            except OSError:
                pass

        finally:
            if receipt is not None and not completed:
                session = sha256(key.encode("ascii")).digest()
                with self.server.voice_lock:
                    if self.server.voice_replies.get(session) is receipt:
                        self.server.voice_replies.pop(session, None)

    def extend_voice_receipt(self, key, receipt, full, rest):
        session = sha256(key.encode("ascii")).digest()
        account = active_account(self.server.devices, key)
        with self.server.voice_lock:
            if (self.server.voice_replies.get(session) is not receipt
                    or receipt[0] != account or receipt[1] <= time.monotonic()):
                return False
            for part in (full, rest):
                encoded = part.encode("utf-8")
                if 1 <= len(encoded) <= MAX_VOICE_TEXT:
                    receipt[2].add(sha256(encoded).digest())
            return 1 <= len(rest.encode("utf-8")) <= MAX_VOICE_TEXT

    def voice_reply(self, key, answer=None):
        """Retain only a bounded hash of this live device's completed answer."""
        session = sha256(key.encode("ascii")).digest()
        account = active_account(self.server.devices, key)
        with self.server.voice_lock:
            self.server.voice_replies.pop(session, None)
            now = time.monotonic()
            while self.server.voice_replies and next(iter(self.server.voice_replies.values()))[1] <= now:
                self.server.voice_replies.popitem(last=False)
            if account is not None and answer is not None:
                text = answer.strip().encode("utf-8")
                if 1 <= len(text) <= MAX_VOICE_TEXT:
                    receipt = (account, now + 300, {sha256(text).digest()})
                    self.server.voice_replies[session] = receipt
                    if len(self.server.voice_replies) > 32:
                        self.server.voice_replies.popitem(last=False)
                    return receipt
        return None

    def voice_request(self, key, raw):
        account = active_account(self.server.devices, key)
        if account is None:
            self.fail(401)
            return
        try:
            if len(raw) > 4096:
                raise ValueError("Invalid voice body length")
            data = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_pairs)
            if self.path == VOICE_STATUS:
                if data != {}:
                    raise ValueError("Invalid status body")
            else:
                if not isinstance(data, dict) or set(data) != {"text"} or not isinstance(data["text"], str):
                    raise ValueError("Invalid voice body")
                text = data["text"].strip()
                encoded = text.encode("utf-8")
                if (not 1 <= len(encoded) <= MAX_VOICE_TEXT or
                        DEVICE_KEY.search(text) or _SERVICE_KEY.search(text) or self.server.core_key in text):
                    raise ValueError("Invalid voice content")
        except (ValueError, RecursionError):
            self.fail(422)
            return

        def authorized():
            return active_account(self.server.devices, key) == account

        if self.path == VOICE_STATUS:
            available = False
            if self.server.voice_audio:
                try:
                    with closing(http.client.HTTPConnection("127.0.0.1", self.server.core_port, timeout=1)) as core:
                        core.request("GET", "/api/device/voice/status", headers={_KEY_HEADER: self.server.core_key})
                        with core.getresponse() as response:
                            available = response.status == 200 and json.loads(response.read(256)) == {"available": True}
                except (OSError, ValueError, http.client.HTTPException):
                    pass
            if authorized():
                self.reply(200, {"available": available})
            else:
                self.fail(401)
            return

        if not self.server.voice_audio:
            self.fail(404)
            return
        session = sha256(key.encode("ascii")).digest()
        with self.server.voice_lock:
            completed = self.server.voice_replies.get(session)
            match = completed is not None and any(hmac.compare_digest(d, sha256(encoded).digest()) for d in completed[2])
        if (completed is None or completed[0] != account or completed[1] <= time.monotonic()
                or not match):
            self.fail(409)
            return
        if not self.server.voice_inference.acquire(blocking=False):
            self.fail(429)
            return
        try:
            if not authorized():
                self.fail(401)
                return
            body = json.dumps({"text": text}, ensure_ascii=False).encode("utf-8")
            with closing(http.client.HTTPConnection("127.0.0.1", self.server.core_port, timeout=11)) as core:
                core.request("POST", "/api/device/voice/synthesize", body, {
                    _KEY_HEADER: self.server.core_key, "Content-Type": "application/json",
                    "Accept": "audio/wav", "Accept-Encoding": "identity",
                })
                with core.getresponse() as response:
                    length = response.getheader("Content-Length", "")
                    if (response.status != 200 or response.getheader("Content-Type") != "audio/wav"
                            or response.getheader("Content-Encoding", "identity") != "identity"
                            or re.fullmatch(r"[0-9]{1,7}", length) is None
                            or not 44 <= int(length) <= MAX_VOICE_AUDIO):
                        self.fail(response.status if response.status == 429 else 503)
                        return
                    audio = response.read(int(length))
                    if len(audio) != int(length) or audio[:4] != b"RIFF" or audio[8:12] != b"WAVE":
                        self.fail(503)
                        return
            if not authorized():
                self.fail(401)
                return
            with self.server.voice_lock:
                current = self.server.voice_replies.get(session)
            if current is not completed or completed[1] <= time.monotonic():
                self.fail(409)
                return
            self.send_data(200, audio, "audio/wav")
        except (OSError, ValueError, http.client.HTTPException):
            self.fail(503)
        finally:
            self.server.voice_inference.release()

    def reply(self, code, payload, *, microphone_ready=False, terms_ready=False):
        self.send_data(code, json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                       microphone_ready=microphone_ready, terms_ready=terms_ready)

    def fail(self, code):
        self.reply(code, {"error": "AURA sohbet isteği tamamlanamadı."})

    # Keep errors fixed even if the HTTP server rejects malformed syntax.
    def send_error(self, code, message=None, explain=None):
        self.fail(code)

    def device_allowed(self, key):
        if self.server.peer_network is not None:
            return active_account(self.server.devices, key) is not None
        return allowed(self.server.devices, key)

    def correct_host(self):
        return (self.headers.get_all("Host") == [self.server.host]
                and self.headers.get("Sec-Fetch-Site") not in {"cross-site", "same-site"}
                and not any(k.lower() == "forwarded" or k.lower().startswith("x-forwarded-")
                            for k in self.headers))

    def do_GET(self):
        if not self.correct_host():
            self.fail(403)
        elif self.path in self.server.stock_assets:
            asset = self.server.stock_assets[self.path]
            if self.path == DEVICE_PATH and getattr(self.server, "device_microphone", False):
                self.send_data(200, *asset, microphone_page=True)
            else:
                self.send_data(200, *asset)
        elif self.server.peer_network is not None or self.path not in ASSETS:
            self.fail(404)
        else:
            name, mime = ASSETS[self.path]
            self.send_data(200, (ROOT / name).read_bytes(), mime)

    def device_sessions(self, key, raw):
        try:
            if json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_pairs) != {}:
                raise ValueError()
        except (ValueError, RecursionError):
            self.fail(422)
            return
        if self.path == DEVICE_LOGOUT_ROUTE:
            if active_account(self.server.devices, key) is None:
                self.fail(401)
                return
            try:
                revoked = revoke_current_session(self.server.devices, key)
            except (OSError, ValueError, RecursionError):
                self.fail(503)
                return
            if revoked:
                if self.server.voice_audio:
                    self.voice_reply(key)
                self.reply(200, {"ok": True})
            else:
                self.fail(401)
            return
        rows = visible_device_sessions(self.server.devices, key)
        if rows is None:
            self.fail(401)
            return
        self.reply(200, {"devices": rows})

    def saved(self, key, raw):
        tasks = self.path in TASK_ROUTES
        directory = self.server.tasks_directory if tasks else self.server.saved_directory
        pg_store = self.server.pg_tasks if tasks else self.server.pg_clips
        if directory is None and pg_store is None:
            self.fail(404)
            return
        account = active_account(self.server.devices, key)
        if account is None:
            self.fail(401)
            return
        operation = self.path.rsplit("/", 1)[1]
        try:
            data = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_pairs)
            if not isinstance(data, dict):
                raise ValueError()
            if operation == "list" and data:
                raise ValueError()
            if operation in {"delete", "complete", "reopen"} and (
                    set(data) != {"id"} or not isinstance(data["id"], str) or not SNIPPET_ID.fullmatch(data["id"])):
                raise ValueError()
            if operation == "rename":
                if (set(data) != {"id", "title", "previous_title"} or not isinstance(data["id"], str)
                        or not SNIPPET_ID.fullmatch(data["id"]) or not task_title(data["previous_title"])):
                    raise ValueError()
            if operation in {"create", "rename"}:
                if ((operation == "create" and set(data) != {"title"}) or not task_title(data["title"])
                        or DEVICE_KEY.search(data["title"]) or _SERVICE_KEY.search(data["title"])
                        or self.server.core_key in data["title"]):
                    raise ValueError()
            if operation == "create-list":
                if (set(data) != {"titles"} or not isinstance(data["titles"], list)
                        or not 2 <= len(data["titles"]) <= TASK_BATCH_LIMIT
                        or any(not task_title(title) or DEVICE_KEY.search(title) or _SERVICE_KEY.search(title)
                               or self.server.core_key in title for title in data["titles"])
                        or len(set(data["titles"])) != len(data["titles"])):
                    raise ValueError()
            if operation == "set-list-status":
                if (set(data) != {"reviews", "completed"} or type(data["completed"]) is not bool
                        or not isinstance(data["reviews"], list)
                        or not 2 <= len(data["reviews"]) <= TASK_BATCH_LIMIT
                        or any(not isinstance(row, dict) or set(row) != {"id", "title"}
                               or not isinstance(row["id"], str) or not SNIPPET_ID.fullmatch(row["id"])
                               or not task_title(row["title"]) or DEVICE_KEY.search(row["title"])
                               or _SERVICE_KEY.search(row["title"]) or self.server.core_key in row["title"]
                               for row in data["reviews"])
                        or len({row["id"] for row in data["reviews"]}) != len(data["reviews"])):
                    raise ValueError()
            if operation in {"save", "replace"}:
                fields = {"message", "answer"}
                if operation == "replace":
                    fields.add("id")
                if (set(data) != fields
                        or (operation == "replace" and
                            (not isinstance(data["id"], str) or not SNIPPET_ID.fullmatch(data["id"])))
                        or not snippet_text(data["message"], 4000) or not snippet_text(data["answer"], 12000)
                        or any(DEVICE_KEY.search(part) or _SERVICE_KEY.search(part) or self.server.core_key in part
                               for part in (data["message"], data["answer"]))
                        or ((pg_store is not None or operation == "replace") and
                            any("\x00" in part for part in (data["message"], data["answer"])))):
                    raise ValueError()
        except (ValueError, RecursionError):
            self.fail(422)
            return
        if pg_store is not None:
            def authorized():
                return active_account(self.server.devices, key) == account
            status, records = asyncio.run(pg_store.apply(account, operation, data, authorized))
            if not authorized():
                self.fail(401)
            elif status != 200:
                self.fail(status)
            else:
                self.reply(200, {"tasks": records} if tasks else
                           {"snippets": records} if operation == "list" else {"ok": True})
            return
        # The operator opts into a dedicated private directory; serialize
        # writes even if two independent gateway processes use that directory.
        import fcntl
        with (self.server.tasks_lock if tasks else self.server.saved_lock):
            try:
                fcntl.flock(directory, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                self.fail(503)
                return
            try:
                if active_account(self.server.devices, key) != account:
                    self.fail(401)
                    return
                name = ("tasks-" if tasks else "") + sha256(account.encode("ascii")).hexdigest() + ".json"
                rows = saved_read(directory, name, tasks=tasks)
                if operation in {"save", "create"}:
                    if len(rows) >= (TASK_LIMIT if tasks else SAVED_LIMIT):
                        self.fail(409)
                        return
                    entry = {"id": secrets.token_hex(16), **data}
                    if tasks:
                        entry["completed"] = False
                    rows.append(entry)
                elif operation == "create-list":
                    entries = new_task_list(rows, data["titles"])
                    if entries is None:
                        self.fail(409)
                        return
                    rows.extend(entries)
                elif operation == "set-list-status":
                    matched = reviewed_task_status_rows(rows, data["reviews"], data["completed"])
                    if matched is None:
                        self.fail(409)
                        return
                    for row in matched:
                        row["completed"] = data["completed"]
                elif operation in {"complete", "reopen"}:
                    entry = next((row for row in rows if row["id"] == data["id"]), None)
                    if entry is None:
                        self.fail(404)
                        return
                    entry["completed"] = operation == "complete"
                elif operation == "rename":
                    entry = next((row for row in rows if row["id"] == data["id"]), None)
                    if entry is None:
                        self.fail(404)
                        return
                    if entry["title"] != data["previous_title"]:
                        self.fail(409)
                        return
                    entry["title"] = data["title"]
                elif operation == "replace":
                    status, replacement = replace_saved_clip(rows, data)
                    if status != 200:
                        self.fail(status)
                        return
                    rows, _ = replacement
                elif operation == "delete":
                    updated = [row for row in rows if row["id"] != data["id"]]
                    if len(updated) == len(rows):
                        self.fail(404)
                        return
                    rows = updated
                if active_account(self.server.devices, key) != account:
                    self.fail(401)
                    return
                if operation != "list":
                    saved_write(directory, name, rows, tasks=tasks)
            except (OSError, ValueError, RecursionError):
                self.fail(503)
                return
            finally:
                fcntl.flock(directory, fcntl.LOCK_UN)
        if active_account(self.server.devices, key) != account:
            self.fail(401)
            return
        self.reply(200, {"tasks": rows} if tasks else {"snippets": rows} if operation == "list" else {"ok": True})

    def read_clips(self, key, ids):
        """Resolve the entire selection from one live account snapshot, in request order."""
        import fcntl

        directory = self.server.saved_directory
        account = active_account(self.server.devices, key)
        if account is None:
            return 401, None, None
        if self.server.pg_clips is not None:
            def authorized():
                return active_account(self.server.devices, key) == account
            status, rows = asyncio.run(self.server.pg_clips.apply(account, "lookup", {"ids": ids}, authorized))
            if status != 200:
                return status, None, None
        else:
            if directory is None:
                return 404, None, None
            # A concurrent save, delete or backup may hold the shared directory.
            # Do not keep it locked while the model replies.
            with self.server.saved_lock:
                try:
                    fcntl.flock(directory, fcntl.LOCK_SH | fcntl.LOCK_NB)
                except OSError:
                    return 503, None, None
                try:
                    if active_account(self.server.devices, key) != account:
                        return 401, None, None
                    rows = saved_read(directory, sha256(account.encode("ascii")).hexdigest() + ".json")
                    selected = {row["id"]: row for row in rows}
                    if any(i not in selected for i in ids):
                        return 404, None, None
                    rows = [selected[i] for i in ids]
                except (OSError, ValueError, RecursionError):
                    return 503, None, None
                finally:
                    fcntl.flock(directory, fcntl.LOCK_UN)
        if active_account(self.server.devices, key) != account:
            return 401, None, None
        clips = [{"message": row["message"], "answer": row["answer"]} for row in rows]
        encoded = clips[0] if len(clips) == 1 else clips
        if (len(json.dumps(encoded, ensure_ascii=False, separators=(",", ":")).encode()) > MAX_CLIP_BYTES
                or any(DEVICE_KEY.search(part) or _SERVICE_KEY.search(part) or self.server.core_key in part
                       for clip in clips for part in clip.values())):
            return 422, None, None
        return 200, account, clips

    def reject_media(self, code, *, limit=8192):
        # Drain only a short, bounded rejected upload so TLS clients can read
        # the rejection. Never keep, parse, or forward any rejected media.
        lengths = self.headers.get_all("Content-Length", [])
        if (len(lengths) == 1 and re.fullmatch(r"[0-9]{1,7}", lengths[0]) is not None
                and 0 < (left := int(lengths[0])) <= limit and "Expect" not in self.headers
                and "Transfer-Encoding" not in self.headers):
            try:
                deadline = time.monotonic() + 0.25
                while left > 0 and (remaining := deadline - time.monotonic()) > 0:
                    self.connection.settimeout(remaining)
                    received = len(self.rfile.read1(min(65536, left)))
                    if received == 0:
                        break
                    left -= received
            except OSError:
                pass
            finally:
                self.connection.settimeout(4)
        self.fail(code)

    def media_request(self, *, vision=False):
        # Authenticate and reserve capacity before reading any selected media bytes.
        auth = self.headers.get_all("Authorization", [])
        key = auth[0][7:] if len(auth) == 1 and auth[0].startswith("Bearer ") else ""
        if not self.correct_host() or self.headers.get_all("Origin") != ["https://" + self.server.host]:
            self.reject_media(403)
            return
        account = active_account(self.server.devices, key) if DEVICE_KEY.fullmatch(key) else None
        if account is None:
            self.reject_media(401)
            return

        def authorized():
            return active_account(self.server.devices, key) == account

        status = self.path in {TRANSCRIPTION_STATUS, VISION_STATUS}
        mediatype = "image/png" if vision else "audio/wav"
        maximum = MAX_VISION if vision else MAX_TRANSCRIPTION
        enabled = self.server.vision_image if vision else self.server.transcription_audio
        slot = self.server.vision_slot if vision else self.server.transcription_slot
        limit = 32 if status else maximum
        content_length = self.headers.get_all("Content-Length", [])
        if (len(content_length) != 1 or re.fullmatch(r"[0-9]{1,7}" if vision else r"[0-9]{1,6}", content_length[0]) is None
                or not (1 if status else 46) <= int(content_length[0]) <= limit):
            self.reject_media(413)
            return
        length = int(content_length[0])
        if (self.headers.get_all("Content-Type") != ["application/json" if status else mediatype]
                or any(name in self.headers for name in ("Content-Encoding", "Transfer-Encoding", "Expect"))):
            self.reject_media(415)
            return
        terms = self.headers.get_all(WHISPER_TERMS_HEADER, [])
        if terms and (vision or status or len(terms) != 1
                      or not re.fullmatch(r"(?:[0-9a-f]{2}){1,160}", terms[0])):
            self.reject_media(422, limit=maximum)
            return
        if not status and not enabled:
            self.reject_media(404, limit=maximum)
            return
        if not status and not slot.acquire(blocking=False):
            self.reject_media(429, limit=maximum)
            return
        try:
            self.read_media(key, status, length, authorized, mediatype, enabled, vision, terms[0] if terms else None)
        finally:
            if not status:
                slot.release()

    def read_media(self, key, status, length, authorized, mediatype, enabled, vision, terms):
        raw = bytearray()
        try:
            deadline = time.monotonic() + 4
            while len(raw) < length:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError
                self.connection.settimeout(remaining)
                part = self.rfile.read1(min(65536, length - len(raw)))
                if not part:
                    raise ValueError("Incomplete media")
                raw.extend(part)
            if status and json.loads(raw, object_pairs_hook=_unique_pairs) != {}:
                raise ValueError("Invalid status body")
            if vision and not status:
                raw = canonical_vision_png(raw)
        except (ValueError, RecursionError, OSError):
            self.fail(422)
            return
        finally:
            self.connection.settimeout(4)
        if not authorized():
            self.fail(401)
            return
        if status and not enabled:
            self.reply(200, {"available": False})
            return
        try:
            with closing(http.client.HTTPConnection("127.0.0.1", self.server.core_port,
                                                    timeout=(8 if status else 110) if vision else (2 if status else 14))) as core:
                headers = {_KEY_HEADER: self.server.core_key, "Accept": "application/json",
                           "Accept-Encoding": "identity"}
                if vision:
                    headers["Content-Type"] = "application/json" if status else mediatype
                    core.request("POST", "/api/device/vision/status" if status else "/api/device/vision",
                                 b"{}" if status else raw, headers)
                elif status:
                    core.request("GET", "/api/device/voice/transcribe-status", headers=headers)
                else:
                    headers["Content-Type"] = mediatype
                    if terms:
                        headers[WHISPER_TERMS_HEADER] = terms
                    core.request("POST", "/api/device/voice/transcribe", raw, headers)
                with core.getresponse() as response:
                    if response.status != 200:
                        code = response.status if response.status in (413, 415, 422, 429) else 503
                        if not authorized():
                            self.fail(401)
                        elif status:
                            self.reply(200, {"available": False})
                        else:
                            self.fail(code)
                        return
                    acknowledged = not vision and [value for name, value in response.getheaders()
                                                   if name.lower() == WHISPER_TERMS_HEADER.lower()] == ["1"]
                    if terms and not acknowledged:
                        raise ValueError("Whisper terms unsupported")
                    # Core's JSON middleware explicitly adds the UTF-8 charset.
                    if (response.getheader("Content-Type", "").lower() not in
                            {"application/json", "application/json; charset=utf-8"}
                            or response.getheader("Content-Encoding", "identity") != "identity"):
                        raise ValueError("Unexpected internal content")
                    wire_limit = 64 if status else 4096 if vision else 25000
                    result = response.read(wire_limit + 1)
                    if len(result) > wire_limit:
                        raise ValueError("Reply size")
                    payload = json.loads(result, object_pairs_hook=_unique_pairs)
        except (OSError, ValueError, RecursionError, http.client.HTTPException):
            if not authorized():
                self.fail(401)
            elif status:
                self.reply(200, {"available": False})
            else:
                self.fail(503)
            return
        if not authorized():
            self.fail(401)
            return
        if status:
            available = isinstance(payload, dict) and set(payload) == {"available"} and payload["available"] is True
            self.reply(200, {"available": available},
                       microphone_ready=not vision and available and self.server.device_microphone,
                       terms_ready=available and acknowledged)
        else:
            name = "description" if vision else "text"
            text = payload.get(name) if isinstance(payload, dict) and set(payload) == {name} else None
            maximum = MAX_VISION_TEXT if vision else MAX_TRANSCRIPT_BYTES
            if (not isinstance(text, str) or len(text.encode("utf-8", errors="replace")) > maximum
                    or any(0xD800 <= ord(char) <= 0xDFFF for char in text)
                    or DEVICE_KEY.search(text) or _SERVICE_KEY.search(text) or key in text
                    or self.server.core_key in text):
                self.fail(503)
                return
            self.reply(200, {name: text}, terms_ready=bool(terms) and acknowledged)

    def do_POST(self):
        if self.path in {TRANSCRIPTION_STATUS, TRANSCRIPTION}:
            self.media_request()
            return
        if self.path in {VISION_STATUS, VISION}:
            self.media_request(vision=True)
            return
        length = self.headers.get_all("Content-Length", [])
        if (len(length) != 1 or re.fullmatch(r"[0-9]{1,5}", length[0]) is None
                or not 1 <= int(length[0]) <= MAX_BODY):
            self.fail(413)
            return
        if "Transfer-Encoding" in self.headers:
            self.fail(415)
            return
        auth = self.headers.get_all("Authorization", [])
        key = auth[0][7:] if len(auth) == 1 and auth[0].startswith("Bearer ") else ""
        rejected = None
        if not self.correct_host() or self.headers.get_all("Origin") != ["https://" + self.server.host]:
            rejected = 403
        elif self.path not in (SAVED_ROUTES | TASK_ROUTES | VOICE_ROUTES | {"/chat/reply", DEVICE_SESSIONS_ROUTE, DEVICE_LOGOUT_ROUTE}):
            rejected = 404
        elif not self.device_allowed(key):
            rejected = 401
        elif (self.headers.get_all("Content-Type") != ["application/json"]
              or "Content-Encoding" in self.headers):
            rejected = 415
        if rejected is not None:
            # Decide access before accepting content. Discard a bounded body
            # with a short deadline so closing TLS does not reset a valid
            # small client's error response due to unread input.
            self.connection.settimeout(0.25)
            try:
                self.rfile.read(int(length[0]))
            except (TimeoutError, OSError):
                pass
            self.fail(rejected)
            return
        try:
            raw = self.rfile.read(int(length[0]))
            if len(raw) != int(length[0]):
                raise ValueError("Incomplete body")
        except (ValueError, TimeoutError):
            self.fail(422)
            return
        if self.path in VOICE_ROUTES:
            self.voice_request(key, raw)
            return
        if self.path in {DEVICE_SESSIONS_ROUTE, DEVICE_LOGOUT_ROUTE}:
            self.device_sessions(key, raw)
            return
        if self.path in (SAVED_ROUTES | TASK_ROUTES):
            self.saved(key, raw)
            return
        if not self.server.inference.acquire(blocking=False):
            self.fail(429)
            return
        try:
            try:
                data = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_pairs)
                if (len(raw) != int(length[0]) or not isinstance(data, dict)
                        or set(data) not in ({"message"}, {"message", "saved_clip_id"}, {"message", "saved_clip_ids"}, {"message", "reply_style"}, {"message", "reply_style", "voice_context"}, {"message", "reply_style", "speak_early"}, {"message", "reply_style", "voice_context", "speak_early"})
                        or not isinstance(data["message"], str)
                        or not 1 <= len(data["message"].strip()) <= 4000):
                    raise ValueError("Invalid message")
                data["message"].encode("utf-8")
                voice_short = "reply_style" in data
                if voice_short and (
                    data["reply_style"] != "voice_short" or not self.server.device_microphone
                    or self.headers.get_all("Accept") != ["application/x-ndjson"]
                ):
                    raise ValueError("Invalid voice reply profile")
                speak_early = data.get("speak_early", False)
                if "speak_early" in data and speak_early is not True:
                    raise ValueError("Invalid early voice request")
                # Optional synthesis must not make text conversation unavailable.
                speak_early = speak_early and self.server.voice_audio
                voice_context = data.get("voice_context")
                if "voice_context" in data and (
                    not isinstance(voice_context, dict) or set(voice_context) != {"message", "answer"}
                    or any(not snippet_text(part, 400) or "\x00" in part
                           or DEVICE_KEY.search(part) or _SERVICE_KEY.search(part) or self.server.core_key in part
                           for part in voice_context.values())
                ):
                    raise ValueError("Invalid voice context")
                if voice_context:
                    for part in voice_context.values():
                        part.encode("utf-8")
                ids = None
                if "saved_clip_id" in data:
                    ids = [data["saved_clip_id"]]
                elif "saved_clip_ids" in data:
                    ids = data["saved_clip_ids"]
                    if not isinstance(ids, list):
                        raise ValueError("Invalid saved clip selection")
                if ids is not None and (
                    not 1 <= len(ids) <= MAX_SELECTED_CLIPS
                    or any(not isinstance(i, str) or not SNIPPET_ID.fullmatch(i) for i in ids)
                    or len(set(ids)) != len(ids)
                    or self.headers.get_all("Accept") != ["application/x-ndjson"]
                ):
                    raise ValueError("Invalid saved clip selection")
            except (ValueError, RecursionError, TimeoutError):
                self.fail(422)
                return
            if not self.device_allowed(key):
                self.fail(401)
                return
            if key in data["message"] or self.server.core_key in data["message"]:
                self.fail(422)
                return
            if self.server.voice_audio:
                self.voice_reply(key)
            if self.headers.get_all("Accept") == ["application/x-ndjson"]:
                account = clips = None
                if ids is not None:
                    status, account, clips = self.read_clips(key, ids)
                    if status != 200:
                        self.fail(status)
                        return
                self.stream(key, data["message"], account=account, clips=clips, voice_short=voice_short, voice_context=voice_context, speak_early=speak_early)
                return
            try:
                reply = ask(self.server.core_port, self.server.core_key, data["message"])
            except ConversationError:
                self.fail(503)
                return
            if not self.device_allowed(key):
                self.fail(401)
                return
            reply = reply.replace(key, "[gizli anahtar]").replace(self.server.core_key, "[gizli anahtar]")
            if self.server.voice_audio:
                self.voice_reply(key, reply)
            self.reply(200, {"reply": reply})
        finally:
            self.server.inference.release()


class Parser(argparse.ArgumentParser):
    def error(self, _message):
        self.exit(2, "Geçersiz seçenek. Yardım için --help kullan.\n")


def main():
    parser = Parser(description="İsteğe bağlı AURA HTTPS sohbet ağ geçidi")
    sub = parser.add_subparsers(dest="command", required=True, parser_class=Parser)
    for name, help_text in (
        ("init-sessions", "Özel v1 cihaz kaydı oluştur"),
        ("issue-session", "Bir cihaz için süreli anahtarı oluştur ya da yenile"),
        ("revoke-session", "Cihaz anahtarını iptal et"),
    ):
        command = sub.add_parser(name, help=help_text)
        command.add_argument("--registry", type=Path, required=True)
        command.add_argument("--account" if name == "init-sessions" else "--device",
                             dest="identity", required=True)
        if name == "issue-session":
            command.add_argument("--seconds", type=int, default=3600)
            command.add_argument("--key-file", type=Path,
                                 help="Anahtarı terminal yerine yeni bir 0600 kipli özel dosyaya yaz")
    retain = sub.add_parser("retain-session", help="İncele ve doğrulanan bir cihaz dışındaki oturumları iptal et")
    retain.add_argument("--registry", type=Path, required=True)
    retain.add_argument("--keep-device", required=True)
    retain.add_argument("--keep-key-file", type=Path, required=True)
    retain.add_argument("--approve-sha256")
    sub.add_parser("new-device", help="Yetkilendirilmemiş rastgele bir cihaz anahtarı üret")
    serve = sub.add_parser("serve")
    for flag in ("cert", "tls-key", "core-key-file", "devices"):
        serve.add_argument("--" + flag, required=True, type=Path)
    serve.add_argument("--port", type=_port, default=8443)
    serve.add_argument("--core-port", type=_port, default=8000)
    serve.add_argument("--stock-web-bundle", type=Path)
    serve.add_argument("--stock-web-sha256")
    serve.add_argument("--stock-web-commit")
    clip_store = serve.add_mutually_exclusive_group()
    clip_store.add_argument("--saved-chat-dir", type=Path)
    clip_store.add_argument("--saved-chat-postgres-config", type=Path)
    task_store = serve.add_mutually_exclusive_group()
    task_store.add_argument("--tasks-dir", type=Path)
    task_store.add_argument("--tasks-postgres-config", type=Path)
    serve.add_argument("--private-ip")
    serve.add_argument("--device-voice", action="store_true")
    serve.add_argument("--device-transcription", action="store_true")
    serve.add_argument("--device-vision", action="store_true")
    serve.add_argument("--device-microphone", action="store_true")
    serve.add_argument("--private-network")
    args = parser.parse_args()
    if args.command == "retain-session":
        try:
            if args.approve_sha256 is not None and not DIGEST.fullmatch(args.approve_sha256):
                raise ValueError("Geçersiz SHA-256")
            print(json.dumps(retain_device_session(args), sort_keys=True))
            return 0
        except (OSError, ValueError, RecursionError):
            parser.exit(2, "Diğer oturumlar iptal edilemedi; özel anahtarı, kayıt kilidini ve güncel önizleme özetini kontrol et.\n")
    if args.command in {"init-sessions", "issue-session", "revoke-session"}:
        try:
            return session_command(args)
        except (OSError, ValueError, RecursionError):
            parser.exit(2, "Cihaz işlemi yapılamadı; özel kayıt, kimlik veya süre geçersiz.\n")
    if args.command == "new-device":
        if not sys.stdout.isatty():
            parser.exit(2, "Cihaz anahtarı yalnızca terminalde gösterilir.\n")
        key = "aura-web-" + secrets.token_urlsafe(32)
        print("Cihaz anahtarı:", key)
        print("Cihaz izin listesine eklenecek SHA-256:", sha256(key.encode("ascii")).hexdigest())
        return 0
    directory = tasks_directory = pg_tasks = pg_clips = None
    try:
        if args.saved_chat_dir is not None:
            directory = open_saved_dir(args.saved_chat_dir)
        if args.tasks_dir is not None:
            tasks_directory = open_saved_dir(args.tasks_dir)
            if directory is not None and os.path.samestat(os.fstat(directory), os.fstat(tasks_directory)):
                raise ValueError("Görev ve sohbet kayıt dizinleri ayrı olmalı.")
        key = private_bytes(args.core_key_file).decode("ascii").strip()
        if not _SERVICE_KEY.fullmatch(key):
            raise ValueError("Ayrı sohbet anahtarı gerekli.")
        private_bytes(args.devices)
        private_bytes(args.tls_key)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.load_cert_chain(args.cert, args.tls_key)
        identities = (args.stock_web_bundle, args.stock_web_sha256, args.stock_web_commit)
        if any(value is not None for value in identities) and not all(identities):
            raise ValueError("Web paketi, SHA-256 ve commit birlikte gerekli.")
        bind, peers = private_binding(args.private_ip, args.private_network)
        if peers is not None:
            if not all(identities):
                raise ValueError("Özel ağda yalnız doğrulanmış cihaz Web paketi kullanılabilir.")
            session_registry(args.devices)
            verify_private_certificate(context, args.cert, bind)
        if args.device_microphone and (not args.device_transcription or not all(identities)):
            raise ValueError("Mikrofon için doğrulanmış cihaz Web paketi ve Türkçe yazıya çeviri gerekli.")
        if args.device_vision and not all(identities):
            raise ValueError("Görsel açıklama için doğrulanmış cihaz Web paketi gerekli.")
        stock = load_stock(*identities, device_microphone=args.device_microphone) if all(identities) else {}
        canonical = bind if args.port == 443 else f"{bind}:{args.port}"
        select_stock_scope(stock, "https://" + canonical if peers is not None else None)
        if args.device_voice or args.device_transcription or args.device_vision or args.tasks_postgres_config is not None or args.saved_chat_postgres_config is not None:
            session_registry(args.devices)
        if args.tasks_postgres_config is not None:
            pg_tasks = PostgresTasks(args.tasks_postgres_config)
        if args.saved_chat_postgres_config is not None:
            pg_clips = PostgresClips(args.saved_chat_postgres_config)
        with Gateway((bind, args.port), context, peer_network=peers) as gateway:
            gateway.saved_directory = directory
            gateway.saved_lock = threading.Lock()
            gateway.tasks_directory = tasks_directory
            gateway.pg_tasks = pg_tasks
            gateway.pg_clips = pg_clips
            gateway.tasks_lock = threading.Lock()
            gateway.stock_assets = stock
            gateway.voice_audio = args.device_voice
            gateway.transcription_audio = args.device_transcription
            gateway.vision_image = args.device_vision
            gateway.device_microphone = args.device_microphone
            gateway.host = canonical
            gateway.core_port, gateway.core_key, gateway.devices = args.core_port, key, args.devices
            path = DEVICE_PATH if peers is not None else "/"
            print(f"AURA HTTPS sohbeti: https://{gateway.host}{path}", flush=True)
            gateway.serve_forever()
    except KeyboardInterrupt:
        return 0
    except (ImportError, ValueError, OSError):
        parser.exit(2, "HTTPS ağ geçidi başlatılamadı; özel dosyaları ve sertifikayı kontrol et.\n")
    finally:
        if directory is not None:
            os.close(directory)
        if tasks_directory is not None:
            os.close(tasks_directory)


if __name__ == "__main__":
    sys.exit(main())
