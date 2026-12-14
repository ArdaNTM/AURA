"""Run a verified Core and stock Web candidate over same-host HTTPS."""
from __future__ import annotations

import argparse
from contextlib import closing, contextmanager
import http.client
import json
import os
from pathlib import Path
import re
import secrets
import signal
import socket
import ssl
import stat
import subprocess
import sys
import tarfile
import tempfile
import time
from zipfile import BadZipFile


# Trust only this operator tool directory for local sibling imports in -I mode.
sys.path.insert(0, str(Path(__file__).resolve().parent))

import oci_a1_candidate as paired
from oci_a1_candidate_rehearse import _extract, _isolated_env, _snapshot
from oci_a1_launch_local_https import port, regular_input
from oci_a1_verify_stage import StageBlocked, verify
from oci_core_probe import health

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2] / "scripts"))
from aura_device_chat import private_binding

CORE_HEADER = "X-AURA-Conversation-Token"
CORE_ROUTE = "/api/device/conversation"
PROMPT = "Türkçe ve tek kısa cümleyle yanıtla: AURA bağlantı kontrolü başarılı mı?"
TURKISH_PROBE = "Türkiye’nin başkenti neresidir? Yalnızca şehrin adını yaz."
TURKISH_ANSWER = "ankara"
MODEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,117}:[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
VOICE_MODEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,117}:[A-Za-z0-9][A-Za-z0-9._-]{0,79}")
STAGED_MODEL = re.compile(r"aura-local:[0-9a-f]{64}-q[45]_k_m", flags=re.ASCII)
PRELOAD_DIGEST = re.compile(r"[a-f0-9]{64}", flags=re.ASCII)
LAUNCH_CORE = (
    "import runpy,sys; sys.path.insert(0,sys.argv.pop(1)); "
    "from aura_core.application.local_model_preload import preload_from_environment; "
    "preload_from_environment(); runpy.run_module('aura_core',run_name='__main__')"
)
LAUNCH_VOICE = (
    "import runpy,sys; sys.path.insert(0,sys.argv.pop(1)); "
    "from aura_core.application.local_model_preload import preload_device_voice_from_environment; "
    "preload_device_voice_from_environment(); runpy.run_module('aura_core',run_name='__main__')"
)
VOICE_INIT = ("from aura_core.application.paired_device_voice import install_from_environment; "
              "install_from_environment(); ")
TRANSCRIPTION_INIT = ("from aura_core.application.paired_device_transcription import install_from_environment; "
                      "install_from_environment(); ")
VISION_INIT = ("from aura_core.application.paired_device_vision import install_from_environment; "
               "install_from_environment(); ")
LEGACY_LAUNCH_CORE = "import runpy,sys; sys.path.insert(0,sys.argv.pop(1)); runpy.run_module('aura_core',run_name='__main__')"


class LaunchBlocked(ValueError):
    """Only fixed safe operator errors may be printed."""


class RuntimeExited(RuntimeError):
    """An already-ready paired process unexpectedly exited."""


class Stop(Exception):
    pass


class Parser(argparse.ArgumentParser):
    def error(self, _message):
        self.print_usage(sys.stderr)
        self.exit(2, "Başlatma seçenekleri geçersiz. Anahtarları komuta yazma.\n")


def read_key(path, stage, prefix):
    path = regular_input(path, stage, private=True)
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW), "rb") as stream:
        info = os.fstat(stream.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                or stat.S_IMODE(info.st_mode) != 0o600):
            raise LaunchBlocked("Bu hesaba ait 0600 kipli anahtar gerekir.")
        value = stream.read(80).strip()
    if not re.fullmatch(prefix + rb"-[A-Za-z0-9_-]{43}", value):
        raise LaunchBlocked("Sohbet anahtarı türü geçersiz.")
    return value.decode("ascii")


def free_port(value, host="127.0.0.1"):
    with socket.socket() as test:
        test.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            test.bind((host, value))
        except OSError:
            raise LaunchBlocked("Core veya HTTPS portu kullanımda; ayrı boş port seç.") from None


@contextmanager
def child(argv, *, work, env=None):
    with subprocess.Popen(argv, cwd=work, env=_isolated_env(work) if env is None else env, stdin=subprocess.DEVNULL,
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                          start_new_session=True) as process:
        try:
            yield process
        finally:
            if process.poll() is None:
                try:
                    os.killpg(process.pid, signal.SIGTERM)
                except ProcessLookupError:
                    pass
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    os.killpg(process.pid, signal.SIGKILL)
                    process.wait(timeout=5)


