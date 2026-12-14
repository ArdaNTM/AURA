"""Install a verified release into a new private local Ollama store, never a service."""
from __future__ import annotations

from contextlib import contextmanager, closing
import http.client
import hashlib
import json
import os
from pathlib import Path
import re
import signal
import stat
import subprocess
import tempfile
import time

import produce_gguf as produce

RECEIPT = "staged.json"
SHA = re.compile(r"[a-f0-9]{64}", re.ASCII)
BIND = re.compile(rb'Listening on 127\.0\.0\.1:([1-9][0-9]{0,4}) \(version [0-9.]+\)')
LAYER = re.compile(r"sha256:([a-f0-9]{64})", re.ASCII)
LIMIT = 64 * 1024


def require(condition, message):
    if not condition:
        raise produce.Invalid(message)


def folder(path):
    absolute = path.absolute()
    parent = produce.trusted_dir(absolute)
    info = parent.stat()
    require(parent == absolute and info.st_uid == os.getuid()
            and stat.S_IMODE(info.st_mode) == 0o700, "Bu hesaba ait yönlendirilmemiş 0700 dizin gerekli.")
    return parent


def store_path(root, choice):
    return folder(root) / choice["ollama_tag"].split(":", 1)[1]


def exact_summary(path, limit, content_root):
    require(path.resolve(strict=True) == path and path.is_relative_to(content_root),
            "Ollama deposu dosya sınırlarını aştı.")
    return produce.file_summary(path, limit)


def store_identity(store, choice):
    tag = choice["ollama_tag"].split(":", 1)[1]
    require(folder(store) == store, "Özel Ollama deposu gerekli.")
    legacy = store / "manifests"
    v2 = store / "manifests-v2"
    v2_enabled = v2.exists() or v2.is_symlink()
    if v2_enabled and legacy.exists():
        require(legacy.resolve(strict=True) == legacy and not any(legacy.iterdir()),
                "Özel Ollama deposunda beklenmeyen eski model var.")
    layout = v2 if v2_enabled else legacy
    domain = "ollama.com" if v2_enabled else "registry.ollama.ai"
    current = layout
    for component in (domain, "library", "aura-local", tag):
        require(current.resolve(strict=True) == current, "Ollama manifest dizini yönlendirilmiş.")
        with os.scandir(current) as entries:
            entry = next(entries, None)
            require(entry is not None and entry.name == component and next(entries, None) is None,
                    "Özel Ollama deposunda beklenmeyen model var.")
        current /= component
    if v2_enabled:
        # Ollama 0.40.x stores a relative link to its content-addressed
        # manifest blob. Do not follow arbitrary symlinks or resolve user paths.
        expected = re.fullmatch(r"\.\./\.\./\.\./\.\./blobs/sha256-([a-f0-9]{64})", os.readlink(current))
        require(expected is not None, "Ollama manifest bağlantısı geçersiz.")
        manifest_path = store / "blobs" / ("sha256-" + expected[1])
        pin = exact_summary(manifest_path, LIMIT, store)["sha256"]
        require(pin == expected[1], "Ollama içerik adresli manifest özeti uyuşmuyor.")
    else:
        manifest_path = current
        pin = exact_summary(manifest_path, LIMIT, store)["sha256"]
    manifest = produce.read_json(manifest_path, LIMIT, digest=pin)
    layers = manifest.get("layers")
    config = manifest.get("config")
    require(manifest.get("schemaVersion") == 2 and isinstance(config, dict)
            and isinstance(layers, list) and 1 <= len(layers) <= 24
            and all(isinstance(item, dict) for item in layers), "Ollama manifesti geçersiz.")
    weights = [x for x in layers if x.get("mediaType") == "application/vnd.ollama.image.model"]
    require(len(weights) == 1 and weights[0].get("digest") == "sha256:" + choice["gguf_sha256"],
            "İçe aktarılan GGUF model özetini korumadı.")
    digests = {manifest_path.name} if v2_enabled else set()
    for item in [config, *layers]:
        match = LAYER.fullmatch(item["digest"]) if isinstance(item.get("digest"), str) else None
        size = item.get("size")
        require(match is not None and type(size) is int and 0 < size <= produce.MAX_FILE,
                "Ollama blob tanımı geçersiz.")
        name = "sha256-" + match[1]
        blob = store / "blobs" / name
        require(exact_summary(blob, size, store) == {"bytes": size, "sha256": match[1]},
                "Ollama blob bütünlüğü doğrulanamadı.")
        digests.add(name)
    with os.scandir(store / "blobs") as entries:
        found = set()
        for entry in entries:
            require(entry.name in digests and entry.is_file(follow_symlinks=False),
                    "Özel Ollama deposunda beklenmeyen blob var.")
            found.add(entry.name)
        require(found == digests, "Özel Ollama deposu eksik.")
    return pin


