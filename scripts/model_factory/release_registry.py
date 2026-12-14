"""Private, offline selection and rollback of existing Model Factory transfers."""

from __future__ import annotations

import argparse
from contextlib import ExitStack
from contextlib import contextmanager
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import signal
import stat
import subprocess
import sys
import tempfile
import time

import inspect_gguf
import produce_gguf as produce

SHA = re.compile(r"[0-9a-f]{64}")
STATE = "selection.json"
LIMIT = 8192
DIR = getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)


def require(condition, message):
    if not condition:
        raise produce.Invalid(message)


def digest(value: str) -> str:
    if not isinstance(value, str) or not SHA.fullmatch(value):
        raise produce.Invalid("Tam küçük harfli SHA-256 gerekli.")
    return value


def private_dir(path: Path) -> int:
    path = path.absolute()
    require(path.resolve(strict=True) == path, "Özel dizin yönlendirilmiş.")
    fd = os.open(path, os.O_RDONLY | DIR)
    info = os.fstat(fd)
    if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700:
        os.close(fd)
        raise produce.Invalid("Kayıt dizini bu hesaba ait ve 0700 kipli olmalı.")
    return fd


@contextmanager
def locked(path: Path):
    # A stable directory descriptor, not a removable lockfile.
    import fcntl

    fd = private_dir(path)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise produce.Invalid("Başka bir model sürümü işlemi çalışıyor.") from None
        yield fd
    finally:
        os.close(fd)


def read_record(fd: int, name: str):
    try:
        raw = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
    except FileNotFoundError:
        return None
    with os.fdopen(raw, "rb") as stream:
        info = os.fstat(stream.fileno())
        require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid()
                and stat.S_IMODE(info.st_mode) == 0o600 and info.st_nlink == 1
                and 0 < info.st_size <= LIMIT, "Özel sürüm kaydı geçersiz.")
        data = stream.read(LIMIT + 1)
    require(len(data) <= LIMIT, "Sürüm kaydı boyut sınırı dışında.")
    return json.loads(data)


def publish(fd: int, name: str, record: dict, *, replace: bool):
    data = (json.dumps(record, sort_keys=True, ensure_ascii=True) + "\n").encode("ascii")
    require(len(data) <= LIMIT, "Sürüm kaydı boyut sınırı dışında.")
    # Use the locked directory inode even if its path moves.
    with tempfile.NamedTemporaryFile(prefix=".model-release-", dir=f"/proc/self/fd/{fd}", delete=False) as tmp:
        pending = Path(tmp.name).name
        try:
            tmp.write(data)
            tmp.flush()
            os.fsync(tmp.fileno())
            if replace:
                os.replace(pending, name, src_dir_fd=fd, dst_dir_fd=fd)
            else:
                os.link(pending, name, src_dir_fd=fd, dst_dir_fd=fd, follow_symlinks=False)
        finally:
            try:
                os.unlink(pending, dir_fd=fd)
            except FileNotFoundError:
                pass
    os.fsync(fd)


def checked_transfer(directory: Path, sha: str, *, selected=None) -> dict:
    checked_dir = private_dir(directory)
    os.close(checked_dir)
    directory = directory.absolute()
    quants = (selected,) if selected else produce.QUANTS
    manifest = produce.verified_transfer_manifest(directory, sha, inspect_quants=quants)
    for quant in quants:
        model = f"aura-qwen3-4b-{quant}.gguf"
        file_path = directory / f"Modelfile.{quant}"
        with produce.open_regular(file_path, 64 * 1024) as stream:
            wire = stream.read(64 * 1024 + 1)
        require({"bytes": len(wire), "sha256": hashlib.sha256(wire).hexdigest()}
                == manifest["files"][file_path.name], "Ollama Modelfile özeti eşleşmiyor.")
        script = wire.decode("ascii")
        ctx = re.search(r"(?m)^PARAMETER num_ctx ([0-9]{3,5})$", script)
        require(ctx is not None and 256 <= int(ctx[1]) <= 32768
                and script == produce.modelfile(model, int(ctx[1])),
                "Ollama Modelfile yalnız sabit yerel profil olmalı.")
    return manifest


