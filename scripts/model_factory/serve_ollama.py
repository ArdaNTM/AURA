"""Run one selected, independently staged model in an expendable loopback store."""
from __future__ import annotations

from collections import deque
from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import shutil
import signal
import stat
import subprocess
import tempfile
from threading import Thread
import time

from stage_ollama import BIND, LIMIT, folder, request, require, store_identity, trusted_binary

# Linux FICLONE; the copy fallback still never shares a writable inode.
_FICLONE = 0x40049409


class StopServing(BaseException):
    def __init__(self, signum):
        self.signum = signum


@contextmanager
def foreground_signals():
    signals = (signal.SIGTERM, signal.SIGINT, signal.SIGHUP)

    def stop(signum, _frame):
        # Once cleanup begins subsequent signals must not interrupt it.
        for sig in signals:
            signal.signal(sig, signal.SIG_IGN)
        raise StopServing(signum)

    handlers = {sig: signal.signal(sig, stop) for sig in signals}
    try:
        yield
    finally:
        for sig, prior in handlers.items():
            signal.signal(sig, prior)


def private_copy(src, dst):
    with os.fdopen(os.open(src, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as source:
        require(stat.S_ISREG(os.fstat(source.fileno()).st_mode), "Yerel model dosyası değişmiş.")
        with open(dst, "xb") as target:
            try:
                fcntl.ioctl(target.fileno(), _FICLONE, source.fileno())
            except OSError:
                target.truncate(0)
                shutil.copyfileobj(source, target, 1024**2)
    os.chmod(dst, 0o600)
    return dst


def disposable_store(source, target, choice, pin):
    require(folder(source) == source, "Geçici çalışma kopyasının kaynağı geçersiz.")
    target.mkdir(mode=0o700)
    # Copy only the verified model's fixed layouts; never copy unrelated files
    # or follow manifest symlinks. Verify all bytes again in the run copy.
    for name in ("blobs", "manifests", "manifests-v2"):
        directory = source / name
        if directory.exists() or directory.is_symlink():
            require(directory.resolve(strict=True) == directory and directory.is_dir(),
                    "Yerel çalışma deposu yönlendirilmiş.")
            shutil.copytree(directory, target / name, symlinks=True, copy_function=private_copy)
    require(store_identity(target, choice) == pin, "Çalışma kopyası makbuzla eşleşmiyor.")


def exact_tag(port, choice, pin):
    models = request(port, "GET", "/api/tags", timeout=2).get("models")
    require(isinstance(models, list) and len(models) == 1 and isinstance(models[0], dict)
            and models[0].get("name") == choice["ollama_tag"] and models[0].get("digest") == pin
            and not models[0].get("remote_model") and not models[0].get("remote_host"),
            "Çalışan model, seçili yerel etiket ve özetle eşleşmiyor.")


def bounded_ports(pipe, ports):
    # Drain native logs without disclosing prompts or retaining a growing file.
    from os import read

    tail = b""
    while data := read(pipe.fileno(), 4096):
        window = tail + data
        for match in BIND.finditer(window):
            if match.end() > len(tail):
                ports.append(int(match[1]))
        tail = window[-256:]


def stop_child(proc):
    try:
        os.killpg(proc.pid, signal.SIGTERM)
    except ProcessLookupError:
        pass
    try:
        proc.wait(8)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        proc.wait(8)


@contextmanager
def selected_daemon(args, chosen, receipt, *, cuda_uuid=None, locks=()):
    binary = trusted_binary(args.ollama_binary, args.ollama_sha256)
    pin = receipt["ollama_manifest_sha256"]
    root = folder(args.store_root)
    with tempfile.TemporaryDirectory(prefix=".aura-serving-", dir=root) as path:
        work = Path(path)
        run_store, home = work / "models", work / "home"
        home.mkdir(mode=0o700)
        disposable_store(Path(receipt["model_store"]), run_store, chosen, pin)
        # Match the independent native staging profile. In particular no
        # inherited cloud token, proxy, route or default Ollama store.
        env = {"HOME": str(home), "PATH": "/usr/bin:/bin", "TMPDIR": str(home),
               "OLLAMA_HOST": f"127.0.0.1:{0 if cuda_uuid else args.port}", "OLLAMA_MODELS": str(run_store),
               "OLLAMA_NO_CLOUD": "1", "OLLAMA_NOPRUNE": "1", "OLLAMA_NUM_PARALLEL": "1",
               "OLLAMA_MAX_LOADED_MODELS": "1", "CUDA_VISIBLE_DEVICES": cuda_uuid or "-1", "ROCR_VISIBLE_DEVICES": "-1"}
        if cuda_uuid:
            env["OLLAMA_CONTEXT_LENGTH"] = str(args.context)
        # Delay handling termination only during Popen to avoid an orphan if a
        # signal lands between process creation and storing its handle.
        blocked = {signal.SIGTERM, signal.SIGINT, signal.SIGHUP}
        proc, reader = None, None
        ports = deque(maxlen=1)
        try:
            # A child must not inherit the parent's temporary signal mask.
            # Popen/setup is normally immediate; Linux unblocks in the child.
            old = signal.pthread_sigmask(signal.SIG_BLOCK, blocked)
            try:
                proc = subprocess.Popen([str(binary), "serve"], env=env, cwd=home, stdout=subprocess.PIPE,
                                        stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, start_new_session=True,
                                        umask=0o077, pass_fds=locks, preexec_fn=lambda: signal.pthread_sigmask(signal.SIG_SETMASK, old))
            finally:
                signal.pthread_sigmask(signal.SIG_SETMASK, old)
            assert proc.stdout is not None
            reader = Thread(target=bounded_ports, args=(proc.stdout, ports), daemon=True)
            reader.start()
            deadline = time.monotonic() + args.ready_timeout
            while proc.poll() is None and time.monotonic() < deadline and not ports:
                time.sleep(0.05)
            require(proc.poll() is None and ports and 0 < ports[0] <= 65535
                    and (cuda_uuid is not None or ports[0] == args.port),
                    "Doğrulanmış Ollama çalıştırıcısı verilen loopback portunda başlatılamadı.")
            port = ports[0]
            exact_tag(port, chosen, pin)
            require(proc.poll() is None, "Yerel Ollama hazır olmadan kapandı.")
            yield port, proc
        finally:
            if proc is not None:
                stop_child(proc)
                if reader is not None:
                    reader.join(timeout=2)
                if proc.stdout is not None:
                    proc.stdout.close()


def serve(args, chosen, receipt):
    with selected_daemon(args, chosen, receipt) as (port, proc):
        print(json.dumps({"status": "selected_model_serving",
                          "endpoint": f"http://127.0.0.1:{port}",
                          "ollama_tag": chosen["ollama_tag"],
                          "ollama_manifest_sha256": receipt["ollama_manifest_sha256"]}, sort_keys=True), flush=True)
        proc.wait()
        raise RuntimeError("The supervised Ollama process stopped unexpectedly.")
