"""Install and start pinned AURA application pairs in a private Linux prefix."""
from __future__ import annotations

import fcntl
import hmac
import json
import os
import re
import ssl
from pathlib import Path
import stat
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))

import oci_a1_candidate as paired
from oci_a1_candidate_rehearse import _extract, _snapshot
from oci_a1_device_state import checked_dir, private_directory, publish
from oci_a1_source_bundle import COMMIT, SHA256
from oci_a1_verify_stage import verify
import oci_a1_launch_pair as launch
from gateway import _unique_pairs, load_stock, postgres_task_config, session_registry, verify_private_certificate

ACTIVE = "active.json"
RELEASES = "releases"
SCHEMA = "aura.pinned-pair-prefix.v1"
CHECKED_SCHEMA = "aura.pinned-pair-prefix.checked.v2"
UNIT = "aura-paired.service"
UNIT_VALUE = re.compile(r"[A-Za-z0-9._:/-]+")


def identity(commit, digest):
    if not COMMIT.fullmatch(commit) or not SHA256.fullmatch(digest):
        raise launch.LaunchBlocked("Tam Git commit’i ve bağımsız paket SHA-256 özeti gerekli.")
    return {"schema": SCHEMA, "commit": commit, "index_sha256": digest}


def active(prefix_fd):
    fd = os.open(ACTIVE, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW, dir_fd=prefix_fd)
    with os.fdopen(fd, "rb") as source:
        info = os.fstat(source.fileno())
        if (info.st_uid != os.getuid() or not stat.S_ISREG(info.st_mode)
                or stat.S_IMODE(info.st_mode) != 0o600 or info.st_nlink != 1):
            raise launch.LaunchBlocked("Özel ve tek bağlantılı etkin sürüm kaydı gerekli.")
        raw = source.read(1025)
    if len(raw) > 1024:
        raise launch.LaunchBlocked("Etkin sürüm kaydı geçersiz.")
    value = json.loads(raw, object_pairs_hook=_unique_pairs)
    if not isinstance(value, dict):
        raise launch.LaunchBlocked("Etkin sürüm kaydı geçersiz.")
    if value.get("schema") == CHECKED_SCHEMA:
        fields = {"schema", "commit", "index_sha256", "previous", "checked_at_unix"}
        when = value.get("checked_at_unix")
        if set(value) != fields or type(when) is not int or not 1 <= when <= 2**53 - 1:
            raise launch.LaunchBlocked("Doğrulanmış sürüm kaydı geçersiz.")
        prior = parse_identity(value["previous"])
        selected = parse_identity({**{k: value[k] for k in ("commit", "index_sha256")}, "schema": SCHEMA})
        if prior["index_sha256"] == selected["index_sha256"]:
            raise launch.LaunchBlocked("Doğrulanmış sürüm ile önceki sürüm ayrı olmalı.")
        return {**selected, "schema": CHECKED_SCHEMA, "previous": prior, "checked_at_unix": when}
    return parse_identity(value)


def parse_identity(value):
    if (not isinstance(value, dict) or set(value) != {"schema", "commit", "index_sha256"}
            or value["schema"] != SCHEMA or not all(isinstance(part, str) for part in value.values())):
        raise launch.LaunchBlocked("Etkin sürüm kaydı geçersiz.")
    return identity(value["commit"], value["index_sha256"])


def expect_digest(chosen, expected, message):
    if not SHA256.fullmatch(expected) or not hmac.compare_digest(chosen["index_sha256"], expected):
        raise launch.LaunchBlocked(message)


def select(prefix, prefix_fd, chosen):
    # Private and atomic. Caller has exclusive prefix lock, or is writing an
    # unpublished brand-new prefix.
    fd, path = tempfile.mkstemp(dir=prefix, prefix=".active-")
    staged = Path(path).name
    try:
        with os.fdopen(fd, "wb") as file:
            body = json.dumps(chosen, sort_keys=True).encode("ascii") + b"\n"
            file.write(body)
            file.flush()
            os.fsync(file.fileno())
        os.replace(staged, ACTIVE, src_dir_fd=prefix_fd, dst_dir_fd=prefix_fd)
        os.fsync(prefix_fd)
    finally:
        try:
            os.unlink(staged, dir_fd=prefix_fd)
        except FileNotFoundError:
            pass


def release_name(chosen):
    return chosen["commit"] + "-" + chosen["index_sha256"]


def stage_proof(stage, report):
    with private_directory(stage):
        result = verify(stage, report["commit"], report["core"]["bundle_manifest_sha256"])
    if result["release_digest"] != report["core"]["release_digest"]:
        raise launch.LaunchBlocked("Kurulu Core sürüm özeti eşleşmiyor.")