def wait_core(process, core_port, timeout):
    deadline = time.monotonic() + timeout
    while process.poll() is None and (remaining := deadline - time.monotonic()) > 0:
        if health(core_port, "live", timeout=min(remaining, 1)) and health(core_port, "ready", timeout=1):
            if process.poll() is None:
                return
        time.sleep(0.1)
    raise LaunchBlocked("Core hazır olmadı; Python bağımlılıklarını, model adını ve yerel Ollama'yı kontrol et.")


def expect_core_auth(port, key):
    for token, status in ((None, 401), (key, 422)):
        headers = {"Content-Type": "application/json"}
        if token:
            headers[CORE_HEADER] = token
        with closing(http.client.HTTPConnection("127.0.0.1", port, timeout=3)) as connection:
            connection.request("POST", CORE_ROUTE, "{}", headers)
            with connection.getresponse() as response:
                if response.status != status:
                    raise LaunchBlocked("Core cihaz sohbeti kimlik doğrulaması hazır değil.")


@contextmanager
def gateway_request(port, context, method, path, body=None, headers=None, timeout=3, *, host="127.0.0.1"):
    with closing(http.client.HTTPSConnection(host, port, context=context, timeout=timeout)) as conn:
        conn.request(method, path, body, headers or {})
        with conn.getresponse() as response:
            yield response


def wait_gateway(process, port, context, timeout, *, host="127.0.0.1"):
    deadline = time.monotonic() + timeout
    while process.poll() is None and time.monotonic() < deadline:
        try:
            with gateway_request(port, context, "GET", "/cihaz", host=host) as response:
                if (response.status != 200 or response.headers.get_content_type() != "text/html"
                        or b'href="/cihaz.webmanifest"' not in response.read(64 * 1024)):
                    raise LaunchBlocked("Paketli Web cihaz girişi doğrulanamadı.")
            with gateway_request(port, context, "POST", "/chat/reply", "{}",
                                 {"Content-Type": "application/json", "Origin": origin(port, host)}, host=host) as response:
                if response.status != 401:
                    raise LaunchBlocked("HTTPS cihaz kimlik doğrulaması hazır değil.")
            if process.poll() is None:
                return
        except ConnectionRefusedError:
            time.sleep(0.1)
    raise LaunchBlocked("HTTPS geçidi başlamadı; TLS ve özel dosya ayarlarını kontrol et.")


def origin(port, host="127.0.0.1"):
    return f"https://{host}" if port == 443 else f"https://{host}:{port}"


def accept(port, context, key, *, host="127.0.0.1", require_turkish_answer=False):
    start = time.monotonic()
    size = 0
    first = None
    answer = []
    headers = {"Content-Type": "application/json", "Origin": origin(port, host),
               "Authorization": "Bearer " + key, "Accept": "application/x-ndjson"}
    with gateway_request(port, context, "POST", "/chat/reply",
                         json.dumps({"message": TURKISH_PROBE if require_turkish_answer else PROMPT}),
                         headers, timeout=40, host=host) as response:
        if response.status != 200 or response.headers.get_content_type() != "application/x-ndjson":
            raise LaunchBlocked("HTTPS cihaz anahtarı veya model yanıtı doğrulanamadı.")
        for _ in range(4096):
            line = response.readline(65537)
            now = time.monotonic()
            size += len(line)
            if not line.endswith(b"\n") or len(line) > 65536 or size > 262144 or now - start > 120:
                break
            event = json.loads(line)
            if isinstance(event, dict) and set(event) == {"delta"} and isinstance(event["delta"], str):
                if require_turkish_answer:
                    answer.append(event["delta"])
                if event["delta"].strip() and first is None:
                    first = now
            elif event == {"done": True} and event["done"] is True and first is not None:
                result = {"first_text_ms": round((first - start) * 1000), "total_ms": round((now - start) * 1000)}
                if require_turkish_answer:
                    normalized = "".join(answer).strip().removesuffix(".").rstrip().casefold()
                    if normalized != TURKISH_ANSWER:
                        raise LaunchBlocked("Model Türkçe kısa yanıt kontrolünü geçmedi; aday seçilmedi.")
                    result["turkish_short_answer"] = "passed"
                return result
            else:
                break
    raise LaunchBlocked("HTTPS sohbet akışı tamamlanmadı.")