def request(port, method, route, payload=None, *, timeout=10):
    with closing(http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)) as conn:
        conn.request(method, route, body=None if payload is None else json.dumps(payload),
                     headers={"Accept-Encoding": "identity", "Content-Type": "application/json"})
        with conn.getresponse() as rep:
            require(rep.status == 200 and rep.headers.get("Content-Encoding", "identity") == "identity",
                    "Yalıtılmış Ollama yerel isteği reddetti.")
            wire = rep.read(LIMIT + 1)
    require(len(wire) <= LIMIT, "Yalıtılmış Ollama yanıtı boyut sınırını aştı.")
    result = json.loads(wire)
    require(isinstance(result, dict) and not any(result.get(x) for x in ("error", "remote_model", "remote_host")),
            "Yalıtılmış Ollama yerel yanıtı geçersiz.")
    return result


@contextmanager
def local_daemon(binary, home, store):
    # Let the kernel select/bind the port inside the child. No port pre-pick
    # or inherited OLLAMA_HOST/credentials/proxy can redirect import.
    env = {"HOME": str(home), "PATH": "/usr/bin:/bin", "TMPDIR": str(home),
           "OLLAMA_HOST": "127.0.0.1:0", "OLLAMA_MODELS": str(store),
           "OLLAMA_NO_CLOUD": "1", "OLLAMA_NOPRUNE": "1",
           "OLLAMA_NUM_PARALLEL": "1", "OLLAMA_MAX_LOADED_MODELS": "1",
           "CUDA_VISIBLE_DEVICES": "-1", "ROCR_VISIBLE_DEVICES": "-1"}
    with tempfile.TemporaryFile(dir=home) as log:
        proc = subprocess.Popen([str(binary), "serve"], env=env, cwd=home, stdout=log,
                                stderr=log, stdin=subprocess.DEVNULL, start_new_session=True, umask=0o077)
        try:
            # pread does not move the shared writer offset, unlike seeking on
            # the open file description used by the child's stdout.
            deadline = time.monotonic() + 15
            while proc.poll() is None and time.monotonic() < deadline:
                if match := BIND.search(os.pread(log.fileno(), LIMIT, 0)):
                    port = int(match[1])
                    if 0 < port <= 65535:
                        live = request(port, "GET", "/api/tags")
                        if live == {"models": []} and proc.poll() is None:
                            break
                    raise produce.Invalid("Yeni Ollama deposu boş olarak doğrulanamadı.")
                time.sleep(0.10)
            else:
                raise produce.Invalid("Yalıtılmış yerel Ollama başlatılamadı.")
            yield port, {**env, "OLLAMA_HOST": f"127.0.0.1:{port}"}, proc
        finally:
            if proc.poll() is None:
                os.killpg(proc.pid, signal.SIGTERM)
                try:
                    proc.wait(8)
                except subprocess.TimeoutExpired:
                    os.killpg(proc.pid, signal.SIGKILL)
                    proc.wait(8)


def copy_input(path, output, digest):
    count = 0
    hashed = hashlib.sha256()
    with produce.open_regular(path, produce.MAX_FILE) as src, output.open("xb") as dst:
        while chunk := src.read(1024**2):
            count += len(chunk)
            require(count <= produce.MAX_FILE, "GGUF boyut sınırı aşıldı.")
            hashed.update(chunk)
            dst.write(chunk)
    require(hashed.hexdigest() == digest, "GGUF kopyası doğrulanamadı.")


def trusted_binary(binary, binary_digest):
    binary = binary.absolute()
    info = binary.lstat()
    require(binary.resolve(strict=True) == binary and info.st_uid in {0, os.getuid()}
            and bool(info.st_mode & stat.S_IXUSR) and not info.st_mode & 0o022
            and SHA.fullmatch(binary_digest) is not None
            and produce.file_summary(binary, 128 * 1024**2)["sha256"] == binary_digest,
            "Güvenilir Ollama yürütücüsünün sabit özeti doğrulanamadı.")
    return binary


