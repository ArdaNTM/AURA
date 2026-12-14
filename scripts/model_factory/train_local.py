"""Train a Qwen adapter on reviewed local Parquet using a single NVIDIA GPU."""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import fnmatch
import hashlib
import re
import json
import os
from pathlib import Path
import shutil
import stat
import sys
import tempfile
import time

import dataset_manifest as gate
from plan_training import MODEL_ID, pinned_revision
from produce_gguf import file_summary, flush_directory, rename_no_replace
import pretoken_cache as cache
import verify_collator as col
import verify_dataset as data
import verify_tokenizer as tok
import training_layout as layout
from packed_collator import collate_group
from steady_metrics import cuda_meter

SOURCE = ".aura-source.json"
RUN = "aura-run.json"
STRICT_FIT_PROFILE = "qlora-nf4-r8-fp16-256-deterministic-v1"
DONE = ".aura-checkpoint-complete"
MODEL_FILES = ("LICENSE", "NOTICE", "config.json", "generation_config.json", "tokenizer.json",
               "tokenizer_config.json", "special_tokens_map.json", "vocab.json",
               "merges.txt", "chat_template.jinja", "model*.safetensors",
               "model.safetensors.index.json")
# Content-addressed LFS objects from the fixed official Hub revision.
# The transfer cache is not an integrity authority.
PRODUCTION_REVISION = "cdbee75f17c01a7cc42f958dc650907174af0554"
PRODUCTION_LFS = {
    "model-00001-of-00003.safetensors": (3957900840, "75311d91bb08cf0b882913da464a1e722a31fb44db35208663487efb7a3d8ed6"),
    "model-00002-of-00003.safetensors": (3987450520, "0b48adbb1f60e901153d91907ba11ce63bd4b8b584482e730f48808d055dfba1"),
    "model-00003-of-00003.safetensors": (99630640, "7dd39ccca5e4de123c74c14af44c9bf2eb75df33b4614382af0134528e060d5d"),
    "tokenizer.json": (11422654, "aeb13307a71acd8fe81861d94ad54ab689df773318809eed3cbe794b4492dae4"),
}
CHECKPOINT_FILES = ("adapter_config.json", "adapter_model.safetensors", "optimizer.pt",
                    "scheduler.pt", "trainer_state.json", "rng_state.pth")
MAX_PREPARED_TOKENS = 2_000_000


def require(condition, message):
    if not condition:
        raise gate.ValidationError(message)


def file_ready(path, *, max_bytes=None):
    info = path.lstat() if path.exists() or path.is_symlink() else None
    return (info is not None and stat.S_ISREG(info.st_mode) and info.st_size > 0
            and (max_bytes is None or info.st_size <= max_bytes))


def read_json(path):
    require(file_ready(path, max_bytes=1024**2), "Beklenen yerel kimlik dosyası yok veya geçersiz.")
    return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=gate.unique_object)


def write_json(path, value):
    with path.open("x", encoding="utf-8") as stream:
        json.dump(value, stream, sort_keys=True)
        stream.write("\n")


def source(revision):
    return {"schema": 1, "repo_id": MODEL_ID, "revision": pinned_revision(revision)}


def local(path):
    path = path.absolute()
    require(path == path.resolve() and path != Path("/mnt") and Path("/mnt") not in path.parents,
            "Model ve çalışma alanı için bağlı Windows sürücüsü değil Linux yerel yolu kullan.")
    return path


def private_dir(path):
    info = path.lstat()
    require(stat.S_ISDIR(info.st_mode) and info.st_uid == os.getuid() and not info.st_mode & 0o077,
            "Klasör bu kullanıcıya ait ve 0700 izinli olmalı.")