def checked_selection(value):
    if value is not None:
        require(isinstance(value, dict) and set(value) == {"manifest_sha256", "quantization"}
                and value["quantization"] in produce.QUANTS, "Model sürüm seçimi geçersiz.")
        digest(value["manifest_sha256"])
    return value


def state(fd: int) -> dict:
    data = read_record(fd, STATE)
    if data is None:
        return {"schema": 1, "active": None, "previous": None}
    require(isinstance(data, dict) and set(data) == {"schema", "active", "previous"}
            and type(data["schema"]) is int and data["schema"] == 1, "Model sürüm seçimi geçersiz.")
    active, previous = (checked_selection(data[name]) for name in ("active", "previous"))
    require(active is not None and active != previous, "Model sürüm seçimi geçersiz.")
    return data


def details(fd: int, selection: dict) -> dict:
    sha, quant = selection["manifest_sha256"], selection["quantization"]
    source = read_record(fd, f"{sha}.json")
    require(isinstance(source, dict) and set(source) == {"schema", "directory"}
            and type(source["schema"]) is int and source["schema"] == 1
            and isinstance(source["directory"], str) and Path(source["directory"]).is_absolute(),
            "Kayıtlı ve doğrulanabilir aktarım gerekli.")
    directory = Path(source["directory"])
    manifest = checked_transfer(directory, sha, selected=quant)
    model = f"aura-qwen3-4b-{quant}.gguf"
    return {**selection, "gguf_sha256": manifest["files"][model]["sha256"],
            "revision": manifest["revision"], "modelfile": str(directory / f"Modelfile.{quant}"),
            "modelfile_sha256": manifest["files"][f"Modelfile.{quant}"]["sha256"],
            "ollama_tag": f"aura-local:{sha}-{quant.lower()}"}


def staged_details(fd, args, chosen, *, create=False):
    import stage_ollama as runtime

    assert args.store_root is not None
    root = runtime.folder(args.store_root)
    registry = args.registry.absolute()
    require(not (root.is_relative_to(registry) or registry.is_relative_to(root)),
            "Aday deposu ve seçim kaydı farklı özel dizinlerde olmalı.")
    receipt = chosen["ollama_tag"].split(":", 1)[1] + ".ollama.json"
    existing = read_record(fd, receipt)
    if create:
        if existing is None:
            # Do not silently adopt a store after interruption before recording it.
            prepared = runtime.stage(root, chosen, args.ollama_binary, digest(args.ollama_sha256))
            publish(fd, receipt, prepared, replace=False)
            return prepared
    require(existing is not None, "Aday bu özel Ollama deposuna henüz alınmadı.")
    actual = runtime.inspect(root, chosen)
    require(actual == existing, "Aday deposu sabit seçim kaydıyla eşleşmedi.")
    return actual


