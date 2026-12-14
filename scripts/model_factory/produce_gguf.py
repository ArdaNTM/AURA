"""Owner-run local BF16 merge, llama.cpp build and GGUF production."""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import ctypes
import errno
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile

import dataset_manifest as gate
import inspect_gguf
from plan_training import MODEL_ID, bounded_int
from verify_dataset import MAX_ARTIFACT_BYTES, verify

LLAMA_COMMIT = "2d6c00a9b8bb4d72f4f43c6521ff1061088e2c2c"  # upstream b7580
LLAMA_UPSTREAM = "https://github.com/ggml-org/llama.cpp.git"
QUANTS = tuple(inspect_gguf.QUANTS)
TOOLS = ("llama-imatrix", "llama-quantize")
MANIFEST = "AURA-GGUF-TRANSFER.json"
PREPARATION = "AURA-GGUF-PREPARATION.json"
PREPARED_BF16 = "merged-bf16.gguf"
PREPARED_MATRIX = "calibration-imatrix.gguf"
MATRIX_LIMIT = 512 * 1024**2
LICENSE_NAMES = ("LICENSE", "NOTICE")
CHANGES = "AURA-MODEL-CHANGES.txt"
MAX_CORPUS = 64 * 1024**2
MAX_FILE = inspect_gguf.FILE_LIMIT
RELEASE_NAMES = {f"aura-qwen3-4b-{quant}.gguf" for quant in QUANTS} | {
    f"Modelfile.{quant}" for quant in QUANTS
} | {"LICENSE", CHANGES}


class Invalid(ValueError):
    """Fixed diagnostics that do not disclose local paths or input text."""


def trusted_dir(path: Path) -> Path:
    if path.is_symlink() or not path.is_dir():
        raise Invalid("Girdi normal bir yerel dizin olmalı.")
    return path.resolve(strict=True)


def open_regular(path: Path, limit: int):
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= limit:
        raise Invalid("Dosya normal değil, boş veya boyut sınırı dışında.")
    return os.fdopen(os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW), "rb")


def file_summary(path: Path, limit: int = MAX_FILE) -> dict:
    with open_regular(path, limit) as f:
        start = os.fstat(f.fileno())
        if not stat.S_ISREG(start.st_mode) or not 0 < start.st_size <= limit:
            raise Invalid("Dosya okuma sırasında değişti.")
        sha = hashlib.sha256()
        total = 0
        while buffer := f.read(1024**2):
            total += len(buffer)
            if total > start.st_size:
                raise Invalid("Dosya okuma sırasında değişti.")
            sha.update(buffer)
        end = os.fstat(f.fileno())
        if total != start.st_size or (start.st_mtime_ns, start.st_ctime_ns) != (end.st_mtime_ns, end.st_ctime_ns):
            raise Invalid("Dosya okuma sırasında değişti.")
    return {"bytes": total, "sha256": sha.hexdigest()}


def read_json(path: Path, limit: int = 1024 * 1024, *, digest: str | None = None) -> dict:
    with open_regular(path, limit) as f:
        data = f.read(limit + 1)
    if len(data) > limit:
        raise Invalid("JSON boyut sınırı aşıldı.")
    if digest is not None and not hmac.compare_digest(hashlib.sha256(data).hexdigest(), digest):
        raise Invalid("Bağımsız aktarım manifest özeti eşleşmiyor.")
    obj = json.loads(data)
    if not isinstance(obj, dict):
        raise Invalid("JSON girdi nesne değil.")
    return obj


def write_json(path: Path, obj: dict) -> None:
    with path.open("x", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, sort_keys=True, indent=2)
        f.write("\n")


def rename_no_replace(src_parent: int, src: str, dst_parent: int, dst: str) -> None:
    # Plain Linux rename may replace an empty destination directory, so no
    # fallback is safe here. WSL2 Ubuntu ext4 supports RENAME_NOREPLACE.
    rename = getattr(ctypes.CDLL(None, use_errno=True), "renameat2", None)
    if rename is None:
        raise Invalid("Atomik çıktı yayını bu Linux ortamında desteklenmiyor.")
    rename.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
    rename.restype = ctypes.c_int
    if rename(src_parent, os.fsencode(src), dst_parent, os.fsencode(dst), 1) != 0:
        code = ctypes.get_errno()
        if code in {errno.ENOSYS, errno.EINVAL, errno.EOPNOTSUPP, errno.EXDEV}:
            raise Invalid("Bu yerel dosya sistemi üzerine yazmadan atomik çıktı yayını desteklemiyor.")
        raise OSError(code, os.strerror(code), dst)


def flush_directory(path: Path) -> None:
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


@contextmanager
def publish_dir(target: Path, *, executable_bundle=False):
    # On a crash there can be private scratch, but the final name is either
    # absent (retry is safe) or contains the complete finished package.
    parent = trusted_dir(target.parent)
    if target.name in {"", ".", ".."}:
        raise Invalid("Yeni bir çıktı dizini adı gerekli.")
    target = parent / target.name
    if target.exists() or target.is_symlink():
        raise FileExistsError(errno.EEXIST, "Çıktı zaten var; üzerine yazılmadı.", target.name)
    dir_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    parent_fd = os.open(parent, dir_flags)
    try:
        with tempfile.TemporaryDirectory(prefix=".aura-gguf-", dir=parent) as tmp:
            stage = Path(tmp) / "publish"
            stage.mkdir(mode=0o700)
            yield stage
            for path in stage.iterdir():
                if path.name.startswith(".private-"):
                    path.unlink()
                    continue
                if executable_bundle and path.name == "bin":
                    if path.is_symlink() or not path.is_dir() or {p.name for p in path.iterdir()} != set(TOOLS):
                        raise Invalid("Derleme araç dizini geçersiz.")
                    for binary in path.iterdir():
                        with open_regular(binary, MAX_FILE) as stream:
                            if not os.fstat(stream.fileno()).st_mode & stat.S_IXUSR:
                                raise Invalid("Derleme aracı çalıştırılabilir değil.")
                            os.fsync(stream.fileno())
                    flush_directory(path)
                else:
                    with open_regular(path, MAX_FILE) as stream:
                        os.fsync(stream.fileno())
            flush_directory(stage)
            stage_parent_fd = os.open(tmp, dir_flags)
            try:
                rename_no_replace(stage_parent_fd, stage.name, parent_fd, target.name)
                os.fsync(parent_fd)
                os.fsync(stage_parent_fd)
            finally:
                os.close(stage_parent_fd)
    finally:
        os.close(parent_fd)


