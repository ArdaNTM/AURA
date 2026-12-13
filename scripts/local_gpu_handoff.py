"""Private, explicitly approved one-job handoff to AURA's local Ollama worker."""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import hashlib
import hmac
import io
import json
import os
from pathlib import Path
import re
import secrets
import stat
import subprocess
import sys

from local_gpu_worker import INPUT_LIMIT, SHA, TAG, WorkerError, job, number, unique_pairs

REQUEST = "request.json"
RESULT = "result.json"
LIMIT = 256 * 1024
WORKER = Path(__file__).resolve().with_name("local_gpu_worker.py")


def encode(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n").encode()


def digest(payload):
    return hashlib.sha256(payload).hexdigest()


def require(condition, reason):
    if not condition:
        raise WorkerError(reason)


@contextmanager
def directory(path):
    path = path.absolute()
    require(path == path.resolve(), "İş dizini bağlantı olmadan açılmalı.")
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        info = os.fstat(fd)
        require(info.st_uid == os.getuid() and stat.S_IMODE(info.st_mode) == 0o700,
                "İş dizini bu Linux hesabına ait ve 0700 izinli olmalı.")
        yield fd
    finally:
        os.close(fd)


def read_at(fd, name, limit):
    with os.fdopen(os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd), "rb") as stream:
        info = os.fstat(stream.fileno())
        require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid() and info.st_nlink == 1
                and stat.S_IMODE(info.st_mode) == 0o600 and 0 < info.st_size <= limit,
                "İş dosyası özel, tek bağlantılı ve boyut sınırında olmalı.")
        body = stream.read(limit + 1)
        require(0 < len(body) == info.st_size <= limit, "İş dosyası okunurken değişti.")
        return body


def write_once(fd, name, value):
    body = encode(value)
    temporary = ".aura-" + secrets.token_hex(16)
    with os.fdopen(os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                           0o600, dir_fd=fd), "wb") as stream:
        try:
            stream.write(body)
            stream.flush()
            os.fsync(stream.fileno())
            # Hard link reserves the fixed result name without replacing a file.
            os.link(temporary, name, src_dir_fd=fd, dst_dir_fd=fd, follow_symlinks=False)
        finally:
            os.unlink(temporary, dir_fd=fd)
    os.fsync(fd)
    return digest(body)


def present(fd, name):
    try:
        os.stat(name, dir_fd=fd, follow_symlinks=False)
        return True
    except FileNotFoundError:
        return False


def pin(value):
    if not SHA.fullmatch(value) or value == "0" * 64:
        raise argparse.ArgumentTypeError("Tam ve sıfır olmayan SHA-256 gerekli.")
    return value