def infer_selected_gpu(args, chosen, receipt, registry_fd):
    # The GPU worker and handoff are fixed sibling scripts in this checkout.
    # No job bytes can select a Python module, model, route, or runtime options.
    sibling = str(Path(__file__).resolve().parents[1])
    sys.path.insert(0, sibling)
    try:
        try:
            import local_gpu_handoff as handoff
            import local_gpu_worker as worker
        except ModuleNotFoundError as exc:
            if exc.name not in {"local_gpu_handoff", "local_gpu_worker"}:
                raise
            raise produce.Invalid("GPU işi için tam AURA kaynak paketi gerekli.") from None
    finally:
        sys.path.remove(sibling)

    with produce.open_regular(Path(chosen["modelfile"]), 64 * 1024) as stream:
        raw = stream.read(64 * 1024 + 1)
    require(hashlib.sha256(raw).hexdigest() == chosen["modelfile_sha256"],
            "Seçili modelin bağlam ayarı değişti.")
    context = re.search(rb"(?m)^PARAMETER num_ctx ([0-9]{3,5})$", raw)
    require(context is not None and 256 <= int(context[1]) <= 8192,
            "Seçili modelin bağlamı yerel GPU iş sınırına uymuyor (256–8192).")
    args.context = int(context[1])
    args.model = chosen["ollama_tag"]
    args.model_sha256 = args.digest = receipt["ollama_manifest_sha256"]
    args.warmup = False
    cuda = args.operation == "run-selected-cuda-job"
    if cuda:
        require(args.allow_empty_preload and re.fullmatch(
            r"GPU-[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}", args.gpu_uuid, re.IGNORECASE | re.ASCII
        ) and 1 <= args.ready_timeout <= 300,
            "Tek bir NVIDIA GPU UUID ve boş model yüklemeye açık onay gerekli.")
        args.ollama_sha256 = digest(args.ollama_sha256)
    require((cuda or 1 <= args.port <= 65535) and 1 <= args.timeout <= 120
            and 1 <= args.max_tokens <= 1024
            and 256 <= args.min_vram_mib <= args.max_vram_mib < handoff.UNBOUNDED_VRAM_MIB
            and handoff.valid_budgets(args)
            and digest(args.request_sha256) != "0" * 64,
            "Geçerli yerel port, süre, belirteç ve sonlu GPU bellek sınırı gerekli.")
    def preflight(runtime, job_fd, lease):
        if cuda:
            import serve_ollama

            args.port, process = runtime.enter_context(
                serve_ollama.selected_daemon(args, chosen, receipt, cuda_uuid=args.gpu_uuid,
                                             locks=(job_fd, lease)))
            # The only request allowed before admission is a fixed empty
            # preload. It contains no job bytes. Allocation itself is not
            # capped by Ollama; admission samples residency before disclosure.
            deadline = time.monotonic() + args.ready_timeout
            old = signal.signal(signal.SIGALRM, worker.timeout_handler)
            try:
                signal.setitimer(signal.ITIMER_REAL, args.ready_timeout)
                client = worker.Client(args.port, deadline)
                worker.model_pin(args, client)
                warmed = client.request("POST", "/api/chat", {**worker.local_options(args), "messages": []})
                require(process.poll() is None and warmed.get("done") is True
                        and warmed.get("model") == args.model and warmed.get("done_reason") == "load",
                        "Sabit yerel modelin boş yüklemesi doğrulanamadı.")
            finally:
                signal.setitimer(signal.ITIMER_REAL, 0)
                signal.signal(signal.SIGALRM, old)
        # Bound local metadata requests, without delaying unrelated model
        # operations or using the job content. Share this deadline with the
        # worker. The worker rechecks exact model/context/VRAM before chat.
        deadline = time.monotonic() + args.timeout
        old = signal.signal(signal.SIGALRM, worker.timeout_handler)
        try:
            signal.setitimer(signal.ITIMER_REAL, args.timeout)
            worker.admit(args, worker.Client(args.port, deadline))
        finally:
            signal.setitimer(signal.ITIMER_REAL, 0)
            signal.signal(signal.SIGALRM, old)
        return deadline

    # Keep secrets and result bytes in the original private, one-job protocol.
    try:
        with handoff.directory(args.job_directory) as job_fd:
            info = os.fstat(registry_fd)
            job_info = os.fstat(job_fd)
            require((job_info.st_dev, job_info.st_ino) != (info.st_dev, info.st_ino),
                    "Kayıt ve iş dizini aynı olamaz.")
            with handoff.worker_lease(args.gpu_lease_dir, job_fd) as lease:
                # The already-held registry flock prevents a hardware lease
                # through any second FD to that inode, including alias paths.
                with ExitStack() as runtime:
                    result = handoff.run(args, job_fd, lease_fd=lease,
                                         preflight=lambda: preflight(runtime, job_fd, lease))
    except handoff.WorkerError as exc:
        raise produce.Invalid(str(exc)) from None
    return {**result, "active_release": selection_id(chosen), "ollama_tag": args.model,
            "ollama_manifest_sha256": args.model_sha256, "context": args.context}