def check_profile(args):
    pinned_staged = bool(STAGED_MODEL.fullmatch(args.model)
                         and PRELOAD_DIGEST.fullmatch(args.local_chat_preload_sha256 or ""))
    if (sys.platform != "linux" or not (MODEL.fullmatch(args.model) or pinned_staged)
            or args.model.lower().endswith(("-cloud", ":cloud"))
            or len({args.core_port, args.port, args.ollama_port}) != 3):
        raise LaunchBlocked("Linux, yerel etiketli Ollama modeli ve birbirinden ayrı portlar gerekli.")
    voice_model = getattr(args, "device_voice_model", None)
    voice_digest = getattr(args, "device_voice_model_sha256", None)
    if ((voice_model is not None or voice_digest is not None)
            and (not VOICE_MODEL.fullmatch(voice_model or "")
                 or (voice_model or "").casefold().endswith(("-cloud", ":cloud"))
                 or not PRELOAD_DIGEST.fullmatch(voice_digest or ""))):
        raise LaunchBlocked("Cihaz ses yanıtı için sabit yerel Ollama etiketi ve SHA-256 birlikte gerekli.")
    if getattr(args, "preload_device_voice_model", False) and (
            voice_model is None or voice_digest is None or args.local_chat_preload_sha256
            or voice_model.casefold() == args.model.casefold()):
        raise LaunchBlocked("Ses modelini önceden yüklemek için yazılı sohbetten farklı sabit model gerekli; iki ön yükleme birlikte kullanılamaz.")
    if args.device_microphone and args.device_whisper_config is None:
        raise LaunchBlocked("Cihaz mikrofonu için --device-whisper-config gerekli.")