def run(args, fd, *, lease_fd=None):
    import fcntl

    # Linux releases the directory lock on process exit; it cannot get stale.
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        raise WorkerError("Bu dizindeki iş zaten çalışıyor.") from None
    require(not present(fd, RESULT), "Bu iş için sonuç zaten var; yeni iş dizini kullan.")
    raw = read_at(fd, REQUEST, INPUT_LIMIT)
    require(hmac.compare_digest(digest(raw), args.request_sha256), "İş onaylanan özetle eşleşmedi.")
    clean = encode({"message": job(io.BytesIO(raw))})
    require(TAG.fullmatch(args.model) and "cloud" not in re.split(r"[:._-]", args.model),
            "Yerel model için sabit ad:etiket gerekli.")
    argv = [sys.executable, "-IB", str(WORKER), "--model", args.model, "--digest", args.model_sha256,
            "--port", str(args.port), "--timeout", str(args.timeout)]
    if args.warmup:
        argv.append("--warmup")
    for key in ("min_vram_mib", "max_vram_mib", "context", "max_tokens"):
        if (value := getattr(args, key, None)) is not None:
            argv.extend(("--" + key.replace("_", "-"), str(value)))
    # The worker is this app's fixed, versioned sibling, never selected by the request.
    # Keep the same open-file description in the fixed worker. If its
    # parent is killed during inference, this still owns the kernel lease
    # until that bounded worker process exits.
    inherited_lease = () if lease_fd is None else (lease_fd,)
    result = subprocess.run(argv, input=clean, capture_output=True, timeout=args.timeout + 2,
                            pass_fds=inherited_lease, env={"PATH": os.defpath, "LANG": "C.UTF-8"})
    require(result.returncode == 0 and 0 < len(result.stdout) <= LIMIT, "Yerel GPU işi tamamlanamadı.")
    reply = json.loads(result.stdout, object_pairs_hook=unique_pairs)
    require(isinstance(reply, dict) and set(reply) == {
                "ok", "text", "finish_reason", "ollama_reported_gpu_mib", "ollama_reported_gpu_peak_sample_mib"}
            and reply["ok"] is True and isinstance(reply["text"], str) and reply["text"].strip()
            and isinstance(reply["finish_reason"], str) and reply["finish_reason"] in {"stop", "length"}
            and type(reply["ollama_reported_gpu_mib"]) is int and reply["ollama_reported_gpu_mib"] > 0
            and type(reply["ollama_reported_gpu_peak_sample_mib"]) is int
            and reply["ollama_reported_gpu_peak_sample_mib"] >= reply["ollama_reported_gpu_mib"],
            "Yerel GPU işinin yanıtı doğrulanamadı.")
    sha = write_once(fd, RESULT, {"schema": "aura.local-gpu-result.v1",
                                  "request_sha256": args.request_sha256, "model": args.model,
                                  "model_sha256": args.model_sha256, "reply": reply})
    return {"status": "local_result_ready", "request_sha256": args.request_sha256,
            "result_sha256": sha}


def main():
    parser = argparse.ArgumentParser(description="AURA: tek yerel GPU işi hazırla, onayla ve sonucu al.")
    sub = parser.add_subparsers(dest="action", required=True)
    for name in ("prepare", "run", "read"):
        entry = sub.add_parser(name)
        entry.add_argument("--directory", type=Path, required=True)
        if name != "prepare":
            entry.add_argument("--request-sha256", type=pin, required=True)
        if name == "run":
            entry.add_argument("--model", required=True)
            entry.add_argument("--model-sha256", type=pin, required=True)
            entry.add_argument("--port", type=number(1, 65535), default=11434)
            entry.add_argument("--timeout", type=number(1, 120), default=45)
            entry.add_argument("--warmup", action="store_true")
        if name == "read":
            entry.add_argument("--result-sha256", type=pin, required=True)
    args = parser.parse_args()
    require(sys.platform == "linux", "Bu işlem Linux ya da WSL2 gerektirir.")
    with directory(args.directory) as fd:
        if args.action == "prepare":
            output = {"status": "local_request_ready",
                      "request_sha256": write_once(fd, REQUEST, {"message": job(sys.stdin.buffer)})}
        elif args.action == "run":
            output = run(args, fd)
        else:
            body = read_at(fd, RESULT, LIMIT)
            require(hmac.compare_digest(digest(body), args.result_sha256), "Sonuç onaylanan özetle eşleşmedi.")
            output = json.loads(body, object_pairs_hook=unique_pairs)
            require(isinstance(output, dict) and output.get("schema") == "aura.local-gpu-result.v1"
                    and output.get("request_sha256") == args.request_sha256,
                    "Sonuç bu işe ait değil.")
    sys.stdout.buffer.write(encode(output))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except WorkerError as exc:
        print(str(exc), file=sys.stderr)
        raise SystemExit(2) from None
    except (OSError, ValueError, RecursionError, subprocess.SubprocessError):
        print("Yerel GPU aktarımı tamamlanamadı; iş dosyalarını ve izinlerini kontrol et.", file=sys.stderr)
        raise SystemExit(2) from None