def git_output(path: Path, *args: str) -> str:
    # Disable repository hooks and persistent environment overrides.
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_OPTIONAL_LOCKS="0", GIT_NO_REPLACE_OBJECTS="1", GIT_TERMINAL_PROMPT="0")
    result = subprocess.run(["git", "-c", "core.fsmonitor=false", "-C", str(path), *args],
                            env=env, capture_output=True, check=True, text=True)
    return result.stdout.strip()


def llama_source(path: Path) -> Path:
    path = trusted_dir(path)
    if (git_output(path, "rev-parse", "--show-toplevel") != str(path)
            or git_output(path, "rev-parse", "HEAD") != LLAMA_COMMIT
            or git_output(path, "status", "--porcelain=v1", "--untracked-files=all", "--ignored=matching")
            or any(line[:1] != "H" for line in git_output(path, "ls-files", "-v").splitlines())):
        raise Invalid("llama.cpp tam sabit commit ve temiz kaynak ağacında olmalı.")
    # Require the expected converter path in the pinned source tree.
    tracked = git_output(path, "ls-files", "convert_hf_to_gguf.py")
    if tracked != "convert_hf_to_gguf.py":
        raise Invalid("Sabit llama.cpp dönüştürücüsü bulunamadı.")
    return path


def fetch_source(args) -> dict:
    """Acquire the pinned converter and sources without changing an existing checkout."""
    parent = trusted_dir(args.output.parent)
    if args.output.name in {"", ".", ".."}:
        raise Invalid("Yeni llama.cpp kaynak dizini adı gerekli.")
    target = parent / args.output.name
    if target.exists() or target.is_symlink():
        raise Invalid("Kaynak dizini zaten var; üzerine yazılmadı.")

    # Use only the fixed public HTTPS upstream. Do not use ambient Git config,
    # credentials, hooks, checked-out submodules, or user checkout filters.
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_TERMINAL_PROMPT="0",
               GIT_NO_REPLACE_OBJECTS="1", GIT_ASKPASS="/bin/false")
    options = [
        "-c", "core.hooksPath=" + os.devnull, "-c", "credential.helper=",
        "-c", "protocol.allow=never", "-c", "protocol.https.allow=always",
        "-c", "http.sslVerify=true", "-c", "http.followRedirects=false",
        "-c", "core.fsync=committed", "-c", "submodule.recurse=false",
    ]

    def git(stage, *operation, capture=False, timeout=30):
        result = subprocess.run(["git", *options, "-C", str(stage), *operation],
                                env=env, stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                stdout=subprocess.PIPE if capture else subprocess.DEVNULL,
                                check=True, timeout=timeout, text=True)
        return result.stdout.strip() if capture else None

    with tempfile.TemporaryDirectory(prefix=".aura-llama-source-", dir=parent) as work:
        stage = Path(work) / "source"
        home = Path(work) / "home"
        xdg_config = Path(work) / "config"
        for directory in (stage, home, xdg_config):
            directory.mkdir(mode=0o700)
        env.update(HOME=str(home), XDG_CONFIG_HOME=str(xdg_config))
        git(stage, "init", "--template=")
        print("Sabit llama.cpp kaynak kodu alınıyor…", file=sys.stderr, flush=True)
        git(stage, "fetch", "--no-tags", "--no-recurse-submodules", "--depth=1", LLAMA_UPSTREAM,
            LLAMA_COMMIT, timeout=300)
        if git(stage, "rev-parse", "--verify", "FETCH_HEAD^{commit}", capture=True) != LLAMA_COMMIT:
            raise Invalid("İndirilen llama.cpp commit'i sabit sürümle eşleşmiyor.")
        git(stage, "checkout", "--detach", LLAMA_COMMIT, timeout=90)
        if (git(stage, "rev-parse", "--verify", "HEAD", capture=True) != LLAMA_COMMIT
                or git(stage, "status", "--porcelain=v1", "--untracked-files=all", "--ignored=matching",
                       capture=True)
                or git(stage, "ls-files", "convert_hf_to_gguf.py", capture=True) != "convert_hf_to_gguf.py"):
            raise Invalid("Sabit llama.cpp kaynak ağacı eksik veya temiz değil.")
        flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
        parent_fd = os.open(parent, flags)
        try:
            work_fd = os.open(work, flags)
            try:
                rename_no_replace(work_fd, stage.name, parent_fd, target.name)
                os.fsync(parent_fd)
                os.fsync(work_fd)
            finally:
                os.close(work_fd)
        finally:
            os.close(parent_fd)
    return {"status": "source_fetched_not_built", "llama_commit": LLAMA_COMMIT}