def materialize(directory, release, chosen):
    verified = release / "packages"
    verified.mkdir(mode=0o700)
    report = _snapshot(directory, verified, chosen["commit"], chosen["index_sha256"])
    stage = release / "stage"
    _extract(verified / paired.CORE, stage)
    stage_proof(stage, report)
    load_stock(verified / paired.WEB, report["web"]["archive_sha256"], report["commit"])
    for path in verified.iterdir():
        path.chmod(0o600)
    # Flush data and directory entries before publishing a ready-to-start version.
    for current, _, files in os.walk(release, topdown=False, followlinks=False):
        for name in files:
            flags = os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW
            fd = os.open(Path(current) / name, flags)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
        fd = os.open(current, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def installed(prefix, chosen):
    release = prefix / RELEASES / release_name(chosen)
    packages = release / "packages"
    with private_directory(release), private_directory(packages):
        report = paired._verify(packages, chosen["commit"], chosen["index_sha256"])
    stage, web = release / "stage", packages / paired.WEB
    stage_proof(stage, report)
    return stage, web, report


def prefix_lock(prefix_fd, mode):
    try:
        fcntl.flock(prefix_fd, mode | fcntl.LOCK_NB)
    except BlockingIOError:
        raise launch.LaunchBlocked("Başka bir sürüm işlemi sürüyor; tamamlanınca tekrar dene.") from None


def install(args, chosen):
    prefix = args.prefix.absolute()
    parent = checked_dir(prefix.parent)
    if (prefix.exists() or prefix.is_symlink() or not prefix.name
            or prefix.is_relative_to(args.directory.resolve(strict=True))):
        raise launch.LaunchBlocked("Kurulum hedefi paket dışında, henüz var olmayan özel bir yol olmalı.")
    with private_directory(parent) as parent_fd:
        with tempfile.TemporaryDirectory(prefix=".aura-pair-install-", dir=parent) as scratch:
            staged = Path(scratch)
            releases = staged / RELEASES
            releases.mkdir(mode=0o700)
            release = releases / release_name(chosen)
            release.mkdir(mode=0o700)
            materialize(args.directory, release, chosen)
            with private_directory(releases) as directory:
                os.fsync(directory)
            with private_directory(staged) as fd:
                select(staged, fd, chosen)
            publish(staged.name, prefix.name, parent_fd)
            os.fsync(parent_fd)
    return 0


def rendered_unit(args, stage, prefix):
    launch.check_profile(args)
    host, peers = launch.private_binding(args.private_ip, args.private_network)
    interpreter = Path(sys.executable).absolute()
    launcher = Path(__file__).resolve()
    if not interpreter.is_file() or not os.access(interpreter, os.X_OK):
        raise launch.LaunchBlocked("Core bağımlılıkları bulunan güvenilir Python çalıştırıcısı gerekli.")
    # In particular, keep the venv interpreter path rather than resolving its
    # symlink to a system Python that does not contain the locked dependencies.
    argv = [str(interpreter), "-IB", str(launcher), "start",
            "--prefix", str(prefix), "--index-sha256", args.index_sha256]
    for name in ("cert", "tls-key", "devices", "trust-ca", "tasks-postgres-config", "saved-chat-postgres-config",
                 "device-piper-config", "device-whisper-config", "device-vision-config"):
        path = getattr(args, name.replace("-", "_"))
        if path is not None:
            private = name not in {"cert", "trust-ca"}
            checked = launch.regular_input(path, stage, private=private)
            if checked.is_relative_to(prefix):
                raise launch.LaunchBlocked("TLS ve cihaz girdileri kurulum dizini dışında olmalı.")
            if name in {"tasks-postgres-config", "saved-chat-postgres-config"}:
                postgres_task_config(checked)  # No database connection or schema write while staging.
            argv.extend(("--" + name, str(checked)))
    # New staging only accepts the revocable per-device registry format;
    # there is no need to have issued a key before preparing the unit.
    session_registry(args.devices)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(args.cert, args.tls_key)
    if peers is None:
        ssl.create_default_context(cafile=str(args.trust_ca or args.cert))
    else:
        verify_private_certificate(context, args.cert, host, ca=args.trust_ca)
    folders = set()
    for name in ("saved-chat-dir", "tasks-dir"):
        path = getattr(args, name.replace("-", "_"))
        if path is None:
            continue
        checked = checked_dir(path)
        if (checked.is_relative_to(prefix) or prefix.is_relative_to(checked)
                or any(checked.is_relative_to(folder) or folder.is_relative_to(checked) for folder in folders)):
            raise launch.LaunchBlocked("Görev ve sohbet dizinleri ayrı olmalı ve kurulumu kapsamamalı.")
        with private_directory(checked):
            pass
        argv.extend(("--" + name, str(checked)))
        folders.add(checked)
    if peers is not None:
        argv.extend(("--private-ip", host, "--private-network", str(peers)))
    argv.extend(("--model", args.model))
    if getattr(args, "device_voice_model", None) is not None:
        argv.extend(("--device-voice-model", args.device_voice_model,
                     "--device-voice-model-sha256", args.device_voice_model_sha256))
    if getattr(args, "preload_device_voice_model", False):
        argv.append("--preload-device-voice-model")
    if args.device_microphone:
        argv.append("--device-microphone")
    if args.local_chat_preload_sha256:
        argv.extend(("--local-chat-preload-sha256", args.local_chat_preload_sha256))
    for name in ("port", "core-port", "ollama-port", "timeout"):
        argv.extend(("--" + name, str(getattr(args, name.replace("-", "_")))))
    # Do not let path input become a shell word, systemd specifier, directive,
    # environment expansion or new command. Every argument is a literal token.
    if not all(UNIT_VALUE.fullmatch(value) for value in argv):
        raise launch.LaunchBlocked("Servis yollarında yalnız düz ASCII harf, sayı, nokta, alt çizgi, tire ve eğik çizgi kullan.")
    return (
        "[Unit]\n"
        "Description=AURA authenticated local paired product\n"
        "After=network.target\n"
        "StartLimitIntervalSec=180s\n"
        "StartLimitBurst=3\n\n"
        "[Service]\n"
        "Type=exec\n"
        f"WorkingDirectory={prefix}\n"
        f"ExecStart={' '.join(argv)}\n"
        "UMask=0077\n"
        "NoNewPrivileges=yes\n"
        "KillMode=control-group\n"
        "TimeoutStopSec=30s\n"
        "Restart=on-failure\n"
        "RestartSec=5s\n"
        "SuccessExitStatus=130 143\n"
        "RestartPreventExitStatus=2\n\n"
        "[Install]\n"
        "WantedBy=default.target\n"
    ).encode("ascii")


def stage_unit(args, stage, prefix):
    target = args.target.absolute()
    parent = checked_dir(target.parent)
    if (target.name != UNIT or target.is_relative_to(prefix)
            or target.exists() or target.is_symlink()):
        raise launch.LaunchBlocked("Hedef kurulum dışında yeni bir aura-paired.service dosyası olmalı.")
    body = rendered_unit(args, stage, prefix)
    with private_directory(parent) as fd:
        unit_fd, temp_path = tempfile.mkstemp(prefix=".aura-unit-", dir=parent)
        temp_name = Path(temp_path).name
        try:
            with os.fdopen(unit_fd, "wb") as file:
                file.write(body)
                file.flush()
                os.fsync(file.fileno())
            publish(temp_name, UNIT, fd)
            os.fsync(fd)
        finally:
            try:
                os.unlink(temp_name, dir_fd=fd)
            except FileNotFoundError:
                pass


def runtime_inputs_outside_prefix(args, prefix):
    for name in ("cert", "tls_key", "devices", "trust_ca", "saved_chat_dir", "tasks_dir", "tasks_postgres_config",
                 "saved_chat_postgres_config", "accept_device_key_file", "device_piper_config", "device_whisper_config", "device_vision_config"):
        value = getattr(args, name)
        if value is not None and value.resolve(strict=True).is_relative_to(prefix):
            raise launch.LaunchBlocked("TLS, oturum ve veri dosyaları kurulum dizini dışında olmalı.")


def manage(args):
    chosen = identity(args.commit, args.index_sha256) if args.action in {"install", "add", "activate", "activate-checked", "check-release"} else None
    if args.action == "install":
        install(args, chosen)
        return summarize("installed", chosen)
    prefix = checked_dir(args.prefix)
    with private_directory(prefix) as prefix_fd:
        prefix_lock(prefix_fd, fcntl.LOCK_EX if args.action in {"add", "activate", "activate-checked", "rollback"} else fcntl.LOCK_SH)
        with os.scandir(prefix_fd) as records:
            names = []
            for entry in records:
                names.append(entry.name)
                if len(names) > 2:
                    break
        if set(names) != {ACTIVE, RELEASES}:
            raise launch.LaunchBlocked("Bu dizin temiz, yönetilen bir AURA kurulum dizini değil.")
        previous = active(prefix_fd)
        releases = prefix / RELEASES
        with private_directory(releases) as directory:
            if args.action == "add":
                installed(prefix, previous)
                target = releases / release_name(chosen)
                if target.exists() or target.is_symlink():
                    raise launch.LaunchBlocked("Bu paket zaten kurulu. Var olan sürümün üzerine yazılmaz.")
                if prefix.is_relative_to(args.directory.resolve(strict=True)):
                    raise launch.LaunchBlocked("Kaynak paket kurulum dizinini içeremez.")
                with tempfile.TemporaryDirectory(prefix=".aura-release-", dir=releases) as scratch:
                    staged = Path(scratch)
                    materialize(args.directory, staged, chosen)
                    publish(staged.name, target.name, directory)
                    os.fsync(directory)
                return summarize("added_not_active", chosen)
            if args.action in {"activate", "activate-checked", "check-release", "rollback"}:
                expect_digest(previous, args.expect_active,
                              "Etkin paket beklenen sürüm değil. Durumu yeniden kontrol et.")
                if args.action == "rollback":
                    if previous["schema"] != CHECKED_SCHEMA:
                        raise launch.LaunchBlocked("Kontrollü geçişe ait önceki sürüm kaydı yok.")
                    target = previous["previous"]
                    expect_digest(target, args.expect_previous,
                                  "Önceki paket güvenilen geri dönüş özetiyle eşleşmiyor.")
                    installed(prefix, target)
                    select(prefix, prefix_fd, target)
                    return summarize("rollback_selected_for_next_start", target)
                if (args.action == "activate-checked"
                        and chosen["index_sha256"] == previous["index_sha256"]):
                    raise launch.LaunchBlocked("Kontrollü geçiş için farklı bir aday sürüm gerekli.")
                candidate = installed(prefix, chosen)
                if args.action in {"activate-checked", "check-release"}:
                    runtime_inputs_outside_prefix(args, prefix)
                    session_registry(args.devices)
                    if launch.run(args, staged_pair=candidate) != 0:
                        raise launch.LaunchBlocked("Paket sohbet kontrolünü geçmedi; etkin seçim değiştirilmedi.")
                    if args.action == "check-release":
                        return summarize("local_model_check_passed_selection_unchanged", chosen)
                    chosen = {**chosen, "schema": CHECKED_SCHEMA, "checked_at_unix": int(time.time()),
                              "previous": identity(previous["commit"], previous["index_sha256"])}
                select(prefix, prefix_fd, chosen)
                status = ("selected_after_local_model_check" if args.action == "activate-checked"
                          else "selected_for_next_start")
                return summarize(status, chosen)
            if args.action in {"start", "stage-unit"} and (not SHA256.fullmatch(args.index_sha256)
                    or not hmac.compare_digest(previous["index_sha256"], args.index_sha256)):
                raise launch.LaunchBlocked("Etkin paket güvenilen başlangıç özetiyle eşleşmiyor.")
            stage, web, report = installed(prefix, previous)
            if args.action == "status":
                return summarize("selected_verified_runtime_not_checked", previous)
            if args.action == "stage-unit":
                stage_unit(args, stage, prefix)
                return summarize("user_service_staged_not_installed_or_started", previous)
    runtime_inputs_outside_prefix(args, prefix)
    args.commit = previous["commit"]
    return launch.run(args, staged_pair=(stage, web, report))


def summarize(status, chosen):
    print(json.dumps({**chosen, "status": status, "scope": "private_local_application_release_only"},
                     sort_keys=True), flush=True)
    return 0


def main():
    root = launch.Parser(description=__doc__)
    commands = root.add_subparsers(dest="action", required=True)
    for name in ("install", "add", "activate", "activate-checked", "check-release", "rollback", "status", "start", "stage-unit"):
        command = commands.add_parser(name)
        command.add_argument("--prefix", type=Path, required=True)
        if name in {"install", "add"}:
            command.add_argument("--directory", type=Path, required=True)
        if name in {"install", "add", "activate", "activate-checked", "check-release"}:
            command.add_argument("--commit", required=True)
        if name not in {"status", "rollback"}:
            command.add_argument("--index-sha256", required=True)
        if name in {"activate", "activate-checked", "check-release", "rollback"}:
            command.add_argument("--expect-active", required=True)
        if name == "rollback":
            command.add_argument("--expect-previous", required=True)
        if name in {"start", "stage-unit"}:
            launch.runtime_options(command, probes=(name == "start"))
        if name in {"activate-checked", "check-release"}:
            launch.runtime_options(command, isolated_check=True)
        if name == "stage-unit":
            command.add_argument("--target", type=Path, required=True)
    args = root.parse_args()
    if sys.platform != "linux" or getattr(args, "timeout", 30) > 120:
        root.error("Linux/time")
    return launch.guarded(lambda: manage(args))


if __name__ == "__main__":
    sys.exit(main())
