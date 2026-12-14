"""Check or foreground-serve installed AURA with an explicitly selected model.

This checks a separate local process pair and leaves both active selections
unchanged. Run from a verified checkout that contains both operators.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import selectors
import signal
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
REGISTRY = HERE / "release_registry.py"
INSTALLER = HERE.parent.parent / "core/deployment/oci/oci_a1_install_pair.py"
SHA = re.compile(r"[0-9a-f]{64}")
COMMIT = re.compile(r"[0-9a-f]{40}")
SELECTION = re.compile(r"([0-9a-f]{64}):(Q[45]_K_M)")
LIMIT = 8192


class Blocked(RuntimeError):
    pass


class Interrupted(Exception):
    pass


def require(condition, reason):
    if not condition:
        raise Blocked(reason)


def _unique_pairs(items):
    result = {}
    for key, value in items:
        require(key not in result, "İşlem raporunda tekrarlanan alan var.")
        result[key] = value
    return result


@contextmanager
def _child(script, args):
    # Fixed trusted checkout entrypoints only; no shell, user-supplied scripts,
    # ambient provider credentials, package commands or unauthenticated output.
    env = {"PATH": "/usr/bin:/bin", "LC_ALL": "C.UTF-8",
           "HOME": os.environ.get("HOME", "/nonexistent")}
    blocked = {signal.SIGINT, signal.SIGTERM, signal.SIGHUP}
    previous = signal.pthread_sigmask(signal.SIG_BLOCK, blocked)
    proc = None
    try:
        try:
            # -I drops the checked script directory; restore only that one
            # directory explicitly, never caller PYTHONPATH or cwd.
            entry = ("import pathlib,runpy,sys; path=sys.argv.pop(1); "
                     "sys.path.insert(0,str(pathlib.Path(path).parent)); "
                     "runpy.run_path(path,run_name='__main__')")
            proc = subprocess.Popen([sys.executable, "-IB", "-c", entry, str(script), *map(str, args)], env=env,
                                    stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                    stderr=subprocess.DEVNULL, start_new_session=True, umask=0o077,
                                    preexec_fn=lambda: signal.pthread_sigmask(signal.SIG_SETMASK, previous))
        finally:
            signal.pthread_sigmask(signal.SIG_SETMASK, previous)
        yield proc
    finally:
        if proc is not None:
            try:
                if proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(25)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait(5)
            finally:
                proc.stdout.close()


def _output(proc, *, stop_at_line, seconds, runtime=None):
    expires = time.monotonic() + seconds
    data = bytearray()
    with selectors.DefaultSelector() as selector:
        selector.register(proc.stdout, selectors.EVENT_READ)
        while time.monotonic() < expires:
            if runtime is not None and runtime.poll() is not None:
                raise Blocked("Sabit model süreci sohbet tamamlanmadan durdu.")
            if not selector.select(0.1):
                continue
            block = os.read(proc.stdout.fileno(), min(LIMIT + 1 - len(data), 4096))
            data.extend(block)
            require(len(data) <= LIMIT, "İşlem raporu sınırı aşıldı.")
            if stop_at_line and b"\n" in data:
                require(data.endswith(b"\n") and data.count(b"\n") == 1 and proc.poll() is None,
                        "Yerel model hazır kalmadı veya başlangıç raporu geçersiz.")
                return [json.loads(data, object_pairs_hook=_unique_pairs)]
            if not block:
                require(not stop_at_line and proc.wait(2) == 0 and data.endswith(b"\n"),
                        "İşlem başarıyla tamamlanmadı.")
                return [json.loads(line, object_pairs_hook=_unique_pairs) for line in data.splitlines()]
    raise Blocked("Yerel işlem zaman sınırında tamamlanmadı.")


def _runtime_proof(proof, expected_selection, port):
    selected = SELECTION.fullmatch(expected_selection)
    require(selected is not None and isinstance(proof, dict), "Beklenen model seçimi geçersiz.")
    tag = f"aura-local:{selected[1]}-{selected[2].lower()}"
    pin = proof.get("ollama_manifest_sha256")
    require(proof.get("status") == "selected_model_serving"
            and proof.get("endpoint") == f"http://127.0.0.1:{port}"
            and proof.get("ollama_tag") == tag and isinstance(pin, str) and SHA.fullmatch(pin),
            "Yerel model kimliği veya adresi beklenen seçimle eşleşmedi.")
    return tag, pin


def _check_proof(rows, args):
    require(len(rows) == 2 and all(isinstance(row, dict) for row in rows),
            "Kurulu AURA kabul raporu geçersiz.")
    ready, completed = rows
    times = ready.get("model_acceptance")
    require(ready.get("status") == "ready" and ready.get("scope") == "same_host_https"
            and ready.get("commit") == args.commit
            and ready.get("url") == f"https://127.0.0.1:{args.port}/cihaz"
            and completed.get("status") == "local_model_check_passed_selection_unchanged"
            and completed.get("scope") == "private_local_application_release_only"
            and completed.get("commit") == args.commit and completed.get("index_sha256") == args.index_sha256
            and isinstance(times, dict) and set(times) == {"first_text_ms", "total_ms", "turkish_short_answer"}
            and times.get("turkish_short_answer") == "passed"
            and type(times["first_text_ms"]) is int and type(times["total_ms"]) is int
            and 0 <= times["first_text_ms"] <= times["total_ms"] <= 120000,
            "Kurulu AURA'nın sabit Türkçe sohbet kanıtı doğrulanamadı.")
    return times


def _serve_proof(row, args):
    require(isinstance(row, dict) and row.get("status") == "ready"
            and row.get("scope") == "same_host_https" and row.get("commit") == args.commit
            and row.get("url") == f"https://127.0.0.1:{args.port}/cihaz"
            and row.get("model_acceptance") == "not_run",
            "Yerel AURA oturumu beklenen paket ve adresle açılmadı.")
    return row["url"]


def _serve(args, runtime, shared_args, pin):
    options = ["start", *shared_args]
    for name in ("saved_chat_dir", "tasks_dir", "saved_chat_postgres_config", "tasks_postgres_config",
                 "device_piper_config", "device_whisper_config", "device_vision_config"):
        value = getattr(args, name)
        if value is not None:
            options.extend(("--" + name.replace("_", "-"), value))
    if args.device_microphone:
        options.append("--device-microphone")
    with _child(INSTALLER, options) as application:
        ready, = _output(application, stop_at_line=True, seconds=2 * args.timeout + 125, runtime=runtime)
        url = _serve_proof(ready, args)
        print(json.dumps({"status": "local_staged_model_and_app_serving", "url": url,
                          "scope": "same_host_https", "selections_changed": False,
                          "commit": args.commit, "index_sha256": args.index_sha256,
                          "model_selection": args.expect_model, "ollama_manifest_sha256": pin},
                         sort_keys=True), flush=True)
        while runtime.poll() is None and application.poll() is None:
            time.sleep(0.25)
        raise Blocked("Model veya AURA kapandı; yerel oturum birlikte durduruldu.")


def run(args):
    require(sys.platform == "linux" and os.getuid() != 0, "Ayrı yetkisiz Linux hesabı gerekli.")
    require(len({args.port, args.core_port, args.ollama_port}) == 3,
            "Ayrı yerel Core, geçit ve model portları gerekli.")
    serve = getattr(args, "serve", False)
    if serve:
        require(args.expect_app == args.index_sha256,
                "Sohbeti başlatmak için hedef ve etkin uygulama özeti aynı olmalı.")
        require(args.accept_device_key_file is None,
                "Başlatma kipinde cihaz anahtarını yalnız tarayıcıya gir.")
    else:
        require(args.accept_device_key_file is not None, "Kabul kipi test cihazı anahtarı dosyasını gerektirir.")
    runtime_args = ["serve-selected", "--registry", args.registry, "--store-root", args.store_root,
                    "--expect-active", args.expect_model, "--ollama-binary", args.ollama_binary,
                    "--ollama-sha256", args.ollama_sha256, "--port", args.ollama_port]
    with _child(REGISTRY, runtime_args) as runtime:
        ready, = _output(runtime, stop_at_line=True, seconds=180)
        model, pin = _runtime_proof(ready, args.expect_model, args.ollama_port)
        shared_args = ["--prefix", args.prefix, "--index-sha256", args.index_sha256,
                       "--cert", args.cert, "--tls-key", args.tls_key, "--devices", args.devices,
                       "--model", model, "--local-chat-preload-sha256", pin, "--port", args.port,
                       "--core-port", args.core_port, "--ollama-port", args.ollama_port,
                       "--timeout", args.timeout]
        if args.trust_ca is not None:
            shared_args.extend(("--trust-ca", args.trust_ca))
        if serve:
            _serve(args, runtime, shared_args, pin)
        check_args = ["check-release", *shared_args, "--commit", args.commit, "--expect-active", args.expect_app,
                      "--accept-device-key-file", args.accept_device_key_file, "--require-turkish-answer"]
        with _child(INSTALLER, check_args) as check:
            rows = _output(check, stop_at_line=False, seconds=2 * args.timeout + 125, runtime=runtime)
            timings = _check_proof(rows, args)
    require(runtime.returncode in (0, 130, 143), "Yalıtılmış model düzenli kapatılamadı.")
    return {"status": "local_staged_model_and_app_check_passed", "selections_changed": False,
            "commit": args.commit, "index_sha256": args.index_sha256,
            "model_selection": args.expect_model, "ollama_manifest_sha256": pin, **timings}


def _match(pattern):
    def validate(value):
        if not pattern.fullmatch(value):
            raise argparse.ArgumentTypeError("Tam ve küçük harfli güvenilen özet/kimlik gerekli.")
        return value
    return validate


def _integer(lower, upper):
    def validate(value):
        number = int(value)
        if not lower <= number <= upper:
            raise argparse.ArgumentTypeError("Sayı izinli sınırda değil.")
        return number
    return validate


class Parser(argparse.ArgumentParser):
    def error(self, _message):
        self.print_usage(sys.stderr)
        self.exit(2, "Kabul seçenekleri geçersiz. Anahtarları komuta yazma.\n")


def main():
    parser = Parser(description=__doc__, allow_abbrev=False)
    for name in ("registry", "store-root", "ollama-binary", "prefix", "cert", "tls-key", "devices"):
        parser.add_argument("--" + name, required=True, type=Path)
    parser.add_argument("--trust-ca", type=Path)
    parser.add_argument("--accept-device-key-file", type=Path)
    parser.add_argument("--serve", action="store_true", help="Etkin sürümleri aynı yerel HTTPS oturumunda açık tut.")
    for kind in ("saved-chat", "tasks"):
        group = parser.add_mutually_exclusive_group()
        group.add_argument(f"--{kind}-dir", type=Path)
        group.add_argument(f"--{kind}-postgres-config", type=Path)
    for name in ("device-piper-config", "device-whisper-config", "device-vision-config"):
        parser.add_argument("--" + name, type=Path)
    parser.add_argument("--device-microphone", action="store_true")
    for name in ("index-sha256", "expect-app", "ollama-sha256"):
        parser.add_argument("--" + name, required=True, type=_match(SHA))
    parser.add_argument("--commit", required=True, type=_match(COMMIT))
    parser.add_argument("--expect-model", required=True, type=_match(SELECTION))
    for name in ("port", "core-port", "ollama-port"):
        parser.add_argument("--" + name, required=True, type=_integer(1024, 65535))
    parser.add_argument("--timeout", default=45, type=_integer(5, 120))
    args = parser.parse_args()
    optional_runtime = (args.saved_chat_dir, args.tasks_dir, args.saved_chat_postgres_config,
                        args.tasks_postgres_config, args.device_piper_config, args.device_whisper_config,
                        args.device_vision_config, args.device_microphone)
    if (not args.serve and any(optional_runtime)
            or args.device_microphone and not args.device_whisper_config):
        parser.error("runtime options")

    def stop(signum, _frame):
        signal.signal(signal.SIGINT, signal.SIG_IGN)
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        signal.signal(signal.SIGHUP, signal.SIG_IGN)
        raise Interrupted(signum)

    signal.signal(signal.SIGINT, stop)
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGHUP, stop)
    try:
        report = run(args)
    except Interrupted as exc:
        return 128 + exc.args[0]
    except Blocked as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except (OSError, ValueError, RecursionError, subprocess.SubprocessError):
        print("Yerel kabul tamamlanmadı; paket kimliği, özel girdiler ve üç boş yerel portu kontrol et.",
              file=sys.stderr)
        return 2
    print(json.dumps(report, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