def run(args, *, staged_pair=None):
    check_profile(args)
    require_turkish_answer = args.require_turkish_answer
    if require_turkish_answer and not args.accept_device_key_file:
        raise LaunchBlocked("Türkçe yanıt kontrolü için özel cihaz anahtarı dosyası gerekli.")
    host, peers = private_binding(args.private_ip, args.private_network)
    with tempfile.TemporaryDirectory(prefix="aura-a1-pair-") as root:
        work = Path(root).resolve()
        if staged_pair is None:
            packages = work / "packages"
            packages.mkdir(mode=0o700)
            report = _snapshot(args.directory, packages, args.commit, args.index_sha256)
            stage = work / "stage"
            _extract(packages / paired.CORE, stage)
            web = packages / paired.WEB
        else:
            stage, web, report = staged_pair
        proof = verify(stage, args.commit, report["core"]["bundle_manifest_sha256"])
        if proof["release_digest"] != report["core"]["release_digest"]:
            raise LaunchBlocked("Core sürüm özeti eşleşmiyor.")
        cert = regular_input(args.cert, stage, private=False)
        trust_ca = regular_input(args.trust_ca, stage, private=False) if args.trust_ca else cert
        ctx = ssl.create_default_context(cafile=str(trust_ca))
        regular_input(args.tls_key, stage, private=True)
        regular_input(args.devices, stage, private=True)
        piper_config = (regular_input(args.device_piper_config, stage, private=True)
                        if args.device_piper_config is not None else None)
        whisper_config = (regular_input(args.device_whisper_config, stage, private=True)
                          if args.device_whisper_config is not None else None)
        vision_config = (regular_input(args.device_vision_config, stage, private=True)
                         if args.device_vision_config is not None else None)
        # Shared between Core and gateway only for this process lifetime. The
        # browser never receives this or the unrelated private Core Owner token.
        core_key = "aura-chat-" + secrets.token_urlsafe(32)
        key_path = work / "core.key"
        fd = os.open(key_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="ascii") as output:
            output.write(core_key)
        device_key = read_key(args.accept_device_key_file, stage, b"aura-web") if args.accept_device_key_file else None
        free_port(args.core_port)
        free_port(args.port, host)
        runtime = work / "runtime"
        runtime.mkdir(mode=0o700)
        url = f"http://127.0.0.1:{args.ollama_port}"
        env = _isolated_env(runtime)
        env.update({
            "XDG_DATA_HOME": str(runtime / "data"),
            "AURA_CORE_HOST": "127.0.0.1", "AURA_CORE_PORT": str(args.core_port),
            "AURA_RUNTIME": "ollama", "AURA_MODEL": args.model, "AURA_STORAGE_MODE": "local",
            "AURA_BACKEND_ENDPOINT": url, "AURA_OLLAMA_BASE_URL": url,
            "AURA_DISABLE_EXTERNAL_PROVIDERS": "1",
            "AURA_API_BEARER_TOKEN": secrets.token_hex(32),
            "AURA_DEVICE_CONVERSATION_ENABLED": "1", "AURA_DEVICE_CONVERSATION_TOKEN": core_key,
        })
        if args.local_chat_preload_sha256:
            env["AURA_LOCAL_CHAT_PRELOAD_SHA256"] = args.local_chat_preload_sha256
        if getattr(args, "device_voice_model", None) is not None:
            env["AURA_DEVICE_VOICE_MODEL"] = args.device_voice_model
            env["AURA_DEVICE_VOICE_MODEL_SHA256"] = args.device_voice_model_sha256
        for feature in (
            "STAGE_C", "STAGE_C_BROWSER", "SCREEN_CONTROL", "SCREEN_READ", "SCREEN_VISION",
            "MANAGED_APPLICATIONS", "DOCKER_TERMINAL", "COMMAND_SEQUENCES", "SELF_DISCOVERY",
            "CONTINUOUS_EVOLUTION", "BACKGROUND_THINKING", "CHAT_MEMORY", "NIRVANA_VOICE",
        ):
            env[f"AURA_{feature}_ENABLED"] = "0"
        launcher = [
            sys.executable, "-IB", str(HERE / "oci_a1_launch_local_https.py"),
            "--stage-dir", str(stage), "--commit", args.commit,
            "--bundle-manifest-sha256", report["core"]["bundle_manifest_sha256"],
            "--cert", str(cert), "--tls-key", str(args.tls_key.absolute()),
            "--devices", str(args.devices.absolute()), "--core-key-file", str(key_path),
            "--core-port", str(args.core_port), "--port", str(args.port),
            "--stock-web-bundle", str(web),
            "--stock-web-sha256", report["web"]["archive_sha256"],
        ]
        if peers is not None:
            launcher.extend(("--private-ip", host, "--private-network", str(peers)))
        for option, path in (("--saved-chat-dir", args.saved_chat_dir), ("--tasks-dir", args.tasks_dir)):
            if path is not None:
                launcher.extend((option, str(path.absolute())))
        for option, path in (("--tasks-postgres-config", args.tasks_postgres_config),
                             ("--saved-chat-postgres-config", args.saved_chat_postgres_config)):
            if path is not None:
                launcher.extend((option, str(regular_input(path, stage, private=True))))
        core_entry = LAUNCH_CORE if args.local_chat_preload_sha256 else LEGACY_LAUNCH_CORE
        if getattr(args, "preload_device_voice_model", False):
            core_entry = LAUNCH_VOICE
        if piper_config is not None:
            env["AURA_PAIRED_DEVICE_PIPER_CONFIG"] = str(piper_config)
            launcher.append("--device-voice")
            core_entry = core_entry.replace("runpy.run_module(", VOICE_INIT + "runpy.run_module(", 1)
        if vision_config is not None:
            env["AURA_PAIRED_DEVICE_VISION_CONFIG"] = str(vision_config)
            launcher.append("--device-vision")
            core_entry = core_entry.replace("runpy.run_module(", VISION_INIT + "runpy.run_module(", 1)
        if whisper_config is not None:
            env["AURA_PAIRED_DEVICE_WHISPER_CONFIG"] = str(whisper_config)
            launcher.append("--device-transcription")
            if args.device_microphone:
                launcher.append("--device-microphone")
            core_entry = core_entry.replace("runpy.run_module(", TRANSCRIPTION_INIT + "runpy.run_module(", 1)
        core = [sys.executable, "-IB", "-c", core_entry, str(stage / "core" / "src")]
        with child(core, work=runtime, env=env) as core_process:
            wait_core(core_process, args.core_port, args.timeout)
            expect_core_auth(args.core_port, core_key)
            with child(launcher, work=work) as gateway:
                wait_gateway(gateway, args.port, ctx, args.timeout, host=host)
                result = {"status": "ready", "scope": "same_host_https" if peers is None else "opt_in_private_ipv4_https",
                          "commit": args.commit, "url": origin(args.port, host) + "/cihaz", "model_acceptance": "not_run"}
                if getattr(args, "preload_device_voice_model", False):
                    result["device_voice_model_preload"] = "verified_local_resident_at_start"
                if device_key is not None:
                    result["model_acceptance"] = accept(
                        args.port, ctx, device_key, host=host, require_turkish_answer=require_turkish_answer,
                    )
                print(json.dumps(result, sort_keys=True), flush=True)
                if args.check:
                    return 0
                while core_process.poll() is None and gateway.poll() is None:
                    time.sleep(0.25)
                raise RuntimeExited("Core veya HTTPS geçidi kapandı; paket çifti birlikte durduruldu.")