def stage(root, choice, binary, binary_digest):
    root = folder(root)
    destination = store_path(root, choice)
    model_file = Path(choice["modelfile"]).parent / f'aura-qwen3-4b-{choice["quantization"]}.gguf'
    require(not (root.is_relative_to(model_file.parent) or model_file.parent.is_relative_to(root)),
            "Aktarım ve yeni Ollama deposu ayrı olmalı.")
    binary = trusted_binary(binary, binary_digest)
    directory_fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        require(not destination.exists() and not destination.is_symlink(),
                "Bu adayın deposu zaten var; üzerine yazılmadı.")
        with tempfile.TemporaryDirectory(prefix=".aura-ollama-", dir=root) as tmp:
            work = Path(tmp)
            saved, home = work / "candidate", work / "home"
            saved.mkdir(mode=0o700)
            home.mkdir(mode=0o700)
            model_store = saved / "models"
            model_store.mkdir(mode=0o700)
            copy_input(model_file, work / model_file.name, choice["gguf_sha256"])
            original = Path(choice["modelfile"])
            with produce.open_regular(original, LIMIT) as stream:
                script_bytes = stream.read(LIMIT + 1)
            require(len(script_bytes) <= LIMIT and hashlib.sha256(script_bytes).hexdigest() == choice["modelfile_sha256"],
                    "Modelfile kopyası doğrulanamadı.")
            raw = script_bytes.decode("ascii")
            ctx = re.search(r"(?m)^PARAMETER num_ctx ([0-9]{3,5})$", raw)
            require(ctx is not None and raw == produce.modelfile(model_file.name, int(ctx[1]))
                    and 256 <= int(ctx[1]) <= 32768, "Yerel Modelfile profili geçersiz.")
            script = work / "Modelfile"
            script.write_bytes(raw.encode("ascii"))
            with local_daemon(binary, home, model_store) as (port, env, proc):
                imported = subprocess.run([str(binary), "create", choice["ollama_tag"], "-f", str(script)],
                                          env=env, cwd=work, stdin=subprocess.DEVNULL,
                                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                          timeout=180, umask=0o077)
                require(imported.returncode == 0 and proc.poll() is None, "Yerel Ollama içe aktarımı başarısız.")
                local = request(port, "GET", "/api/tags").get("models")
                require(isinstance(local, list) and len(local) == 1 and isinstance(local[0], dict)
                        and local[0].get("name") == choice["ollama_tag"]
                        and isinstance(local[0].get("digest"), str)
                        and SHA.fullmatch(local[0]["digest"]) is not None,
                        "Yerel Ollama aday etiketi doğrulanamadı.")
                # No operator input, persistence or generation of a task.
                result = request(port, "POST", "/api/generate", {
                    "model": choice["ollama_tag"], "prompt": "Merhaba.",
                    "stream": False, "keep_alive": 0, "options": {"num_predict": 1, "temperature": 0},
                }, timeout=90)
                require(result.get("model") == choice["ollama_tag"] and result.get("done") is True
                        and result.get("done_reason") in {"length", "stop"}
                        and type(result.get("eval_count")) is int and result["eval_count"] == 1,
                        "Yerel aday ilk üretim kontrolünü geçmedi.")
                pin = local[0]["digest"]
            require(store_identity(model_store, choice) == pin, "Ollama API ve yerel manifest özeti uyuşmuyor.")
            production = {"schema": 1, "manifest_sha256": choice["manifest_sha256"],
                          "gguf_sha256": choice["gguf_sha256"], "quantization": choice["quantization"],
                          "ollama_tag": choice["ollama_tag"], "ollama_manifest_sha256": pin}
            produce.write_json(saved / RECEIPT, production)
            accepted_link = (model_store / "manifests-v2" / "ollama.com" / "library" / "aura-local"
                             / choice["ollama_tag"].split(":", 1)[1])
            for path in saved.rglob("*"):
                if path == accepted_link and path.is_symlink():
                    # store_identity already verified this fixed native link.
                    continue
                require(not path.is_symlink(), "Ollama beklenmeyen bir bağlantı oluşturdu.")
                if not path.is_dir():
                    with produce.open_regular(path, produce.MAX_FILE) as stream:
                        os.fsync(stream.fileno())
            for path in sorted((path for path in saved.rglob("*") if path.is_dir()),
                               key=lambda path: len(path.parts), reverse=True):
                produce.flush_directory(path)
            produce.flush_directory(saved)
            stage_fd = os.open(work, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            try:
                produce.rename_no_replace(stage_fd, saved.name, directory_fd, destination.name)
                os.fsync(directory_fd)
            finally:
                os.close(stage_fd)
    finally:
        os.close(directory_fd)
    return {"model_store": str(destination / "models"), **production}


def inspect(root, choice):
    saved = folder(store_path(root, choice))
    require({p.name for p in saved.iterdir()} == {RECEIPT, "models"}, "Ollama aday deposu değişmiş.")
    receipt = produce.read_json(saved / RECEIPT, LIMIT)
    models = saved / "models"
    pin = store_identity(models, choice)
    expected = {"schema": 1, "manifest_sha256": choice["manifest_sha256"],
                "gguf_sha256": choice["gguf_sha256"], "quantization": choice["quantization"],
                "ollama_tag": choice["ollama_tag"], "ollama_manifest_sha256": pin}
    require(receipt == expected, "Yerel Ollama aday makbuzu eşleşmiyor.")
    return {"model_store": str(models), **expected}
