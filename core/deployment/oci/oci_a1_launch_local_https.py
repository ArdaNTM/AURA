"""Explicitly launch the fixed same-host gateway from a trusted source stage."""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import stat
import sys


# Trust only this operator tool directory for local sibling imports in -I mode.
sys.path.insert(0, str(Path(__file__).resolve().parent))

from oci_a1_source_bundle import HTTPS_CHAT
from oci_a1_verify_stage import StageBlocked, verify


def port(text: str) -> int:
    if not text.isascii() or not text.isdecimal() or len(text) > 5 or not 1 <= int(text) <= 65535:
        raise argparse.ArgumentTypeError("Port 1–65535 arasında olmalı.")
    return int(text)


def regular_input(path: Path, stage: Path, *, private: bool) -> Path:
    path = path.absolute()
    if path.resolve(strict=True) != path or path.is_relative_to(stage):
        raise StageBlocked("HTTPS girdileri paket dışında, bağlantısız normal dosyalar olmalı.")
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode):
        raise StageBlocked("HTTPS girdisi normal dosya değil.")
    if private and (info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o600):
        raise StageBlocked("Özel HTTPS girdileri bu hesaba ait ve 0600 kipli olmalı.")
    return path


def main() -> int:
    parser = argparse.ArgumentParser(description="Doğrulanmış A1 ağacından kapsamı sınırlı HTTPS sohbeti aç.")
    parser.add_argument("--stage-dir", required=True, type=Path)
    parser.add_argument("--commit", required=True)
    parser.add_argument("--bundle-manifest-sha256", required=True)
    for name in ("cert", "tls-key", "core-key-file", "devices"):
        parser.add_argument("--" + name, required=True, type=Path)
    parser.add_argument("--port", type=port, default=8443)
    parser.add_argument("--core-port", type=port, default=8000)
    parser.add_argument("--stock-web-bundle", type=Path)
    parser.add_argument("--stock-web-sha256")
    clip_store = parser.add_mutually_exclusive_group()
    clip_store.add_argument("--saved-chat-dir", type=Path)
    clip_store.add_argument("--saved-chat-postgres-config", type=Path)
    task_store = parser.add_mutually_exclusive_group()
    task_store.add_argument("--tasks-dir", type=Path)
    task_store.add_argument("--tasks-postgres-config", type=Path)
    parser.add_argument("--private-ip")
    parser.add_argument("--device-voice", action="store_true")
    parser.add_argument("--device-transcription", action="store_true")
    parser.add_argument("--device-vision", action="store_true")
    parser.add_argument("--device-microphone", action="store_true")
    parser.add_argument("--private-network")
    args = parser.parse_args()
    stage = args.stage_dir.absolute()
    try:
        if args.device_microphone and (not args.device_transcription or args.stock_web_bundle is None
                                       or args.stock_web_sha256 is None):
            raise StageBlocked("Mikrofon için doğrulanmış cihaz Web paketi ve Türkçe yazıya çeviri gerekli.")
        if args.device_vision and (args.stock_web_bundle is None or args.stock_web_sha256 is None):
            raise StageBlocked("Görsel açıklama için doğrulanmış cihaz Web paketi gerekli.")
        verify(stage, args.commit, args.bundle_manifest_sha256)
        info = stage.lstat()
        if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700:
            raise StageBlocked("HTTPS kaynak ağacının kökü bu hesaba ait ve 0700 kipli olmalı.")
        if not all((stage / name).is_file() for name in HTTPS_CHAT):
            raise StageBlocked("Bu eski pakette yerel HTTPS sohbeti yok.")
        launch = [sys.executable, "-IB", str(stage / "scripts/https_chat/gateway.py"), "serve"]
        for flag, name in (("--cert", "cert"), ("--tls-key", "tls_key"),
                           ("--core-key-file", "core_key_file"), ("--devices", "devices")):
            launch.extend((flag, str(regular_input(getattr(args, name), stage, private=name != "cert"))))
        launch.extend(("--port", str(args.port), "--core-port", str(args.core_port)))
        if args.stock_web_bundle is not None or args.stock_web_sha256 is not None:
            if args.stock_web_bundle is None or args.stock_web_sha256 is None:
                raise StageBlocked("Web ZIP ve bağımsız SHA-256 birlikte gerekli.")
            bundle = regular_input(args.stock_web_bundle, stage, private=False)
            launch.extend(("--stock-web-bundle", str(bundle), "--stock-web-sha256",
                           args.stock_web_sha256, "--stock-web-commit", args.commit))
        for flag, path in (("--saved-chat-dir", args.saved_chat_dir), ("--tasks-dir", args.tasks_dir)):
            if path is None:
                continue
            saved = path.absolute()
            if (saved.resolve(strict=True) != saved or saved.is_relative_to(stage)
                    or stage.is_relative_to(saved)):
                raise StageBlocked("Kayıt dizini, doğrulanmış kaynak ağacından ayrı olmalı.")
            info = saved.lstat()
            if (not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid()
                    or stat.S_IMODE(info.st_mode) != 0o700):
                raise StageBlocked("Kayıt dizini bu hesaba ait ve 0700 kipli olmalı.")
            launch.extend((flag, str(saved)))
        if args.private_ip is not None or args.private_network is not None:
            # The verified gateway validates both IP/CIDR literals and the v1
            # device registry; no default loopback flags are changed.
            if args.private_ip is None or args.private_network is None:
                raise StageBlocked("Özel IP ve alt ağ birlikte gerekli.")
            launch.extend(("--private-ip", args.private_ip, "--private-network", args.private_network))
        for option, path in (("--tasks-postgres-config", args.tasks_postgres_config),
                             ("--saved-chat-postgres-config", args.saved_chat_postgres_config)):
            if path is not None:
                launch.extend((option, str(regular_input(path, stage, private=True))))
        # -I ignores ambient Python imports. The default gateway uses only
        # stdlib and its verified sibling; opt-in PostgreSQL uses asyncpg from
        # this launcher's already locked Core interpreter.
        if args.device_voice:
            launch.append("--device-voice")
        if args.device_transcription:
            launch.append("--device-transcription")
        if args.device_vision:
            launch.append("--device-vision")
        if args.device_microphone:
            launch.append("--device-microphone")
        os.chdir(stage)
        os.execve(sys.executable, launch, {"PATH": os.defpath, "LANG": "C.UTF-8"})
    except StageBlocked as exc:
        print(str(exc), file=sys.stderr)
    except OSError:
        print("Yerel HTTPS girdisi veya çalıştırma yolu doğrulanamadı.", file=sys.stderr)
    except KeyboardInterrupt:
        return 130
    return 2


if __name__ == "__main__":
    sys.exit(main())
