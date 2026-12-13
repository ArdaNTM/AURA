"""Private, offline selection and rollback of existing Model Factory transfers."""

from __future__ import annotations

import argparse
from contextlib import contextmanager
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile
from types import SimpleNamespace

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
    produce.verify_transfer(SimpleNamespace(directory=directory, manifest_sha256=sha))
    manifest = produce.read_json(directory / produce.MANIFEST, 64 * 1024, digest=sha)
    for quant in (selected,) if selected else produce.QUANTS:
        model = f"aura-qwen3-4b-{quant}.gguf"
        model_path = directory / model
        file_path = directory / f"Modelfile.{quant}"
        inspect_gguf.inspect(model_path, manifest["files"][model]["sha256"], quant,
                             produce.MAX_FILE // 1024**2)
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
                      "stage-ollama", "select-staged", "rollback-staged", "serve-selected"):
        sub = commands.add_parser(operation)
        sub.add_argument("--registry", required=True, type=Path)
        if operation in ("register", "select", "candidate", "stage-ollama", "select-staged"):
            sub.add_argument("--manifest-sha256", required=True)
        if operation == "register":
            sub.add_argument("--directory", required=True, type=Path)
        if operation in ("select", "candidate", "stage-ollama", "select-staged"):
            sub.add_argument("--quantization", required=True, choices=produce.QUANTS)
        if operation in ("select", "rollback", "select-staged", "rollback-staged", "serve-selected"):
            sub.add_argument("--expect-active", required=True, help="none veya SHA-256:Q4_K_M/Q5_K_M")
        if operation in ("stage-ollama", "select-staged", "rollback-staged", "serve-selected"):
            sub.add_argument("--store-root", required=True, type=Path)
        if operation in ("stage-ollama", "serve-selected"):
            sub.add_argument("--ollama-binary", required=True, type=Path)
            sub.add_argument("--ollama-sha256", required=True)
        if operation == "serve-selected":
            sub.add_argument("--port", required=True, type=int)
            sub.add_argument("--ready-timeout", type=int, default=60)
    args = parser.parse_args()
    try:
        require(sys.platform == "linux", "Bu işlem Linux özel dosya ve kilit sınırlarını gerektirir.")
        if args.operation == "serve-selected":
            import serve_ollama

            try:
                with serve_ollama.foreground_signals():
                    run(args)
            except serve_ollama.StopServing as exc:
                return 128 + exc.signum
            except RuntimeError:
                print("Denetlenen yerel Ollama beklenmedik biçimde kapandı.", file=sys.stderr)
                return 1
        report = run(args)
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