@contextmanager
def gpu_lease(path):
    """Optional Model Factory ownership of the same inode as inference pull."""
    if path is None:
        yield
        return
    require(sys.platform == "linux", "Ortak GPU kira dizini Linux veya WSL2 gerektirir.")
    import fcntl

    require(path.anchor == "/" and path != Path("/") and ".." not in path.parts
            and path != Path("/mnt") and Path("/mnt") not in path.parents,
            "Ortak GPU kira dizini mutlak, bağlantısız bir Linux yolu olmalı.")
    flags = os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
    opened = os.open(path.anchor, os.O_PATH | flags)
    try:
        # Open each component relative to its verified parent. No link may
        # redirect this lease to a different directory while validating it.
        for index, part in enumerate(path.parts[1:], 2):
            next_fd = os.open(part, (os.O_RDONLY if index == len(path.parts) else os.O_PATH) | flags,
                              dir_fd=opened)
            os.close(opened)
            opened = next_fd
        info = os.fstat(opened)
        require(stat.S_ISDIR(info.st_mode) and info.st_uid == os.getuid()
                and stat.S_IMODE(info.st_mode) == 0o700,
                "Ortak GPU kira dizini bu hesaba ait ve 0700 izinli olmalı.")
        try:
            fcntl.flock(opened, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise gate.ValidationError("Ortak GPU kira dizini meşgul; CUDA işlemi başlatılmadı.") from None
    except OSError:
        os.close(opened)
        raise gate.ValidationError("Ortak GPU kira dizini bağlantısız ve erişilebilir olmalı.") from None
    except BaseException:
        os.close(opened)
        raise
    try:
        yield
    finally:
        os.close(opened)


def base_ready(path):
    for name in ("config.json", "tokenizer.json", "tokenizer_config.json"):
        require(file_ready(path / name), "Model yapılandırması veya tokenizer eksik.")
    require(read_json(path / "config.json").get("model_type") == "qwen3", "Model Qwen3 değil.")
    shards = sorted(path.glob("model*.safetensors"))
    require(shards and all(file_ready(shard) for shard in shards), "Model safetensors dosyası eksik.")
    index = path / "model.safetensors.index.json"
    if index.exists():
        mapping = read_json(index).get("weight_map")
        require(isinstance(mapping, dict) and all(isinstance(s, str) for s in mapping.values())
                and set(mapping.values()) == {s.name for s in shards}, "Model parça listesi tutarsız.")
    else:
        require(len(shards) == 1 and shards[0].name == "model.safetensors", "Model parça dizini eksik.")


def verify_production_weights(path, revision):
    require(revision == PRODUCTION_REVISION,
            "Deneysel profil yalnız onaylı Qwen3 4B revision ile çalışır.")
    for name, (size, sha) in PRODUCTION_LFS.items():
        item = path / name
        require(file_ready(item) and item.stat().st_size == size
                and file_summary(item, size)["sha256"] == sha,
                "Sabit Qwen ağırlığı veya tokenizer SHA-256 ile eşleşmedi.")


def snapshot_files(download, revision):

    base_ready(download)
    entries = sorted(p for p in download.iterdir() if p.name != ".cache")
    require(all(any(fnmatch.fnmatchcase(p.name, pattern) for pattern in MODEL_FILES)
                and file_ready(p) for p in entries), "İndirme alanında beklenmeyen dosya var.")
    require(file_ready(download / "LICENSE", max_bytes=64 * 1024),
            "Temel modelin lisans dosyası eksik.")
    if revision == PRODUCTION_REVISION:
        verify_production_weights(download, revision)
    return entries


def snapshot(args):
    require(sys.platform == "linux", "Model indirmesi Linux veya WSL2 Ubuntu gerektirir.")
    import fcntl
    from huggingface_hub import snapshot_download

    identity = source(args.revision)
    os.environ["HF_HUB_DISABLE_IMPLICIT_TOKEN"] = "1"
    os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
    models = local(args.models_dir)
    models.mkdir(parents=True, mode=0o700, exist_ok=True)
    private_dir(models)
    dest = models / args.revision
    pending = models / (".aura-download-" + args.revision)
    flags = os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open(models, os.O_RDONLY | flags)
    try:
        try:
            # A directory inode lease is automatically released after SIGKILL.
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise gate.ValidationError("Model alanı meşgul; başka bir indirme başlatılmadı.") from None
        require(not dest.exists() and not dest.is_symlink(), "Model hedefi zaten var; üzerine yazılmadı.")
        legacy = models / (args.revision + ".lock")
        require(not legacy.exists() and not legacy.is_symlink(),
                "Önceki indiricinin kilidi var. Eski işlem yoksa kilidi ayrı bir konuma taşı.")
        resumed = pending.exists() or pending.is_symlink()
        if not resumed:
            with tempfile.TemporaryDirectory(prefix=".aura-download-setup-", dir=models) as tmp:
                stage = Path(tmp) / "pending"
                stage.mkdir(mode=0o700)
                (stage / "download").mkdir(mode=0o700)
                write_json(stage / SOURCE, identity)
                with (stage / SOURCE).open("rb") as stream:
                    os.fsync(stream.fileno())
                flush_directory(stage)
                src_fd = os.open(tmp, os.O_RDONLY | flags)
                try:
                    rename_no_replace(src_fd, stage.name, fd, pending.name)
                    os.fsync(fd)
                finally:
                    os.close(src_fd)
        private_dir(pending)
        require(read_json(pending / SOURCE) == identity, "Devam alanının indirme kimliği eşleşmiyor.")
        download = pending / "download"
        private_dir(download)
        def inaccessible(exc):
            raise exc

        for root, dirs, filenames in os.walk(download, followlinks=False, onerror=inaccessible):
            require(all(stat.S_ISDIR((Path(root) / name).lstat().st_mode) for name in dirs)
                    and all(stat.S_ISREG((Path(root) / name).lstat().st_mode) for name in filenames),
                    "Devam alanında bağlantı veya özel dosya var; indirme başlatılmadı.")
        snapshot_download(repo_id=MODEL_ID, revision=args.revision, local_dir=download,
                          endpoint="https://huggingface.co", allow_patterns=list(MODEL_FILES),
                          token=False, max_workers=2)
        entries = snapshot_files(download, args.revision)
        with tempfile.TemporaryDirectory(prefix=".aura-download-publish-", dir=models) as tmp:
            stage = Path(tmp) / "model"
            stage.mkdir(mode=0o700)
            for original in entries:
                # Same local filesystem; no second 8 GB copy. The Hub's
                # metadata and partial data remain in the private work area.
                os.link(original, stage / original.name, follow_symlinks=False)
                with (stage / original.name).open("rb") as stream:
                    os.fsync(stream.fileno())
            write_json(stage / SOURCE, identity)
            with (stage / SOURCE).open("rb") as stream:
                os.fsync(stream.fileno())
            flush_directory(stage)
            src_fd = os.open(tmp, os.O_RDONLY | flags)
            try:
                rename_no_replace(src_fd, stage.name, fd, dest.name)
                os.fsync(fd)
                os.fsync(src_fd)
            finally:
                os.close(src_fd)
        # Publication has succeeded. An operator can still use the model
        # if a crash or cleanup failure leaves the private resumable area.
        shutil.rmtree(pending, ignore_errors=True)
    finally:
        os.close(fd)
    return {"status": "model_snapshot_ready", "reused_download_area": resumed, **identity}


def encode_chat(tokenizer, messages, max_length):
    turns = [(m["role"], m["content"]) for m in messages]
    require(not any(mark and mark in text for _, text in turns for mark in tokenizer.all_special_tokens),
            "İleti metni ayrılmış Qwen kontrol işareti içeriyor.")
    expected, spans = tok.expected_chat(turns)
    rendered = tokenizer.apply_chat_template(messages, tokenize=False, add_generation_prompt=False)
    require(rendered == expected, "Qwen sohbet şablonu veya metin sınırları beklenen biçimde değil.")
    item = tokenizer(rendered, add_special_tokens=False, return_offsets_mapping=True, truncation=False)
    ids = item["input_ids"]
    require(0 < len(ids) <= max_length, "Örnek bağlam sınırı dışında; sessizce kesilmedi.")
    labels, _ = tok.derive_labels(rendered, ids, item["offset_mapping"], spans, set(tokenizer.all_special_ids))
    # Also teach EOS immediately after each assistant turn, without labeling prompt text.
    assistant_ends = {right for _, right in spans}
    stops = 0
    for pos, (token, (start, end)) in enumerate(zip(ids, item["offset_mapping"], strict=True)):
        if token == tokenizer.eos_token_id and start in assistant_ends and rendered[start:end] == tok.END:
            labels[pos] = token
            stops += 1
    require(stops == len(spans), "Yanıt sonu Qwen EOS işareti doğrulanamadı.")
    return ids, labels


def checkpoint_files(require_scaler=False):
    return (*CHECKPOINT_FILES, "scaler.pt") if require_scaler else CHECKPOINT_FILES


def verify_checkpoint(path, step, *, require_scaler=False):
    require(path.is_dir() and not path.is_symlink(), "Devam noktası bulunamadı.")
    require(all(file_ready(path / name) for name in (*checkpoint_files(require_scaler), DONE)),
            "Devam noktası eksik veya tamamlanmamış.")
    require(read_json(path / DONE) == {"step": step}
            and read_json(path / "trainer_state.json").get("global_step") == step,
            "Devam noktası adımı eşleşmiyor.")


@contextmanager
def run_lock(run, *, create=True):
    """Linux releases an advisory lease even after a hard process stop."""
    import fcntl

    flags = os.O_RDWR | os.O_CREAT if create else os.O_RDONLY
    fd = os.open(run / ".training.lock", flags | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    try:
        info = os.fstat(fd)
        require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid()
                and info.st_nlink == 1 and not info.st_mode & 0o077,
                "Özel eğitim kilidi geçersiz.")
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise gate.ValidationError("Bu çalışma için eğitim zaten sürüyor.") from None
        # Keep the inode in place so two processes cannot hold different locks.
        yield
    finally:
        os.close(fd)


def resume_checkpoint(run, step, identity):
    require(not (run / "adapter").exists() and not (run / "adapter").is_symlink(),
            "Bitmiş adapter zaten var.")
    checkpoints = run / "checkpoints"
    private_dir(checkpoints)
    entries = [p.name[11:] for p in checkpoints.glob("checkpoint-*")]
    require(all(re.fullmatch(r"[1-9][0-9]{0,5}", n) for n in entries),
            "Beklenmeyen checkpoint adı var.")
    found = [int(n) for n in entries]
    require(0 < step <= identity["max_steps"] and max(found, default=0) == step,
            "Yalnız son tamamlanmış nokta ile devam edilir.")
    path = checkpoints / f"checkpoint-{step}"
    verify_checkpoint(path, step, require_scaler=identity["precision"] == "fp16")
    return path


def checkpoint_identity(point, step, identity, expected=None):
    """Pin the bytes consumed by resume, without deserializing any artifact."""
    records = []
    for name in sorted((*checkpoint_files(identity["precision"] == "fp16"), DONE)):
        path = point / name
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as stream:
            before = os.fstat(stream.fileno())
            require(stat.S_ISREG(before.st_mode) and before.st_size > 0 and before.st_nlink == 1
                    and before.st_uid == os.getuid(), "Checkpoint dosyası özel normal dosya olmalı.")
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
            after = path.lstat()
            require((before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns, before.st_ctime_ns)
                    == (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns, after.st_ctime_ns),
                    "Checkpoint özeti alınırken dosya değişti.")
            records.append([name, before.st_size, digest])
    canonical = json.dumps({"schema": 1, "step": step, "run": identity, "files": records},
                           sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    checksum = hashlib.sha256(canonical.encode("ascii")).hexdigest()
    require(expected is None or checksum == expected,
            "Checkpoint baytları onaylanan SHA-256 ile eşleşmiyor.")
    return checksum


def plan_resume(args):
    """Report exact continuation arguments without importing a model or loading a checkpoint."""
    require(sys.platform == "linux", "Bu işlem Linux veya WSL2 Ubuntu gerektirir.")
    run = local(args.run_dir)
    private_dir(run)
    with run_lock(run, create=False):
        path = run / RUN
        require(file_ready(path, max_bytes=1024**2), "Özel çalışma kimliği bulunamadı.")
        raw = path.read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        identity = json.loads(raw, object_pairs_hook=gate.unique_object)
        require(type(identity) is dict and digest == args.run_identity_sha256,
                "Onaylanan çalışma kimliği özetiyle eşleşmiyor.")
        expected = source(args.revision)
        numeric = {"max_length": (128, col.MAX_CONTEXT), "max_steps": (1, 100000),
                   "save_steps": (1, 100000), "accumulate": (1, 64), "seed": (0, 2**32-1)}
        licenses = identity.get("licenses")
        languages = gate.receipt_languages(identity)
        require(set(identity) - {"execution", "languages"} == set(expected) | set(numeric) |
                {"precision", "profile", "licenses", "dataset_sha256"} and
                all(identity.get(k) == v for k, v in expected.items()) and
                layout.valid_identity(identity) and
                all(type(identity.get(k)) is int and a <= identity[k] <= b for k, (a, b) in numeric.items()) and
                identity["max_length"] % 8 == 0 and identity["save_steps"] <= identity["max_steps"] and
                type(licenses) is list and bool(licenses) and
                all(gate.exact(x, gate.LICENSE) and x.upper() not in
                    {"NONE", "NOASSERTION", "UNKNOWN", "UNLICENSED"} for x in licenses) and
                sorted(set(licenses)) == licenses and
                identity.get("dataset_sha256") == args.dataset_sha256 and
                re.fullmatch(r"[a-f0-9]{64}", args.dataset_sha256),
                "Çalışma modeli, Parquet veya devam parametreleri geçersiz.")
        point = resume_checkpoint(run, args.resume_step, identity)
        checksum = checkpoint_identity(point, args.resume_step, identity, getattr(args, "checkpoint_sha256", None))
        recipe = ["--dataset-sha256", args.dataset_sha256, "--resume-step", str(args.resume_step),
                  "--checkpoint-sha256", checksum]
        for field in ("max_length", "max_steps", "save_steps", "accumulate", "seed"):
            flag = "steps" if field == "max_steps" else field.replace("_", "-")
            recipe.extend(["--" + flag, str(identity[field])])
        for license_id in licenses:
            recipe.extend(["--allow-license", license_id])
        for lang in languages or ():
            recipe.extend(["--allow-language", lang])
        recipe.extend(layout.resume_options(identity))
        return {"status": "checkpoint_resume_plan_only", "run_identity_sha256": digest,
                "precision": identity["precision"], "revision": args.revision,
                "checkpoint_sha256": checksum, "train_arguments": recipe}


def make_collator(torch, tokenizer, max_length):
    def collator(rows):
        batch = col.collate([(row["input_ids"], row["labels"]) for row in rows],
                             pad_id=tokenizer.pad_token_id, max_sequence_tokens=max_length, align=8)
        return {key: torch.tensor(value, dtype=torch.long) for key, value in batch.items()}

    return collator


def checkpoint_callback(callback_base, *, require_scaler=False, pause_after=None):
    class MarkCheckpoint(callback_base):
        def on_save(self, config, state, control, **kwargs):
            point = Path(config.output_dir) / f"checkpoint-{state.global_step}"
            require(all(file_ready(point / name) for name in checkpoint_files(require_scaler)),
                    "Checkpoint tamamlanamadı: optimizer, zamanlayıcı, adapter veya FP16 scaler eksik.")
            write_json(point / DONE, {"step": state.global_step})
            if state.global_step == pause_after:
                verify_checkpoint(point, state.global_step, require_scaler=require_scaler)
                control.should_training_stop = True
            return control

    return MarkCheckpoint()


def validate_pause(pause_after, steps, save_steps, resume_step):
    if pause_after is not None:
        require((resume_step or 0) < pause_after < steps and pause_after % save_steps == 0,
                "Duraklatma adımı, toplamdan önce gelen ve son devam noktasından sonraki düzenli checkpoint olmalı.")


PROGRESS = "aura-training-progress.json"
PROGRESS_STATUS = {"running", "checkpoint_paused", "adapter_saved", "failed", "interrupted", "cuda_oom"}
PROGRESS_KEYS = {"schema", "status", "step", "total_steps", "resumed_from", "elapsed_seconds",
                 "loss", "eval_loss", "peak_cuda_allocated_bytes", "peak_cuda_reserved_bytes"}


def progress_number(value, *, integer=False):
    if (type(value) is int or (not integer and type(value) is float)) and 0 <= value <= 2**53:
        return value
    return None


def read_progress(run):
    private_dir(run)
    with os.fdopen(os.open(run / PROGRESS, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
        info = os.fstat(stream.fileno())
        require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid() and info.st_nlink == 1
                and stat.S_IMODE(info.st_mode) == 0o600 and 0 < info.st_size <= 4096,
                "Özel eğitim ilerleme kaydı geçersiz.")
        raw = stream.read(4097)
    require(len(raw) <= 4096, "Eğitim ilerleme kaydı çok büyük.")
    record = json.loads(raw, object_pairs_hook=gate.unique_object)
    require(isinstance(record, dict) and set(record) == PROGRESS_KEYS
            and type(record["schema"]) is int and record["schema"] == 1
            and isinstance(record["status"], str) and record["status"] in PROGRESS_STATUS,
            "Eğitim ilerleme kaydı geçersiz.")
    for name in ("step", "total_steps", "resumed_from", "elapsed_seconds"):
        require(progress_number(record[name], integer=name != "elapsed_seconds") is not None,
                "Eğitim ilerleme sayacı geçersiz.")
    require(0 <= record["resumed_from"] <= record["step"] <= record["total_steps"] <= 100000,
            "Eğitim ilerleme adımı geçersiz.")
    for name in ("loss", "eval_loss", "peak_cuda_allocated_bytes", "peak_cuda_reserved_bytes"):
        require(record[name] is None or progress_number(record[name], integer=name.endswith("_bytes")) is not None,
                "Eğitim ilerleme ölçümü geçersiz.")
    return record


class TrainingProgress:
    def __init__(self, run, steps, resumed, cuda=None):
        self.run = run
        self.steps = steps
        self.resumed = self.step = resumed
        self.cuda = cuda
        self.started = time.monotonic()
        self.loss = self.eval_loss = None

    def _memory(self, method):
        if self.cuda is not None:
            try:
                return progress_number(getattr(self.cuda, method)(0), integer=True)
            except Exception:
                # A partially initialized/failed CUDA runtime may not expose counters.
                pass
        return None

    def record(self, status):
        result = {
            "schema": 1, "status": status, "step": self.step, "total_steps": self.steps,
            "resumed_from": self.resumed, "elapsed_seconds": round(time.monotonic() - self.started, 3),
            "loss": self.loss, "eval_loss": self.eval_loss,
            "peak_cuda_allocated_bytes": self._memory("max_memory_allocated"),
            "peak_cuda_reserved_bytes": self._memory("max_memory_reserved"),
        }
        try:
            with tempfile.NamedTemporaryFile(mode="w", encoding="ascii", dir=self.run, prefix=".progress-",
                                             delete=False) as stream:
                pending = Path(stream.name)
                try:
                    json.dump(result, stream, sort_keys=True, allow_nan=False)
                    stream.write("\n")
                    stream.flush()
                    os.fsync(stream.fileno())
                    pending.replace(self.run / PROGRESS)
                finally:
                    pending.unlink(missing_ok=True)
        except OSError:
            # Progress is observational. A failed sample must not interrupt training
            # or change whether a published adapter is reported as saved.
            if not getattr(self, "_warned", False):
                print("Eğitim ilerleme dosyası yazılamadı; son kayıt güncel olmayabilir.", file=sys.stderr)
                self._warned = True
        return result

    @contextmanager
    def track(self):
        self.record("running")
        try:
            yield
        except BaseException as exc:
            status = ("interrupted" if isinstance(exc, KeyboardInterrupt) else
                      "cuda_oom" if type(exc).__name__ == "OutOfMemoryError" else "failed")
            self.record(status)
            raise

    def callback(self, callback_base):
        progress = self

        class UpdateProgress(callback_base):
            def on_step_end(self, args, state, control, **kwargs):
                progress.step = state.global_step
                return control

            def on_log(self, args, state, control, logs=None, **kwargs):
                logs = logs or {}
                for name in ("loss", "eval_loss"):
                    if name in logs:
                        value = progress_number(logs[name])
                        setattr(progress, name, round(value, 6) if value is not None else None)
                cadence = max(1, (progress.steps + 49) // 50)
                if ("loss" in logs or "eval_loss" in logs) and (
                        progress.step % cadence == 0 or progress.step == progress.steps):
                    progress.record("running")
                return control

        return UpdateProgress()


def trainer_options(args, checkpoints, *, bf16):
    return dict(output_dir=str(checkpoints), dataset_kwargs={"skip_prepare_dataset": True},
                packing=False, max_length=args.max_length, remove_unused_columns=False,
                per_device_train_batch_size=1, per_device_eval_batch_size=1,
                gradient_accumulation_steps=args.accumulate, gradient_checkpointing=True,
                gradient_checkpointing_kwargs={"use_reentrant": False}, max_steps=args.steps,
                save_strategy="steps", save_steps=args.save_steps, save_total_limit=3,
                eval_strategy="steps", eval_steps=args.save_steps, prediction_loss_only=True,
                learning_rate=2e-4, optim="paged_adamw_8bit", bf16=bf16, fp16=not bf16,
                seed=args.seed, data_seed=args.seed, report_to=[], push_to_hub=False,
                logging_strategy="steps", logging_steps=max(1, (args.steps + 49) // 50),
                disable_tqdm=True)



def recover_final_adapter(model, checkpoint):
    from peft import PeftModel

    return PeftModel.from_pretrained(model, checkpoint, is_trainable=False,
                                    local_files_only=True)


def require_cuda(torch):
    require(torch.cuda.is_available() and torch.cuda.device_count() == 1,
            "Tek görünen NVIDIA CUDA aygıtı gerekli; CPU eğitimi yapılmadı.")
    require(torch.cuda.get_device_capability(0) >= (7, 5), "GPU NF4 için desteklenen CUDA yeteneğine sahip değil.")
    return torch.cuda.is_bf16_supported(including_emulation=False)


def qlora_base(base, torch, *, bf16, attention="sdpa"):
    from peft import prepare_model_for_kbit_training
    from transformers import AutoModelForCausalLM, BitsAndBytesConfig

    dtype = torch.bfloat16 if bf16 else torch.float16
    model = AutoModelForCausalLM.from_pretrained(
        base, quantization_config=BitsAndBytesConfig(load_in_4bit=True,
            bnb_4bit_quant_type="nf4", bnb_4bit_use_double_quant=True, bnb_4bit_compute_dtype=dtype),
        dtype=dtype, local_files_only=True, trust_remote_code=False, use_safetensors=True,
        device_map={"": 0}, attn_implementation=attention)
    model.config.use_cache = False
    return prepare_model_for_kbit_training(model, use_gradient_checkpointing=True,
                                          gradient_checkpointing_kwargs={"use_reentrant": False})


def experimental_base(base, torch, execution, bf16):
    attention = "flash_attention_2" if execution["layout"] == layout.PACK512 else "sdpa"
    if execution["weight_dtype"] == "nf4":
        return qlora_base(base, torch, bf16=bf16, attention=attention)
    from transformers import AutoModelForCausalLM
    model = AutoModelForCausalLM.from_pretrained(base, dtype=torch.bfloat16,
        local_files_only=True, trust_remote_code=False, use_safetensors=True,
        device_map={"": 0}, attn_implementation=attention)
    model.config.use_cache = False
    return model

def build_experimental_datasets(execution, torch, tokenizer, max_length, split_rows, Dataset):
    collator = make_collator(torch, tokenizer, max_length)
    rows = split_rows["train"]
    if execution["layout"] == layout.PACK512:
        plain = collator
        def collator(batch):
            if "packed_rows" not in batch[0]:
                return plain(batch)
            require(len(batch) == 1, "Paketli FA2 yolunda her mikro parti tek fiziksel paket olmalı.")
            packed, _ = collate_group(torch, batch[0]["packed_rows"], context=max_length,
                vocab_size=len(tokenizer), eos_id=tokenizer.eos_token_id,
                pad_id=tokenizer.pad_token_id, backend="flash_attention_2")
            return packed
        rows = [{"packed_rows": [rows[i] for i in g.indices]} for g in layout.plan_packs(rows,max_length)]
    return collator, Dataset.from_list(rows), Dataset.from_list(split_rows["validation"])


def lora_model(model):
    from peft import LoraConfig, get_peft_model

    return get_peft_model(model, LoraConfig(r=8, lora_alpha=16, lora_dropout=0.05,
                          target_modules=["q_proj", "k_proj", "v_proj", "o_proj"], task_type="CAUSAL_LM", bias="none"))


def cuda_smoke(snapshot_path=None, revision=None, max_length=128, *, strict=False, micro_batch=1):
    """Execute one real, bounded NF4 CUDA optimizer step without owner data."""
    require(sys.platform == "linux", "CUDA denemesi Linux veya WSL2 Ubuntu gerektirir.")
    os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", HF_DATASETS_OFFLINE="1",
                      HF_HUB_DISABLE_TELEMETRY="1")
    import torch

    if strict:
        require(snapshot_path is not None, "Deterministik sığma denemesi sabit 4B model gerektirir.")
        require(os.environ.get("CUBLAS_WORKSPACE_CONFIG", ":4096:8") == ":4096:8",
                "Deterministik CUDA sığma profili için CUBLAS_WORKSPACE_CONFIG=:4096:8 gerekli.")
        os.environ["CUBLAS_WORKSPACE_CONFIG"] = ":4096:8"
    bf16 = require_cuda(torch)
    if strict:
        bf16 = False
        torch.use_deterministic_algorithms(True)
        torch.backends.cudnn.benchmark = False
        torch.backends.cuda.matmul.allow_tf32 = False
        torch.backends.cudnn.allow_tf32 = False
        layout.check_headroom(torch.cuda)
    if snapshot_path is not None:
        snapshot_path = local(snapshot_path)
        require(read_json(snapshot_path / SOURCE) == source(revision),
                "Model kaynağı veya commit eşleşmiyor.")
        base_ready(snapshot_path)
        if strict:
            verify_production_weights(snapshot_path, revision)
        config = read_json(snapshot_path / "config.json")
        require(config.get("hidden_size") == 2560 and config.get("num_hidden_layers") == 36
                and config.get("vocab_size") == 151936
                and sum(path.stat().st_size for path in snapshot_path.glob("model*.safetensors")) >= 7_000_000_000,
                "Sabit 4B model yapısı ve ağırlık boyutu doğrulanamadı.")
    import bitsandbytes as bnb
    from datasets import Dataset
    from tokenizers import Tokenizer, models
    from transformers import (AutoTokenizer, PreTrainedTokenizerFast, Qwen3Config, Qwen3ForCausalLM,
                              TrainerCallback, set_seed)
    from transformers.trainer_callback import PrinterCallback
    from trl import SFTConfig, SFTTrainer

    # Synthetic token IDs, no owner text. Both modes exercise the same NF4,
    # LoRA, optimizer and checkpoint paths.
    tokens = ["[UNK]", col.PAD_TOKEN, tok.START, tok.END] + [f"probe{i}" for i in range(60)]
    tokenizer = PreTrainedTokenizerFast(tokenizer_object=Tokenizer(
        models.WordLevel({token: i for i, token in enumerate(tokens)}, unk_token="[UNK]")),
        pad_token=col.PAD_TOKEN, eos_token=tok.END, unk_token="[UNK]",
        additional_special_tokens=[tok.START], model_max_length=128)
    rows = [
        {"input_ids": [2, 4, 5, 6, 7, 8, 9, 3], "labels": [-100, -100, -100, -100, 7, 8, 9, 3]},
        {"input_ids": [2, 5, 6, 7, 8, 9, 10, 3], "labels": [-100, -100, -100, -100, 8, 9, 10, 3]},
    ]
    if snapshot_path is not None:
        tokenizer = AutoTokenizer.from_pretrained(snapshot_path, use_fast=True,
                                                  local_files_only=True, trust_remote_code=False)
        require(tokenizer.is_fast and tokenizer.pad_token == col.PAD_TOKEN
                and tokenizer.eos_token == tok.END and tokenizer.pad_token_id != tokenizer.eos_token_id,
                "Qwen hızlı tokenizer sınırları eşleşmiyor.")
        # Exercise the entire requested window without using any customer text or labels.
        inputs = [2] + [4 + (i % 60) for i in range(max_length - 2)] + [3]
        rows = [{"input_ids": inputs, "labels": [-100] * (max_length // 2) + inputs[max_length // 2:]}]
    fixture = Dataset.from_list(rows * micro_batch)
    config = Qwen3Config(vocab_size=len(tokens), hidden_size=512, intermediate_size=1024,
                         num_hidden_layers=1, num_attention_heads=8, num_key_value_heads=4,
                         head_dim=64, max_position_embeddings=128, pad_token_id=1,
                         eos_token_id=3, use_cache=False)
    args = argparse.Namespace(max_length=max_length, steps=1, save_steps=1, accumulate=1, seed=42)
    started = time.monotonic()
    free, total = torch.cuda.mem_get_info(0)
    torch.cuda.reset_peak_memory_stats(0)
    set_seed(args.seed)
    with tempfile.TemporaryDirectory(prefix="aura-nf4-smoke-") as work:
        path = Path(work)
        if snapshot_path is None:
            base = path / "base"
            cpu_model = Qwen3ForCausalLM(config)
            cpu_model.save_pretrained(base, safe_serialization=True)
            del cpu_model
        else:
            base = snapshot_path
        model = lora_model(qlora_base(base, torch, bf16=bf16))
        require(any(isinstance(module, bnb.nn.Linear4bit) and module.weight.device.type == "cuda"
                    and module.weight.quant_state is not None and module.weight.quant_type == "nf4"
                    for module in model.modules()), "NF4 CUDA katmanı doğrulanamadı; CPU yerine geçmedi.")
        checkpoints = path / "checkpoints"
        options = trainer_options(args, checkpoints, bf16=bf16)
        # One training step and its checkpoint suffice; no validation corpus.
        options["eval_strategy"] = "no"
        options["per_device_train_batch_size"] = micro_batch
        trainer = SFTTrainer(model=model, processing_class=tokenizer,
                             data_collator=make_collator(torch, tokenizer, args.max_length),
                             args=SFTConfig(**options), train_dataset=fixture,
                             callbacks=[checkpoint_callback(TrainerCallback, require_scaler=not bf16)])
        trainer.remove_callback(PrinterCallback)
        if strict:
            require(trainer.accelerator.scaler is not None, "Deterministik FP16 scaler yüklenemedi.")
            trainer.accelerator.scaler = torch.amp.GradScaler("cuda", init_scale=256.)
            class StrongFitStep(TrainerCallback):
                def on_step_end(self, args, state, control, **kwargs):
                    require(not trainer.accelerator.optimizer_step_was_skipped, "Fiziksel optimizer adımı atlandı.")
                    layout.check_headroom(torch.cuda)
            trainer.add_callback(StrongFitStep())
        result = trainer.train()
        torch.cuda.synchronize(0)
        require(trainer.state.global_step == 1 and progress_number(result.training_loss) is not None,
                "NF4 CUDA adımı tamamlanmadı veya kayıp geçersiz.")
        require(trainer.optimizer is not None and any(
            torch.is_tensor(state.get("state1")) and state["state1"].dtype == torch.uint8
            and state["state1"].device.type == "cuda" for state in trainer.optimizer.state.values()),
            "8-bit CUDA optimizer durumu doğrulanamadı.")
        learned = [param.detach() for name, param in model.named_parameters() if ".lora_B." in name]
        require(learned and all(param.device.type == "cuda" and torch.isfinite(param).all().item()
                                for param in learned)
                and any(torch.count_nonzero(param).item() for param in learned),
                "NF4 CUDA adımı LoRA ağırlıklarını değiştirmedi.")
        verify_checkpoint(checkpoints / "checkpoint-1", 1, require_scaler=not bf16)
        status = ("cuda_4b_one_step_fit_not_training_accepted" if snapshot_path is not None
                  else "cuda_nf4_smoke_pass_not_4b_accepted")
        return {"status": status, "optimizer_steps": 1,
                **({"training_profile": STRICT_FIT_PROFILE, "micro_batch_size": micro_batch,
                    "non_padding_tokens": max_length * micro_batch} if strict else {}),
                **({"revision": revision, "synthetic_sequence_tokens": max_length,
                    "scope": "one_optimizer_step_no_owner_data_no_published_adapter"}
                   if snapshot_path is not None else {}),
                "precision": "bf16" if bf16 else "fp16",
                "cuda_capability": list(torch.cuda.get_device_capability(0)),
                "free_cuda_bytes_before": free, "total_cuda_bytes": total,
                "peak_cuda_allocated_bytes": torch.cuda.max_memory_allocated(0),
                "peak_cuda_reserved_bytes": torch.cuda.max_memory_reserved(0),
                "elapsed_seconds": round(time.monotonic() - started, 3)}


def prepare_rows(args, tokenizer, pa, pq, *, create_cache=None):
    split_rows = {"train": [], "validation": []}
    prepared = 0
    pretoken_path = getattr(args, "pretoken_cache", None)
    pretoken_sha = getattr(args, "pretoken_cache_sha256", None)
    require((pretoken_path is None) == (pretoken_sha is None) or create_cache is not None,
            "Ön token dosyası ve SHA-256 birlikte verilmeli.")
    cached = None
    end_cache = object()
    prepared_cache = [] if create_cache is not None else None
    if pretoken_path is not None or create_cache is not None:
        key = cache.identity(args, tokenizer, Path(__file__).read_bytes(), Path(tok.__file__).read_bytes())
        if pretoken_path is not None:
            cached = cache.records(local(pretoken_path), pretoken_sha, key)

    def observe(split, messages):
        nonlocal prepared
        if split in split_rows:
            if cached is None:
                ids, labels = encode_chat(tokenizer, messages, args.max_length)
            else:
                record = next(cached, end_cache)
                ids, labels = cache.select(record, split, messages)
                require(labels.count(tokenizer.eos_token_id) ==
                        sum(m["role"] == "assistant" for m in messages) and
                        all(type(i) is int and 0 <= i < len(tokenizer) for i in ids),
                        "Ön token sınırları eşleşmiyor.")
            if prepared_cache is not None:
                prepared_cache.append([split, cache.row_digest(messages), ids, labels])
            prepared += len(ids)
            require(prepared <= MAX_PREPARED_TOKENS, "Hazırlanan token sayısı iş istasyonu sınırını aştı.")
            col.collate([(ids, labels)], pad_id=tokenizer.pad_token_id,
                        max_sequence_tokens=args.max_length, align=8)
            split_rows[split].append({"input_ids": ids, "labels": labels})

    counts = data.verify(args.dataset, args.dataset_sha256, set(args.allow_license), pa, pq, observe=observe,
                         languages=getattr(args, "allow_language", None))
    require(all(split_rows.values()), "Eğitim ve doğrulama verisi gerekli.")
    require(cached is None or next(cached, end_cache) is end_cache, "Ön token dosyasında fazla satır var.")
    if create_cache is not None:
        return {"sha256": cache.write(local(create_cache), key, prepared_cache),
                "rows": counts, "status": "pretoken_cache_created"}
    return split_rows, counts


def prepare_cache(args):
    require(128 <= args.max_length <= col.MAX_CONTEXT and args.max_length % 8 == 0,
            "Ön token bağlam sınırı geçersiz.")
    import pyarrow as pa
    import pyarrow.parquet as pq
    from transformers import AutoTokenizer
    base = local(args.base)
    require(read_json(base / SOURCE) == source(args.revision), "Model kaynağı veya commit eşleşmiyor.")
    base_ready(base)
    tokenizer = AutoTokenizer.from_pretrained(base, use_fast=True, local_files_only=True, trust_remote_code=False)
    require(tokenizer.is_fast and tokenizer.pad_token == col.PAD_TOKEN and tokenizer.eos_token == tok.END
            and tokenizer.pad_token_id != tokenizer.eos_token_id, "Qwen hızlı tokenizer sınırları eşleşmiyor.")
    return prepare_rows(args, tokenizer, pa, pq, create_cache=args.output)


def train(args):
    require(sys.platform == "linux", "Bu eğitim Linux veya WSL2 Ubuntu gerektirir.")
    require(128 <= args.max_length <= col.MAX_CONTEXT and args.max_length % 8 == 0
            and 1 <= args.steps <= 100000 and 1 <= args.save_steps <= args.steps
            and 1 <= args.accumulate <= 64 and 0 <= args.seed < 2**32, "Eğitim sınırları geçersiz.")
    execution = layout.requested(args)
    if execution is not None:
        require(os.environ.get("CUBLAS_WORKSPACE_CONFIG", ":4096:8") == ":4096:8",
                "Deterministik deneysel eğitim için CUBLAS_WORKSPACE_CONFIG=:4096:8 gerekli.")
        os.environ["CUBLAS_WORKSPACE_CONFIG"] = ":4096:8"
    validate_pause(args.pause_after_checkpoint, args.steps, args.save_steps, args.resume_step)
    pin = getattr(args, "checkpoint_sha256", None)
    require(pin is None or (args.resume_step is not None and re.fullmatch(r"[a-f0-9]{64}", pin)),
            "Checkpoint SHA-256 yalnız devam adımıyla birlikte kullanılabilir.")
    require(execution is None or args.resume_step is None or pin is not None,
            "Deneysel eğitim devamı onaylı checkpoint SHA-256 gerektirir.")
    os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1")
    import pyarrow as pa
    import pyarrow.parquet as pq
    import torch
    from datasets import Dataset
    from transformers import AutoTokenizer, TrainerCallback, set_seed
    from transformers.trainer_callback import PrinterCallback
    from trl import SFTConfig, SFTTrainer

    base, run = local(args.base), local(args.run_dir)
    require(read_json(base / SOURCE) == source(args.revision), "Model kaynağı veya commit eşleşmiyor.")
    base_ready(base)
    native_bf16 = require_cuda(torch)
    bf16 = native_bf16 if execution is None else args.training_precision == "bf16"
    if execution is not None:
        layout.runtime_check(torch, execution, native_bf16, bf16)
        wheel = getattr(args, "liger_wheel", None)
        experimental_loss = layout.loss_for_execution(execution, local(wheel) if wheel is not None else None)
        verify_production_weights(base, args.revision)
    tokenizer = AutoTokenizer.from_pretrained(base, use_fast=True, local_files_only=True, trust_remote_code=False)
    require(tokenizer.is_fast and tokenizer.pad_token == col.PAD_TOKEN
            and tokenizer.eos_token == tok.END and tokenizer.pad_token_id != tokenizer.eos_token_id,
            "Qwen hızlı tokenizer sınırları eşleşmiyor.")
    split_rows, counts = prepare_rows(args, tokenizer, pa, pq)
    identity = {**source(args.revision), "dataset_sha256": args.dataset_sha256,
                "licenses": sorted(set(args.allow_license)), "max_length": args.max_length,
                **gate.language_receipt(getattr(args, "allow_language", None)),
                "max_steps": args.steps, "save_steps": args.save_steps, "accumulate": args.accumulate,
                "seed": args.seed, "precision": "bf16" if bf16 else "fp16", "profile": "qlora-nf4-r8-v1"}
    if execution is not None:
        identity["execution"] = layout.package_identity(execution, split_rows["train"], args.max_length)
        identity["profile"] = layout.STOCK if execution["weight_dtype"] == "nf4" else layout.BF16_LORA
    checkpoints = run / "checkpoints"
    adapter = run / "adapter"
    if args.resume_step is None:
        run.mkdir(mode=0o700, parents=False, exist_ok=False)
    private_dir(run)
    with run_lock(run):
        resume = None
        if args.resume_step is None:
            write_json(run / RUN, identity)
            checkpoints.mkdir(mode=0o700)
        else:
            require(0 < args.resume_step <= args.steps and read_json(run / RUN) == identity,
                    "Devam parametreleri özel çalışma kaydıyla eşleşmiyor.")
            point = resume_checkpoint(run, args.resume_step, identity)
            if pin is not None:
                checkpoint_identity(point, args.resume_step, identity, pin)
            resume = str(point)

        progress = TrainingProgress(run, args.steps, args.resume_step or 0, torch.cuda)
        with progress.track():
            set_seed(args.seed)
            if execution is not None:
                torch.use_deterministic_algorithms(True)
                torch.backends.cuda.matmul.allow_tf32 = False
                torch.backends.cudnn.allow_tf32 = False
            model = (qlora_base(base, torch, bf16=bf16) if execution is None
                     else experimental_base(base, torch, execution, bf16))
            if execution is not None:
                layout.check_headroom(torch.cuda)
            if args.resume_step == args.steps:
                # Trainer.train() can execute another step when the checkpoint was
                # saved at max_steps mid-epoch. Re-export the verified final LoRA
                # directly if training finished but adapter publication was stopped.
                model = recover_final_adapter(model, resume)
                completed_steps = args.steps
            else:
                model = lora_model(model)

                options = trainer_options(args, checkpoints, bf16=bf16)
                callbacks = [checkpoint_callback(TrainerCallback, require_scaler=not bf16,
                                                  pause_after=args.pause_after_checkpoint),
                             progress.callback(TrainerCallback)]
                if execution is None:
                    trainer_type = SFTTrainer
                    collator = make_collator(torch, tokenizer, args.max_length)
                    train_data = Dataset.from_list(split_rows["train"])
                    eval_data = Dataset.from_list(split_rows["validation"])
                else:
                    from transformers import Trainer
                    trainer_type = layout.make_trainer_class(Trainer, experimental_loss)
                    collator, train_data, eval_data = build_experimental_datasets(
                        execution, torch, tokenizer, args.max_length, split_rows, Dataset)
                    options = layout.experimental_trainer_options(options, execution)
                trainer = trainer_type(model=model, processing_class=tokenizer,
                    data_collator=collator, args=SFTConfig(**options),
                    train_dataset=train_data, eval_dataset=eval_data, callbacks=callbacks)
                if execution is not None:
                    meter = cuda_meter(torch)
                    class CheckAcceptedStep(TrainerCallback):
                        def on_train_begin(self, args, state, control, **kwargs):
                            meter.begin(state.global_step, state.num_input_tokens_seen)
                        def on_step_begin(self, args, state, control, **kwargs):
                            meter.before_step()
                        def on_substep_end(self, args, state, control, **kwargs):
                            layout.check_headroom(torch.cuda)
                        def on_step_end(self, args, state, control, **kwargs):
                            require(not trainer.accelerator.optimizer_step_was_skipped,
                                    "Atlanan optimizer adımı: deneysel eğitim durdu.")
                            meter.after_step(state.global_step, state.num_input_tokens_seen)
                            layout.check_headroom(torch.cuda)
                    trainer.add_callback(CheckAcceptedStep())
                    if not bf16:
                        require(trainer.accelerator.scaler is not None, "Deterministik FP16 scaler yüklenemedi.")
                        trainer.accelerator.scaler = torch.amp.GradScaler("cuda", init_scale=256.)
                trainer.remove_callback(PrinterCallback)
                previous_tokens = 0
                if execution is not None and resume is not None:
                    previous_tokens = read_json(Path(resume) / "trainer_state.json").get("num_input_tokens_seen")
                    require(type(previous_tokens) is int and previous_tokens > 0,
                            "Checkpoint toplam giriş token sayısı eksik.")
                began = time.monotonic()
                trainer.train(resume_from_checkpoint=resume)
                completed_steps = trainer.state.global_step
                if execution is not None:
                    elapsed = time.monotonic() - began
                    tokens = trainer.state.num_input_tokens_seen - previous_tokens
                    require(type(tokens) is int and tokens > 0 and elapsed > 0,
                            "Gerçek eğitim token sayımı geçersiz.")
                    report_id = f"experiment-step-{completed_steps}.json"
                    write_json(run / report_id, {"schema": 1, "profile": identity["profile"],
                        "non_padding_tokens_since_resume": tokens,
                        "wall_seconds_including_eval_checkpoint": elapsed,
                        "wall_non_padding_tokens_per_second": tokens / elapsed,
                        "steady_state": meter.finish(),
                        "checkpoint_save_count": trainer.checkpoint_count,
                        "checkpoint_save_wall_seconds": trainer.checkpoint_seconds,
                        "peak_cuda_allocated_bytes": progress._memory("max_memory_allocated"),
                        "peak_cuda_reserved_bytes": progress._memory("max_memory_reserved"),
                        "billing_cost_usd": None, "physical_acceptance": False})
                if args.pause_after_checkpoint is not None:
                    require(completed_steps == args.pause_after_checkpoint,
                            "Eğitim istenen checkpoint adımında durmadı.")
                    verify_checkpoint(checkpoints / f"checkpoint-{completed_steps}", completed_steps,
                                      require_scaler=not bf16)
                    return {"status": "checkpoint_paused", "resume_step": completed_steps,
                            "progress": progress.record("checkpoint_paused")}
                require(completed_steps == args.steps, "Eğitim istenen adımda tamamlanmadı.")
            with tempfile.TemporaryDirectory(prefix=".adapter-stage-", dir=run) as tmp:
                stage = Path(tmp) / "adapter"
                model.save_pretrained(stage, safe_serialization=True)
                require(file_ready(stage / "adapter_model.safetensors"), "Adapter yazılmadı.")
                write_json(stage / "aura-adapter.json", identity)
                require(not adapter.exists() and not adapter.is_symlink(), "Adapter hedefi zaten var.")
                stage.rename(adapter)
            report = progress.record("adapter_saved")
            return {"status": "local_adapter_saved", "revision": args.revision, "rows": counts,
                    "steps": completed_steps, "precision": identity["precision"], "progress": report}


def main():
    parser = argparse.ArgumentParser(description="AURA: onaylı yerel veriyle NVIDIA QLoRA")
    commands = parser.add_subparsers(dest="command", required=True)
    fetch = commands.add_parser("snapshot", help="Sabit Qwen commit’ini yerel modele indir")
    fetch.add_argument("--models-dir", required=True, type=Path)
    fetch.add_argument("--revision", required=True, type=pinned_revision)
    build = commands.add_parser("train", allow_abbrev=False, help="Yerel Parquet ile safetensors adapter eğit")
    for flag in ("base", "dataset", "run-dir"):
        build.add_argument("--" + flag, required=True, type=Path)
    build.add_argument("--revision", required=True, type=pinned_revision)
    build.add_argument("--dataset-sha256", required=True)
    build.add_argument("--allow-license", required=True, action="append")
    gate.add_language_option(build)
    build.add_argument("--max-length", type=int, default=512)
    build.add_argument("--steps", type=int, default=20)
    build.add_argument("--save-steps", type=int, default=5)
    build.add_argument("--accumulate", type=int, default=4)
    build.add_argument("--seed", type=int, default=42)
    build.add_argument("--pretoken-cache", type=Path)
    build.add_argument("--pretoken-cache-sha256")
    prep = commands.add_parser("prepare-pretoken-cache", allow_abbrev=False,
                               help="CUDA ve eğitim başlatmadan özel ön token dosyası oluştur")
    for flag in ("base", "dataset", "output"):
        prep.add_argument("--" + flag, required=True, type=Path)
    prep.add_argument("--revision", required=True, type=pinned_revision)
    prep.add_argument("--dataset-sha256", required=True)
    prep.add_argument("--allow-license", required=True, action="append")
    gate.add_language_option(prep)
    prep.add_argument("--max-length", type=int, default=512)
    build.add_argument("--resume-step", type=int)
    build.add_argument("--checkpoint-sha256")
    build.add_argument("--pause-after-checkpoint", type=int,
                       help="Toplam eğitim planını değiştirmeden seçilen ara checkpoint tamamlanınca dur")
    build.add_argument("--batch-layout", choices=("legacy","bucketed",layout.PACK512), default="legacy")
    build.add_argument("--training-precision", choices=("auto","fp16","bf16"), default="auto")
    build.add_argument("--training-weights", choices=("nf4","bf16"), default="nf4")
    build.add_argument("--micro-batch-size", type=int, default=1)
    build.add_argument("--training-optimizer", choices=("paged-adamw-8bit","adamw-torch","adamw-torch-fused"),
                       default="paged-adamw-8bit")
    build.add_argument("--training-loss-backend", choices=("torch-ce","liger-ce"), default="torch-ce")
    build.add_argument("--liger-wheel", type=Path)
    continuation = commands.add_parser("plan-resume", allow_abbrev=False,
                                       help="Eğitim başlatmadan onaylı devam noktasını doğrula")
    continuation.add_argument("--run-dir", required=True, type=Path)
    continuation.add_argument("--revision", required=True, type=pinned_revision)
    continuation.add_argument("--run-identity-sha256", required=True)
    continuation.add_argument("--dataset-sha256", required=True)
    continuation.add_argument("--resume-step", required=True, type=int)
    continuation.add_argument("--checkpoint-sha256")
    info = commands.add_parser("progress", help="Yerel eğitim adımını ve ölçümlerini oku")
    info.add_argument("--run-dir", required=True, type=Path)
    probe = commands.add_parser("cuda-smoke", allow_abbrev=False, help="Veri indirmeden gerçek, küçük NF4 CUDA eğitimi dene")
    fit = commands.add_parser("cuda-fit", allow_abbrev=False,
                              help="Yerel sabit 4B modelde tek CUDA adımıyla bağlam boyutunu dene")
    fit.add_argument("--base", required=True, type=Path)
    fit.add_argument("--revision", required=True, type=pinned_revision)
    fit.add_argument("--max-length", type=int, default=128)
    fit.add_argument("--training-profile", choices=(STRICT_FIT_PROFILE,))
    fit.add_argument("--fit-micro-batch-size", type=int, default=1)
    for entry in (build, probe, fit):
        entry.add_argument("--gpu-lease-dir", type=Path,
                           help="Yerel GPU çıkarımıyla aynı, mevcut ve 0700 özel kira dizini")
    args = parser.parse_args()
    try:
        if args.command == "prepare-pretoken-cache":
            result = prepare_cache(args)
        elif args.command == "cuda-smoke":
            with gpu_lease(args.gpu_lease_dir):
                result = cuda_smoke()
        elif args.command == "cuda-fit":
            require(128 <= args.max_length <= col.MAX_CONTEXT and args.max_length % 8 == 0,
                    "CUDA sığma denemesi için bağlam 128–2048 arası ve 8’in katı olmalı.")
            require(args.fit_micro_batch_size == 1 or (args.training_profile and args.max_length == 512
                    and 2 <= args.fit_micro_batch_size <= 4),
                    "Mikro parti 2–4 yalnız deterministik 512-token sığma denemesinde desteklenir.")
            with gpu_lease(args.gpu_lease_dir):
                result = (cuda_smoke(args.base, args.revision, args.max_length, strict=True,
                                     micro_batch=args.fit_micro_batch_size)
                          if args.training_profile else cuda_smoke(args.base, args.revision, args.max_length))
        elif args.command == "plan-resume":
            result = plan_resume(args)
        elif args.command == "progress":
            require(sys.platform == "linux", "Eğitim ilerlemesi Linux veya WSL2 Ubuntu gerektirir.")
            result = read_progress(local(args.run_dir))
        elif args.command == "snapshot":
            result = snapshot(args)
        else:
            with gpu_lease(args.gpu_lease_dir):
                result = train(args)
    except ImportError:
        print("Model Factory eğitim bağımlılıkları eksik; ayrı Linux ortamını kur.", file=sys.stderr)
        return 2
    except gate.ValidationError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("İşlem kesildi; bitmiş adapter olarak işaretlenmedi.", file=sys.stderr)
        return 130
    except Exception as exc:
        kind = "CUDA bellek yetersiz" if type(exc).__name__ == "OutOfMemoryError" else "bağımlılık, dosya veya çalışma hatası"
        print(f"İşlem tamamlanmadı: {kind}.", file=sys.stderr)
        return 2
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