def invoke(label: str, cmd: list[str], cwd: Path) -> None:
    print(label + "…", file=sys.stderr, flush=True)
    # Third-party model tools can print sample contents or local paths.
    # Neither their stdout nor stderr crosses this operator boundary.
    env = dict(os.environ, HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1",
               HF_DATASETS_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1",
               PYTHONDONTWRITEBYTECODE="1")
    env.pop("NO_LOCAL_GGUF", None)
    if subprocess.run(cmd, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode:
        raise Invalid(label + " başarısız; çıktı yayımlanmadı.")


def build(args) -> dict:
    source = llama_source(args.llama_src)
    build_path = trusted_dir(args.build_dir.parent) / args.build_dir.name
    if build_path.is_relative_to(source):
        raise Invalid("Derleme dizini llama.cpp kaynak ağacının dışında olmalı.")
    cmake = shutil.which("cmake")
    if cmake is None:
        raise Invalid("Ayrı Model Factory ortamında CMake gerekli.")
    with publish_dir(build_path, executable_bundle=True) as stage:
        # Never publish CMakeCache.txt: it names this disposable workspace.
        workspace = stage.parent / "cmake"
        workspace.mkdir(mode=0o700)
        invoke("llama.cpp CPU yapılandırması", [cmake, "-S", str(source), "-B", str(workspace),
               "-DCMAKE_BUILD_TYPE=Release", "-DBUILD_SHARED_LIBS=OFF", "-DGGML_NATIVE=OFF",
               "-DGGML_CUDA=OFF", "-DLLAMA_CURL=OFF", "-DLLAMA_BUILD_TESTS=OFF",
               "-DLLAMA_BUILD_EXAMPLES=OFF", "-DLLAMA_BUILD_SERVER=OFF",
               "-DLLAMA_BUILD_TOOLS=ON"], workspace)
        invoke("llama.cpp CPU derlemesi", [cmake, "--build", str(workspace), "--config", "Release",
               "--parallel", str(args.jobs), "--target", *TOOLS], workspace)
        tools = stage / "bin"
        tools.mkdir(mode=0o700)
        for name in TOOLS:
            with open_regular(workspace / "bin" / name, MAX_FILE) as binary:
                if not os.fstat(binary.fileno()).st_mode & stat.S_IXUSR:
                    raise Invalid("Derleme aracı çalıştırılabilir değil.")
                dest = tools / name
                with dest.open("xb") as out:
                    shutil.copyfileobj(binary, out)
                    os.fchmod(out.fileno(), 0o700)
        receipt = {"schema": 1, "llama_commit": LLAMA_COMMIT,
                   "tools": {name: file_summary(tools / name) for name in TOOLS}}
        write_json(stage / "aura-build.json", receipt)
    return receipt


def setup_tools(args) -> dict:
    """Prepare a pinned, reusable local conversion toolchain in one command."""
    import fcntl

    workspace = trusted_dir(args.workspace)
    fd = os.open(workspace, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        info = os.fstat(fd)
        if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700:
            raise Invalid("llama.cpp çalışma dizini bu hesaba ait ve 0700 kipli olmalı.")
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Invalid("Bu llama.cpp çalışma dizininde başka bir hazırlık sürüyor.") from None
        # Both subcommands use atomic no-clobber publication in this directory.
        # A failed build never invalidates the previously fetched exact source.
        source = workspace / "llama-source"
        target = workspace / "llama-tools"
        source_reused = source.exists() or source.is_symlink()
        tools_reused = target.exists() or target.is_symlink()
        if tools_reused and not source_reused:
            raise Invalid("Mevcut araçların kaynak dizini eksik; var olan dosyalar değiştirilmedi.")
        if not source_reused:
            fetch_source(argparse.Namespace(output=source))
        llama_source(source)
        if not tools_reused:
            build(argparse.Namespace(llama_src=source, build_dir=target, jobs=args.jobs))
        programs = build_tools(target)
        if any(not os.access(path, os.X_OK) for path in programs):
            raise Invalid("Doğrulanan llama.cpp araçları çalıştırılabilir değil.")
        # No private local absolute path is emitted.
        return {"status": "toolchain_ready", "llama_commit": LLAMA_COMMIT,
                "source_dir": source.name, "build_dir": target.name,
                "source_reused": source_reused, "tools_reused": tools_reused}
    finally:
        os.close(fd)


def base_revision(base: Path) -> str:
    source = read_json(base / ".aura-source.json")
    revision = source.get("revision")
    if (source.get("schema") != 1 or source.get("repo_id") != MODEL_ID
            or not isinstance(revision, str) or not re.fullmatch(r"[a-f0-9]{40}", revision)
            or revision == "0" * 40):
        raise Invalid("Sabit Qwen3-4B-Instruct-2507 kaynak kaydı yok.")
    return revision


def model_license(source: Path) -> dict[str, bytes]:
    files = {}
    for name in LICENSE_NAMES:
        path = source / name
        if name == "NOTICE" and not path.exists() and not path.is_symlink():
            continue
        with open_regular(path, 64 * 1024) as stream:
            content = stream.read(64 * 1024 + 1)
        if not 0 < len(content) <= 64 * 1024:
            raise Invalid("Model lisans veya bildirim dosyası sınır dışında.")
        try:
            content.decode("utf-8")
        except UnicodeDecodeError:
            raise Invalid("Model lisans veya bildirim metni UTF-8 değil.") from None
        files[name] = content
    if b"Apache License" not in files["LICENSE"] or b"Version 2.0" not in files["LICENSE"]:
        raise Invalid("Kaynak Apache 2.0 LICENSE kaydı doğrulanamadı.")
    return files


def copy_license(files: dict[str, bytes], dest: Path) -> None:
    for name, contents in files.items():
        with (dest / name).open("xb") as stream:
            stream.write(contents)


def merge(args) -> dict:
    base, adapter = trusted_dir(args.base), trusted_dir(args.adapter)
    revision = base_revision(base)
    adapter_config = read_json(adapter / "adapter_config.json")
    configured_base = adapter_config.get("base_model_name_or_path")
    if (adapter_config.get("peft_type") != "LORA" or not isinstance(configured_base, str)
            or not Path(configured_base).is_absolute() or Path(configured_base).resolve() != base
            or adapter_config.get("task_type") != "CAUSAL_LM"):
        raise Invalid("LoRA adaptörü bu yerel temel modele ait değil.")
    if (adapter / "adapter_model.bin").exists():
        raise Invalid("Yalnız safetensors LoRA adaptörü destekleniyor.")
    # Check metadata only; the fixed local loaders validate tensor payloads.
    with open_regular(adapter / "adapter_model.safetensors", MAX_FILE):
        pass
    if read_json(base / "config.json").get("model_type") != "qwen3":
        raise Invalid("Temel model Qwen3 değil.")
    license_files = model_license(base)
    # Force production weight loading to be offline, safe-unpickle-free and CPU-only.
    os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1")
    import torch
    from peft import PeftModel
    from transformers import AutoModelForCausalLM, AutoTokenizer

    with publish_dir(args.output) as stage:
        print("Yerel BF16 model yükleniyor…", file=sys.stderr)
        model = AutoModelForCausalLM.from_pretrained(
            str(base), dtype=torch.bfloat16, device_map={"": "cpu"},
            local_files_only=True, trust_remote_code=False, use_safetensors=True,
        )
        tokenizer = AutoTokenizer.from_pretrained(str(base), local_files_only=True, trust_remote_code=False)
        merged = PeftModel.from_pretrained(model, str(adapter), is_trainable=False,
                                           local_files_only=True).merge_and_unload(safe_merge=True)
        if merged.dtype != torch.bfloat16:
            raise Invalid("Birleşik model BF16 değil.")
        merged.save_pretrained(stage, safe_serialization=True, max_shard_size="4GB")
        tokenizer.save_pretrained(stage)
        copy_license(license_files, stage)
        receipt = {"schema": 1, "model": MODEL_ID, "revision": revision, "dtype": "BF16"}
        write_json(stage / ".aura-merge.json", receipt)
    return receipt


def write_calibration(args, path: Path) -> int:
    import pyarrow as pa
    import pyarrow.parquet as pq
    from transformers import AutoTokenizer

    tokenizer = AutoTokenizer.from_pretrained(str(args.merged), local_files_only=True, trust_remote_code=False)
    total = rows = 0
    with path.open("xb") as f:
        def observe(split, messages):
            nonlocal total, rows
            if split != "calibration":
                return
            rendered = tokenizer.apply_chat_template(messages, tokenize=False, add_generation_prompt=False)
            if not isinstance(rendered, str) or not rendered.strip():
                raise Invalid("Model şablonu kalibrasyon metni üretmedi.")
            data = (rendered + "\n\n").encode("utf-8")
            total += len(data)
            if total > MAX_CORPUS:
                raise Invalid("Kalibrasyon metni boyut sınırını aştı.")
            f.write(data)
            rows += 1
        verify(args.dataset, args.dataset_sha256, set(args.allow_license), pa, pq, observe=observe,
               languages=getattr(args, "allow_language", None))
    if rows < 8:
        raise Invalid("Importance Matrix için en az sekiz onaylı calibration kaydı gerekli.")
    return rows


def imatrix_chunks(path: Path) -> int:
    with open_regular(path, MATRIX_LIMIT) as stream:
        header = inspect_gguf.Prefix(stream, os.fstat(stream.fileno()).st_size)
        if header.take(4) != b"GGUF" or header.uint(4) != 3:
            raise Invalid("Importance Matrix GGUF v3 üretilemedi.")
        tensors, fields = header.uint(8), header.uint(8)
        if not 1 <= tensors <= 20_000 or not 1 <= fields <= 4096:
            raise Invalid("Importance Matrix üstverisi eksik.")
        count = None
        for _ in range(fields):
            key, kind = header.string(256), header.uint(4)
            if key == b"imatrix.chunk_count":
                if kind != 4 or count is not None:
                    raise Invalid("Importance Matrix parça sayısı geçersiz.")
                count = header.uint(4)
            else:
                header.skip_value(kind)
        if count is None or count < 4:
            raise Invalid("Importance Matrix için en az dört dolu bağlam parçası gerekli.")
        return count


def modelfile(gguf_name: str, runtime_context: int) -> str:
    # Plain text chat only: keep the Qwen3-Instruct turn boundaries explicit,
    # even if a particular Ollama build does not know this embedded template.
    return (
        f"FROM ./{gguf_name}\n"
        'TEMPLATE """{{ range .Messages }}<|im_start|>{{ .Role }}\n'
        '{{ .Content }}<|im_end|>\n{{ end }}'
        '{{ if not .Messages }}{{ if .System }}<|im_start|>system\n{{ .System }}<|im_end|>\n{{ end }}'
        '<|im_start|>user\n{{ .Prompt }}<|im_end|>\n{{ end }}'
        '<|im_start|>assistant\n"""\n'
        f"PARAMETER num_ctx {runtime_context}\n"
        'PARAMETER stop "<|im_end|>"\nPARAMETER stop "<|endoftext|>"\n'
    )


def build_tools(directory: Path):
    build_dir = trusted_dir(directory)
    receipt = read_json(build_dir / "aura-build.json")
    if (receipt.get("schema") != 1 or receipt.get("llama_commit") != LLAMA_COMMIT
            or receipt.get("tools") != {name: file_summary(build_dir / "bin" / name) for name in TOOLS}):
        raise Invalid("llama.cpp derleme kaydı veya araç özetleri eşleşmiyor.")
    return tuple(str(build_dir / "bin" / name) for name in TOOLS)


def checked_revision(receipt: dict) -> str:
    revision = receipt.get("revision")
    if (receipt.get("model") != MODEL_ID or type(receipt.get("schema")) is not int
            or receipt["schema"] != 1 or receipt.get("dtype") != "BF16"
            or not isinstance(revision, str) or not re.fullmatch(r"[a-f0-9]{40}", revision)
            or revision == "0" * 40):
        raise Invalid("BF16 birleşim kaydı eksik veya geçersiz.")
    return revision


def conversion(args, source, imatrix, stage, *, bf16_name, matrix_name):
    os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1")
    calibration = stage / ".private-calibration.txt"
    prepared = getattr(args, "_calibration", None)
    if prepared is None:
        rows = write_calibration(args, calibration)
    else:
        corpus, rows = prepared
        # Both directories are private siblings on the output filesystem.
        # Move the exact approved corpus; keep the same relative CLI input.
        os.rename(corpus, calibration)
    invoke("BF16 GGUF dönüşümü", [sys.executable, "-B", str(source / "convert_hf_to_gguf.py"),
           str(args.merged), "--outfile", bf16_name, "--outtype", "bf16",
           "--model-name", "AURA Qwen3 4B Instruct 2507"], stage)
    invoke("Importance Matrix", [imatrix, "-m", bf16_name, "-f", calibration.name, "-o", matrix_name,
           "--output-format", "gguf", "--parse-special", "--no-ppl", "--output-frequency", "10000",
           "-ngl", "0", "-c", str(args.context), "--chunks", str(args.chunks),
           "-t", str(args.threads)], stage)
    chunks = imatrix_chunks(stage / matrix_name)
    calibration.unlink()
    return rows, chunks


def produce_quant(args, *, stage, bf16, matrix, quant, label):
    output = stage / f"aura-qwen3-4b-{label}.gguf"
    invoke(label + " nicemlemesi", [quant, "--imatrix", str(matrix), str(bf16), output.name,
           label, str(args.threads)], stage)
    summary = file_summary(output)
    inspect_gguf.inspect(output, summary["sha256"], label, MAX_FILE // 1024**2)
    return summary


def checkpoint_q4(args, checkpoint, *, stage, bf16, matrix, quant):
    name = "aura-qwen3-4b-Q4_K_M.gguf"
    receipt_name = "aura-quantization-q4.json"
    identity = {"schema": 1, "preparation_sha256": args.preparation_sha256,
                "tool_sha256": file_summary(Path(quant))["sha256"], "threads": args.threads,
                "llama_commit": LLAMA_COMMIT, "quantization": "Q4_K_M"}
    if not checkpoint.exists() and not checkpoint.is_symlink():
        with publish_dir(checkpoint) as cache:
            (cache / bf16).symlink_to((stage / bf16).resolve(strict=True))
            (cache / matrix).symlink_to((stage / matrix).resolve(strict=True))
            summary = produce_quant(args, stage=cache, bf16=bf16, matrix=matrix, quant=quant, label="Q4_K_M")
            write_json(cache / receipt_name, {**identity, "file": summary})
    private = trusted_dir(checkpoint)
    info = private.lstat()
    if (info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700
            or {item.name for item in private.iterdir()} != {name, receipt_name}):
        raise Invalid("Özel Q4 devam dizini geçersiz; mevcut dosyalar değiştirilmedi.")
    receipt = read_json(private / receipt_name, 8192)
    identity_received = {key: value for key, value in receipt.items() if key != "file"}
    if identity_received != identity:
        raise Invalid("Q4 devam kaydı onaylı çalışma girdileriyle eşleşmiyor.")
    source = private / name
    # Copy to create independent final bytes. Recheck the resulting digest
    # instead of trusting or linking a mutable checkpoint into the package.
    with open_regular(source, MAX_FILE) as old, (stage / name).open("xb") as final:
        limit = os.fstat(old.fileno()).st_size
        copied = 0
        while buffer := old.read(1024**2):
            copied += len(buffer)
            if copied > limit:
                raise Invalid("Q4 devam dosyası okunurken değişti.")
            final.write(buffer)
    summary = file_summary(stage / name)
    if receipt != {**identity, "file": summary}:
        raise Invalid("Q4 devam dosyası onaylı çalışma girdileriyle eşleşmiyor.")
    inspect_gguf.inspect(stage / name, summary["sha256"], "Q4_K_M", MAX_FILE // 1024**2)


def produce_pair(args, stage, *, bf16, matrix, quant, revision, license_files, q4_resume=None):
    for label in QUANTS:
        name = f"aura-qwen3-4b-{label}.gguf"
        if label == "Q4_K_M" and q4_resume is not None:
            checkpoint_q4(args, q4_resume, stage=stage, bf16=bf16, matrix=matrix, quant=quant)
        else:
            produce_quant(args, stage=stage, bf16=bf16, matrix=matrix, quant=quant, label=label)
        (stage / f"Modelfile.{label}").write_text(modelfile(name, args.runtime_context), encoding="ascii")
    copy_license(license_files, stage)
    (stage / CHANGES).write_text(
        f"Base model: {MODEL_ID} ({revision})\n"
        "Changes: merged a local LoRA adapter into BF16 weights, converted the result "
        "to GGUF, then produced Q4_K_M and Q5_K_M using a calibration importance matrix.\n"
        f"llama.cpp revision: {LLAMA_COMMIT}\n"
        "Model quality and production deployment are not accepted by this transfer.\n",
        encoding="ascii",
    )
    manifest = {"schema": 1, "model": MODEL_ID, "revision": revision, "llama_commit": LLAMA_COMMIT,
                "files": {name: file_summary(stage / name) for name in sorted(RELEASE_NAMES | set(license_files))}}
    write_json(stage / MANIFEST, manifest)
    return manifest


def quantize(args) -> dict:
    source = llama_source(args.llama_src)
    imatrix, quant = build_tools(args.build_dir)
    args.merged = trusted_dir(args.merged)
    revision = checked_revision(read_json(args.merged / ".aura-merge.json"))
    license_files = model_license(args.merged)
    with publish_dir(args.output) as stage:
        bf16, matrix = ".private-base.gguf", ".private-imatrix.gguf"
        rows, chunks = conversion(args, source, imatrix, stage, bf16_name=bf16, matrix_name=matrix)
        manifest = produce_pair(args, stage, bf16=bf16, matrix=matrix, quant=quant, revision=revision,
                                license_files=license_files)
    return {"status": "generated_not_model_accepted", "calibration_rows": rows, "calibration_chunks": chunks,
            "manifest_sha256": file_summary(args.output / MANIFEST)["sha256"], **manifest}


def prepare(args) -> dict:
    source = llama_source(args.llama_src)
    imatrix, _ = build_tools(args.build_dir)
    args.merged = trusted_dir(args.merged)
    revision = checked_revision(read_json(args.merged / ".aura-merge.json"))
    license_files = model_license(args.merged)
    with publish_dir(args.output) as stage:
        rows, chunks = conversion(args, source, imatrix, stage,
                                  bf16_name=PREPARED_BF16, matrix_name=PREPARED_MATRIX)
        copy_license(license_files, stage)
        receipt = {"schema": 1, "model": MODEL_ID, "revision": revision, "dtype": "BF16",
                   "llama_commit": LLAMA_COMMIT, "calibration_rows": rows, "calibration_chunks": chunks,
                   "files": {name: file_summary(stage / name, limit) for name, limit in
                             preparation_files(license_files).items()}}
        write_json(stage / PREPARATION, receipt)
    return {"status": "local_preparation_saved_not_transferable", "calibration_rows": rows,
            "calibration_chunks": chunks, "preparation_sha256": file_summary(args.output / PREPARATION)["sha256"]}


def preparation_files(license_files):
    return {PREPARED_BF16: MAX_FILE, PREPARED_MATRIX: MATRIX_LIMIT,
            **{name: 64 * 1024 for name in license_files}}


def quantize_prepared(args) -> dict:
    directory = trusted_dir(args.prepared)
    dest = trusted_dir(args.output.parent) / args.output.name
    info = directory.lstat()
    if (info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700
            or dest.is_relative_to(directory) or directory.is_relative_to(dest)
            or not re.fullmatch(r"[0-9a-f]{64}", args.preparation_sha256)):
        raise Invalid("Özel hazırlık dizini, ayrı çıktı ve bağımsız SHA-256 gerekli.")
    receipt = read_json(directory / PREPARATION, 64 * 1024, digest=args.preparation_sha256)
    revision = checked_revision(receipt)
    license_files = model_license(directory)
    # Verify the same license bytes passed into the transfer, and strictly
    # separate the private BF16/imatrix stage from the transferable release.
    files = preparation_files(license_files)
    hashes = {name: file_summary(directory / name, limit) for name, limit in files.items()
              if name not in license_files}
    hashes.update({name: {"bytes": len(blob), "sha256": hashlib.sha256(blob).hexdigest()}
                   for name, blob in license_files.items()})
    rows, chunks = receipt.get("calibration_rows"), receipt.get("calibration_chunks")
    if (receipt.get("llama_commit") != LLAMA_COMMIT or type(rows) is not int or rows < 8
            or type(chunks) is not int or not 4 <= chunks <= 256
            or receipt.get("files") != hashes
            or {p.name for p in directory.iterdir()} != set(files) | {PREPARATION}
            or imatrix_chunks(directory / PREPARED_MATRIX) != chunks):
        raise Invalid("BF16 hazırlık dosyaları veya özetleri eşleşmiyor.")
    _, quant = build_tools(args.build_dir)
    requested = getattr(args, "q4_resume_dir", None)
    resume_dir = None
    if requested is not None:
        resume_parent = trusted_dir(requested.parent)
        mode = resume_parent.lstat()
        resume_dir = resume_parent / requested.name
        tool_parent = trusted_dir(args.build_dir)
        if (requested.name in {"", ".", ".."} or mode.st_uid != os.getuid()
                or stat.S_IMODE(mode.st_mode) != 0o700
                or any(resume_dir.is_relative_to(path) or path.is_relative_to(resume_dir)
                       for path in (directory, tool_parent, dest))):
            raise Invalid("Q4 devamı için ayrı, özel 0700 üst dizinde yeni bir çalışma yolu gerekli.")
    with publish_dir(args.output) as stage:
        # llama-quantize embeds its imatrix argument in model metadata.
        # Fixed, non-published local aliases prevent host path disclosure and
        # keep the model inputs identical to the one-shot production route.
        bf16, matrix = ".private-base.gguf", ".private-imatrix.gguf"
        (stage / bf16).symlink_to(directory / PREPARED_BF16)
        (stage / matrix).symlink_to(directory / PREPARED_MATRIX)
        manifest = produce_pair(args, stage, bf16=bf16, matrix=matrix, quant=quant, revision=revision,
                                license_files=license_files, q4_resume=resume_dir)
    return {"status": "generated_not_model_accepted", "calibration_rows": rows, "calibration_chunks": chunks,
            "manifest_sha256": file_summary(args.output / MANIFEST)["sha256"], **manifest}


def from_run(args) -> dict:
    # Production chaining: no data/adapter identity overrides and no optimizer
    # state is loaded. These two conversions run CPU-only.
    import train_local as training

    run, base, output = (training.local(path) for path in (args.run_dir, args.base, args.output))
    training.private_dir(run)
    target_parent = trusted_dir(output.parent)
    if (output.exists() or output.is_symlink() or
            any(output.is_relative_to(path) or path.is_relative_to(output) for path in (run, base))):
        raise Invalid("Yeni GGUF aktarım dizini model ve eğitim dizinlerinden ayrı olmalı.")
    if not training.file_ready(run / training.RUN, max_bytes=1024**2):
        raise Invalid("Model Factory eğitim kaydı bulunamadı.")
    with training.run_lock(run):
        identity = training.read_json(run / training.RUN)
        adapter = run / "adapter"
        training.private_dir(adapter)
        if training.read_json(adapter / "aura-adapter.json") != identity:
            raise Invalid("Yayımlanmış adapter eğitim kimliğiyle eşleşmiyor.")
        revision = base_revision(base)
        digest, licenses = identity.get("dataset_sha256"), identity.get("licenses")
        precision, steps = identity.get("precision"), identity.get("max_steps")
        languages = gate.receipt_languages(identity)
        if (any(identity.get(k) != v for k, v in training.source(revision).items())
                or not training.layout.valid_identity(identity) or precision not in ("fp16", "bf16")
                or type(steps) is not int or not 1 <= steps <= 100000
                or not isinstance(digest, str) or not re.fullmatch(r"[a-f0-9]{64}", digest)
                or not isinstance(licenses, list) or not licenses or
                not all(isinstance(item, str) for item in licenses)
                or sorted(set(licenses)) != licenses):
            raise Invalid("Eğitim model, Parquet veya lisans kimliği geçersiz.")
        checkpoints = run / "checkpoints"
        training.private_dir(checkpoints)
        training.verify_checkpoint(checkpoints / f"checkpoint-{steps}", steps, require_scaler=precision == "fp16")
        trained = file_summary(adapter / "adapter_model.safetensors")
        # Reject the wrong artifact before loading third-party dependencies.
        snapshot = file_summary(args.dataset, MAX_ARTIFACT_BYTES)
        if not hmac.compare_digest(snapshot["sha256"], digest):
            raise Invalid("Parquet, eğitimdeki onaylı SHA-256 ile eşleşmiyor.")
        source = llama_source(args.llama_src)
        build_tools(args.build_dir)
        with tempfile.TemporaryDirectory(prefix=".aura-run-merge-", dir=target_parent) as work:
            merged = Path(work) / "merged"
            corpus = Path(work) / ".private-calibration.txt"
            os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1")
            # merge() loads and saves this same local tokenizer unchanged.
            # Reject unusable calibration before allocating BF16 model weights.
            calibrated = write_calibration(argparse.Namespace(
                merged=base, dataset=args.dataset, dataset_sha256=digest, allow_license=licenses,
                allow_language=languages,
            ), corpus)
            # End the model-owning process before starting conversion/imatrix.
            # Unloading a Python object alone does not guarantee that Torch's
            # allocations and tensor-backed mappings are returned to the OS.
            invoke("BF16 birleştirme", [
                sys.executable, "-B", str(Path(__file__).resolve()), "merge",
                "--base", str(base), "--adapter", str(adapter), "--output", str(merged),
            ], Path(work))
            if file_summary(adapter / "adapter_model.safetensors") != trained:
                raise Invalid("Adapter BF16 birleştirme sırasında değişti.")
            transform = prepare if getattr(args, "prepare_only", False) else quantize
            result = transform(argparse.Namespace(**{
                **vars(args), "llama_src": source, "merged": merged, "output": output,
                "dataset_sha256": digest, "allow_license": licenses, "allow_language": languages,
                "_calibration": (corpus, calibrated),
            }))
    return {**result, "source_optimizer_steps": steps, "adapter_sha256": trained["sha256"]}


def verified_transfer_manifest(directory: Path, manifest_sha256: str, *, inspect_quants=()) -> dict:
    """Verify every file; a selected GGUF can be parsed and hashed in one pass."""
    directory = trusted_dir(directory)
    if any(quant not in QUANTS for quant in inspect_quants):
        raise Invalid("Beklenen GGUF biçimi geçersiz.")
    inspected = {f"aura-qwen3-4b-{quant}.gguf": quant for quant in inspect_quants}
    if not re.fullmatch(r"[a-f0-9]{64}", manifest_sha256):
        raise Invalid("Bağımsız aktarım manifest özeti eşleşmiyor.")
    manifest = read_json(directory / MANIFEST, 64 * 1024, digest=manifest_sha256)
    revision = manifest.get("revision")
    expected_names = RELEASE_NAMES | ({"NOTICE"} if (directory / "NOTICE").exists() else set())
    if (manifest.get("schema") != 1 or manifest.get("model") != MODEL_ID
            or not isinstance(revision, str) or not re.fullmatch(r"[a-f0-9]{40}", revision)
            or revision == "0" * 40 or manifest.get("llama_commit") != LLAMA_COMMIT
            or not isinstance(manifest.get("files"), dict) or set(manifest["files"]) != expected_names
            or {p.name for p in directory.iterdir()} != expected_names | {MANIFEST}):
        raise Invalid("Beklenen tam aktarım dosya kümesi bulunamadı.")
    for name in sorted(expected_names):
        limit = MAX_FILE if name.endswith(".gguf") else 64 * 1024
        expected = manifest["files"][name]
        if name in inspected:
            if (not isinstance(expected, dict) or type(expected.get("bytes")) is not int
                    or not isinstance(expected.get("sha256"), str)):
                raise Invalid("GGUF aktarım kaydı geçersiz.")
            model = inspect_gguf.inspect(directory / name, expected["sha256"], inspected[name],
                                         MAX_FILE // 1024**2)
            info = {"bytes": model["bytes"], "sha256": model["sha256"]}
        else:
            info = file_summary(directory / name, limit)
        if info != expected:
            raise Invalid("Aktarım dosyasının boyutu veya özeti eşleşmiyor.")
    return manifest


def verify_transfer(args) -> dict:
    verified_transfer_manifest(args.directory, args.manifest_sha256)
    return {"status": "transfer_bytes_verified_not_model_accepted",
            "manifest_sha256": args.manifest_sha256}


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Yerel Model Factory: BF16, GGUF, Importance Matrix ve aktarım")
    commands = p.add_subparsers(dest="step", required=True)
    src = commands.add_parser("fetch-source", help="Sabit llama.cpp commit’ini özel yeni dizine indir")
    src.add_argument("--output", required=True, type=Path)
    setup = commands.add_parser("setup-tools", help="Sabit kaynağı indir ve CPU araçlarını tek adımda hazırla")
    setup.add_argument("--workspace", required=True, type=Path)
    setup.add_argument("--jobs", default=2, type=bounded_int(1, 16))
    b = commands.add_parser("build", help="Sabit llama.cpp kaynaklarından CPU araçlarını derle")
    b.add_argument("--llama-src", required=True, type=Path)
    b.add_argument("--build-dir", required=True, type=Path)
    b.add_argument("--jobs", default=2, type=bounded_int(1, 16))
    m = commands.add_parser("merge", help="Yerel LoRA adaptörünü BF16 birleştir")
    for flag in ("base", "adapter", "output"):
        m.add_argument("--" + flag, required=True, type=Path)
    q = commands.add_parser("quantize", help="BF16 GGUF, imatrix, Q4_K_M/Q5_K_M ve aktarım adayını üret")
    prep = commands.add_parser("prepare", help="BF16 GGUF ve imatrix'i tekrar kullanım için özel dizine yaz")
    for item in (q, prep):
        for flag in ("llama-src", "build-dir", "merged", "dataset", "output"):
            item.add_argument("--" + flag, required=True, type=Path)
        item.add_argument("--dataset-sha256", required=True)
        item.add_argument("--allow-license", required=True, action="append")
        gate.add_language_option(item)
        item.add_argument("--context", type=bounded_int(256, 4096), default=512)
        item.add_argument("--chunks", type=bounded_int(4, 256), default=32)
        item.add_argument("--threads", type=bounded_int(1, 32), default=4)
    reuse = commands.add_parser("quantize-prepared", help="SHA-256 sabitli özel hazırlıktan iki GGUF üret")
    for flag in ("prepared", "build-dir", "output"):
        reuse.add_argument("--" + flag, required=True, type=Path)
    reuse.add_argument("--preparation-sha256", required=True)
    reuse.add_argument("--q4-resume-dir", type=Path,
                       help="Başarılı Q4 çıktısını Q5 kesintisine karşı ayrı özel dizinde sakla")
    reuse.add_argument("--threads", type=bounded_int(1, 32), default=4)
    for item in (q, reuse):
        item.add_argument("--runtime-context", type=bounded_int(256, 32768), default=4096)
    trained = commands.add_parser("from-run", help="Tamamlanmış yerel eğitimden doğrudan Q4_K_M/Q5_K_M üret")
    for flag in ("run-dir", "base", "llama-src", "build-dir", "dataset", "output"):
        trained.add_argument("--" + flag, required=True, type=Path)
    trained.add_argument("--prepare-only", action="store_true",
                         help="Yalnız özel BF16 GGUF ve imatrix hazırla; nicemlemeyi daha sonra çalıştır")
    trained.add_argument("--context", type=bounded_int(256, 4096), default=512)
    trained.add_argument("--runtime-context", type=bounded_int(256, 32768), default=4096)
    trained.add_argument("--chunks", type=bounded_int(4, 256), default=32)
    trained.add_argument("--threads", type=bounded_int(1, 32), default=4)
    v = commands.add_parser("verify-transfer", help="Oracle hazırlık dosyalarını çevrimdışı doğrula")
    v.add_argument("--directory", required=True, type=Path)
    v.add_argument("--manifest-sha256", required=True)
    return p


def main() -> int:
    p = parser()
    args = p.parse_args()
    if sys.platform != "linux":
        p.exit(2, "Ayrı Linux veya WSL2 Model Factory ortamı gerekli.\n")
    try:
        report = {"fetch-source": fetch_source, "setup-tools": setup_tools, "build": build, "merge": merge, "quantize": quantize, "prepare": prepare,
                  "quantize-prepared": quantize_prepared, "from-run": from_run, "verify-transfer": verify_transfer}[args.step](args)
    except (Invalid, gate.ValidationError, inspect_gguf.Invalid) as exc:
        p.exit(2, f"{exc}\n")
    except (ImportError, OSError, ValueError, RuntimeError, subprocess.SubprocessError):
        p.exit(2, "Yerel üretim adımı tamamlanmadı; bağımlılıkları, girişleri ve boş alanı kontrol et.\n")
    print(json.dumps(report, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