def preload_digest(raw):
    if not PRELOAD_DIGEST.fullmatch(raw):
        raise argparse.ArgumentTypeError("Ollama manifest özeti 64 küçük onaltılık karakter olmalı.")
    return raw


def runtime_options(parser, *, probes=True, isolated_check=False):
    for name in ("cert", "tls-key", "devices"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--local-chat-preload-sha256", type=preload_digest,
                        help="İsteğe bağlı: bu yerel model özetiyle açılışta yalnız bir kez yükle.")
    parser.add_argument("--trust-ca", type=Path)
    if not isolated_check:
        clip_store = parser.add_mutually_exclusive_group()
        clip_store.add_argument("--saved-chat-dir", type=Path)
        clip_store.add_argument("--saved-chat-postgres-config", type=Path)
        task_store = parser.add_mutually_exclusive_group()
        task_store.add_argument("--tasks-dir", type=Path)
        task_store.add_argument("--tasks-postgres-config", type=Path)
        parser.add_argument("--device-piper-config", type=Path,
                            help="İsteğe bağlı: cihaz sohbetinde sabit yerel Türkçe Piper yanıtı.")
        parser.add_argument("--device-whisper-config", type=Path,
                            help="İsteğe bağlı: seçilen kısa Türkçe ses dosyasını yazıya dök.")
        parser.add_argument("--device-vision-config", type=Path,
                            help="İsteğe bağlı: seçilen tek ürün fotoğrafını yerel modelle açıkla.")
        parser.add_argument("--device-voice-model",
                            help="İsteğe bağlı: kısa ses yanıtı için sabit yerel Ollama etiketi.")
        parser.add_argument("--device-voice-model-sha256", type=preload_digest,
                            help="Aynı Ollama sunucusundaki ses yanıtı modelinin doğrulanmış özeti.")
        parser.add_argument("--preload-device-voice-model", action="store_true",
                            help="İsteğe bağlı: sabit ses modelini açılışta, kullanıcı verisi olmadan yükle.")
        parser.add_argument("--device-microphone", action="store_true",
                            help="İsteğe bağlı: yalnız doğrulanmış cihaz sayfasında kısa elle kayıt.")
        parser.add_argument("--private-ip")
        parser.add_argument("--private-network")
    if probes:
        parser.add_argument("--accept-device-key-file", type=Path, required=isolated_check)
        parser.add_argument("--require-turkish-answer", action="store_true",
                            help="Cihaz anahtarıyla sabit Türkçe soruya kısa doğru yanıtı doğrula.")
    for name, default in (("port", 8443), ("core-port", 8000), ("ollama-port", 11434), ("timeout", 30)):
        parser.add_argument("--" + name, type=port, default=default,
                            required=isolated_check and name in {"port", "core-port"})
    if isolated_check:
        parser.set_defaults(check=True, private_ip=None, private_network=None,
                            saved_chat_dir=None, tasks_dir=None, tasks_postgres_config=None,
                            saved_chat_postgres_config=None, device_piper_config=None, device_whisper_config=None,
                            device_microphone=False, device_vision_config=None)
    elif probes:
        parser.add_argument("--check", action="store_true", help="Başlama kontrolünden sonra iki süreci kapat.")


def guarded(operation):
    def stop(signum, _frame):
        signal.signal(signal.SIGINT, signal.SIG_IGN)
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        raise Stop(signum)
    signal.signal(signal.SIGINT, stop)
    signal.signal(signal.SIGTERM, stop)
    try:
        return operation()
    except Stop as stop_request:
        return 128 + stop_request.args[0]
    except RuntimeExited as exited:
        print(str(exited), file=sys.stderr)
        return 1
    except LaunchBlocked as blocked:
        print(str(blocked), file=sys.stderr)
        return 2
    except (OSError, ValueError, RecursionError, tarfile.TarError, BadZipFile, StageBlocked,
            http.client.HTTPException, subprocess.SubprocessError):
        print("Paket çifti doğrulanamadı veya başlatılamadı; paket kimliği, boş portlar, TLS, özel dosyalar ve yerel modeli kontrol et.",
              file=sys.stderr)
        return 2


def main():
    parser = Parser(description=__doc__)
    parser.add_argument("--directory", type=Path, required=True)
    parser.add_argument("--commit", required=True)
    parser.add_argument("--index-sha256", required=True)
    runtime_options(parser)
    args = parser.parse_args()
    if args.timeout > 120:
        parser.error("timeout")
    return guarded(lambda: run(args))


if __name__ == "__main__":
    sys.exit(main())