def run(args) -> dict:
    if args.operation == "init":
        # Explicit new registry only, not a cwd/account takeover.
        parent = args.registry.absolute().parent
        require(parent.resolve(strict=True) == parent and parent.is_dir(),
                "Kayıt üst dizini normal ve var olmalı.")
        args.registry.mkdir(mode=0o700)
        return {"status": "initialized"}
    with locked(args.registry) as fd:
        operation = args.operation
        if operation == "register":
            sha = digest(args.manifest_sha256)
            directory = args.directory.absolute()
            require(not (directory == args.registry.absolute() or directory.is_relative_to(args.registry.absolute())
                         or args.registry.absolute().is_relative_to(directory)),
                    "Sürüm kayıtları ve aktarım dosyaları ayrı dizinlerde olmalı.")
            checked_transfer(directory, sha)
            publish(fd, f"{sha}.json", {"schema": 1, "directory": str(directory)}, replace=False)
            return {"status": "registered_not_model_accepted", "manifest_sha256": sha}
        if operation in {"candidate", "stage-ollama"}:
            candidate = {"manifest_sha256": digest(args.manifest_sha256), "quantization": args.quantization}
            chosen = details(fd, candidate)
            if operation == "stage-ollama":
                return {"status": "ollama_staged_not_quality_accepted", "candidate": chosen,
                        "runtime": staged_details(fd, args, chosen, create=True)}
            return {"status": "registered_candidate_not_model_accepted", "candidate": chosen}
        current = state(fd)
        active = current["active"]
        if operation == "show":
            if active is None:
                return {"status": "unselected"}
            return {"status": "selected_not_model_accepted", "active": details(fd, active),
                    "previous": current["previous"]}
        expected = "none" if active is None else selection_id(active)
        require(args.expect_active == expected, "Beklenen aktif sürüm eşleşmedi; önce durumu yeniden oku.")
        if operation in {"infer-selected-gpu", "run-selected-cuda-job"}:
            require(active is not None, "GPU işi için etkin, hazırlanmış model gerekli.")
            registry_path = args.registry.absolute()
            require(args.job_directory.absolute() != registry_path and args.gpu_lease_dir.absolute() != registry_path,
                    "Kayıt, iş ve GPU kira dizinleri ayrı olmalı.")
            chosen = details(fd, active)
            verified = staged_details(fd, args, chosen)
            return infer_selected_gpu(args, chosen, verified, fd)
        if operation == "serve-selected":
            import serve_ollama

            require(active is not None, "Çalıştırmak için etkin, hazırlanmış model gerekli.")
            require(1024 <= args.port <= 65535 and 1 <= args.ready_timeout <= 300,
                    "Loopback portu 1024–65535 ve bekleme süresi 1–300 saniye olmalı.")
            args.ollama_sha256 = digest(args.ollama_sha256)
            chosen = details(fd, active)
            verified = staged_details(fd, args, chosen)
            serve_ollama.serve(args, chosen, verified)
            raise AssertionError("Foreground runtime must stop via signal or error")
        if operation in {"rollback", "rollback-staged"}:
            candidate = current["previous"]
            require(candidate is not None, "Önceki model sürümü yok.")
        else:
            candidate = {"manifest_sha256": digest(args.manifest_sha256), "quantization": args.quantization}
        chosen = details(fd, candidate)
        runtime = staged_details(fd, args, chosen) if operation in {"select-staged", "rollback-staged"} else None
        if candidate != active:
            publish(fd, STATE, {"schema": 1, "active": candidate, "previous": active}, replace=True)
        previous = current["previous"] if candidate == active else active
        if runtime is not None:
            return {"status": "selected_staged_runtime_not_quality_accepted", "active": chosen,
                    "runtime": runtime, "previous": previous}
        return {"status": "selected_not_model_accepted", "active": chosen, "previous": previous}


def selection_id(value: dict) -> str:
    return value["manifest_sha256"] + ":" + value["quantization"]


def main():
    parser = argparse.ArgumentParser(description="Yerel Model Factory: doğrulanmış GGUF seçimi ve geri alma")
    commands = parser.add_subparsers(dest="operation", required=True)
    for operation in ("init", "register", "select", "show", "candidate", "rollback",
                      "stage-ollama", "select-staged", "rollback-staged", "serve-selected", "infer-selected-gpu", "run-selected-cuda-job"):
        sub = commands.add_parser(operation)
        sub.add_argument("--registry", required=True, type=Path)
        if operation in ("register", "select", "candidate", "stage-ollama", "select-staged"):
            sub.add_argument("--manifest-sha256", required=True)
        if operation == "register":
            sub.add_argument("--directory", required=True, type=Path)
        if operation in ("select", "candidate", "stage-ollama", "select-staged"):
            sub.add_argument("--quantization", required=True, choices=produce.QUANTS)
        if operation in ("select", "rollback", "select-staged", "rollback-staged", "serve-selected", "infer-selected-gpu", "run-selected-cuda-job"):
            sub.add_argument("--expect-active", required=True, help="none veya SHA-256:Q4_K_M/Q5_K_M")
        if operation in ("stage-ollama", "select-staged", "rollback-staged", "serve-selected", "infer-selected-gpu", "run-selected-cuda-job"):
            sub.add_argument("--store-root", required=True, type=Path)
        if operation in ("stage-ollama", "serve-selected", "run-selected-cuda-job"):
            sub.add_argument("--ollama-binary", required=True, type=Path)
            sub.add_argument("--ollama-sha256", required=True)
        if operation in {"infer-selected-gpu", "run-selected-cuda-job"}:
            sub.add_argument("--job-directory", required=True, type=Path)
            sub.add_argument("--request-sha256", required=True)
            sub.add_argument("--gpu-lease-dir", required=True, type=Path)
            if operation == "infer-selected-gpu":
                sub.add_argument("--port", required=True, type=int)
            else:
                sub.add_argument("--gpu-uuid", required=True)
                sub.add_argument("--ready-timeout", type=int, default=60)
                sub.add_argument("--allow-empty-preload", action="store_true")
            sub.add_argument("--min-vram-mib", type=int, default=256)
            sub.add_argument("--max-vram-mib", required=True, type=int)
            sub.add_argument("--max-tokens", type=int, default=128)
            sub.add_argument("--timeout", type=int, default=45)
        if operation == "serve-selected":
            sub.add_argument("--port", required=True, type=int)
            sub.add_argument("--ready-timeout", type=int, default=60)
    args = parser.parse_args()
    try:
        require(sys.platform == "linux", "Bu işlem Linux özel dosya ve kilit sınırlarını gerektirir.")
        if args.operation in {"serve-selected", "run-selected-cuda-job"}:
            import serve_ollama

            try:
                with serve_ollama.foreground_signals():
                    report = run(args)
            except serve_ollama.StopServing as exc:
                return 128 + exc.signum
            except RuntimeError:
                print("Denetlenen yerel Ollama beklenmedik biçimde kapandı.", file=sys.stderr)
                return 1
        else:
            report = run(args)
    except KeyboardInterrupt:
        print("Yerel model işlemi kesildi.", file=sys.stderr)
        return 130
    except (produce.Invalid, inspect_gguf.Invalid) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except (OSError, ValueError, RecursionError, http.client.HTTPException, subprocess.TimeoutExpired):
        print("Model sürümü işlemi reddedildi. Özel dizinleri, sürüm özeti ve etkin seçim bilgilerini kontrol et.",
              file=sys.stderr)
        return 2
    print(json.dumps(report, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
