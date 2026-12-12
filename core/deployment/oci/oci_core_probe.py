"""Deployment checks for the Oracle Ampere A1 AURA Core profile.

The probe uses only the standard library. The service must still pass the real
Core liveness and readiness endpoints, which are intentionally separate.
"""
from __future__ import annotations

import argparse
import getpass
import json
import os
import platform
import time
import warnings
from collections.abc import Mapping
from http.client import HTTPException
from urllib.error import URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener


def configuration_errors(env: Mapping[str, str], operating_system: str, machine: str) -> list[str]:
    errors: list[str] = []
    if operating_system != "Linux" or machine.lower() not in {"aarch64", "arm64"}:
        errors.append("Bu profil Linux ARM64 (Ampere A1) gerektirir.")
    if env.get("AURA_CORE_HOST", "127.0.0.1").strip() != "127.0.0.1":
        errors.append("AURA Core yalnızca 127.0.0.1 adresine bağlanabilir.")
    if _port(env) is None:
        errors.append("AURA_CORE_PORT 1 ile 65535 arasında bir sayı olmalı.")
    if env.get("AURA_STORAGE_MODE", "").strip().casefold() != "local":
        errors.append("İlk A1 kurulumu için AURA_STORAGE_MODE=local olmalı.")
    if env.get("AURA_RUNTIME", "").strip().casefold() != "ollama":
        errors.append("İlk A1 kurulumu için AURA_RUNTIME=ollama olmalı.")
    if not env.get("AURA_MODEL", "").strip():
        errors.append("AURA_MODEL ayarlanmalı.")
    if len(env.get("AURA_API_BEARER_TOKEN", "").strip()) < 32 or any(
        c.isspace() for c in env.get("AURA_API_BEARER_TOKEN", "").strip()
    ):
        errors.append("AURA_API_BEARER_TOKEN en az 32 boşluksuz karakter olmalı.")
    # The Core and optional media clients use these independently. The A1
    # profile points both at the same trusted inference server.
    inference = env.get("AURA_BACKEND_ENDPOINT", "").strip().rstrip("/")
    media = env.get("AURA_OLLAMA_BASE_URL", "").strip().rstrip("/")
    if not _valid_backend(inference):
        errors.append("AURA_BACKEND_ENDPOINT geçerli bir HTTP(S) adresi olmalı; kimlik bilgisi URL'ye yazılmaz.")
    if inference != media:
        errors.append("AURA_BACKEND_ENDPOINT ve AURA_OLLAMA_BASE_URL aynı Ollama adresine işaret etmeli.")
    return errors


def _valid_backend(value: str) -> bool:
    try:
        if any(c.isspace() for c in value) or "\\" in value:
            return False
        url = urlsplit(value)
        port = url.port
        return bool(
            url.scheme in {"http", "https"} and url.hostname
            and url.username is None and url.password is None
            and not url.query and not url.fragment and (port is None or port > 0)
        )
    except ValueError:
        return False


def _port(env: Mapping[str, str]) -> int | None:
    try:
        port = int(env.get("AURA_CORE_PORT", "8000"))
    except ValueError:
        return None
    return port if 1 <= port <= 65535 else None


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _loopback_opener():
    # Ignore ambient proxy settings and never forward a bearer to a redirect.
    return build_opener(ProxyHandler({}), NoRedirect())


def health(port: int, stage: str, timeout: float = 4) -> bool:
    """Check exact HTTP and payload contract; do not use proxy configuration."""
    expected = {"live": "ok", "ready": "ready"}[stage]
    opener = _loopback_opener()
    try:
        with opener.open(f"http://127.0.0.1:{port}/api/health/{stage}", timeout=timeout) as response:
            payload = json.loads(response.read(8193))
            return response.status == 200 and isinstance(payload, dict) and payload.get("status") == expected
    except (OSError, URLError, ValueError, HTTPException, RecursionError):
        return False


def wait_ready(port: int, timeout: int) -> tuple[dict[str, object], bool]:
    """Observe cold start using the two existing health endpoints only."""
    start = time.monotonic()
    deadline = start + timeout
    stage = "live"
    attempts = 0

    def report(status: str) -> dict[str, object]:
        return {
            "status": status, "stage": stage, "attempts": attempts,
            "elapsed_ms": round((time.monotonic() - start) * 1000),
        }

    while (remaining := deadline - time.monotonic()) > 0:
        stage = "live"
        attempts += 1
        if health(port, "live", timeout=min(remaining, 2)):
            stage = "ready"
            remaining = deadline - time.monotonic()
            if (remaining > 0 and health(port, "ready", timeout=min(remaining, 2))
                    and time.monotonic() <= deadline):
                return report("ready"), True
        remaining = deadline - time.monotonic()
        if remaining > 0:
            time.sleep(min(remaining, 0.5))
    return report("timed_out"), False


_ACCEPTANCE_MESSAGE = "Türkçe ve tek kısa cümleyle yanıtla: AURA bağlantı kontrolü başarılı mı?"
_LINE_LIMIT = 128 * 1024
_STREAM_LIMIT = 512 * 1024
_EVENT_LIMIT = 4096


def accept(port: int, bearer: str, timeout: int) -> tuple[dict[str, object], bool]:
    """Exercise the owner-approved, fixed Turkish prompt; never return its text."""
    result: dict[str, object] = {"status": "failed", "stage": "live"}
    if not health(port, "live"):
        return result, False
    result["stage"] = "ready"
    if not health(port, "ready"):
        return result, False
    result["stage"] = "conversation"
    request = Request(
        f"http://127.0.0.1:{port}/api/assistant/respond/stream",
        data=json.dumps({"message": _ACCEPTANCE_MESSAGE}).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Accept": "application/x-ndjson",
            "Authorization": f"Bearer {bearer}",
        },
    )
    started = time.monotonic()
    first_text: float | None = None
    size = 0
    try:
        with _loopback_opener().open(request, timeout=min(timeout, 20)) as response:
            if response.status != 200 or response.headers.get_content_type() != "application/x-ndjson":
                return result, False
            for _ in range(_EVENT_LIMIT):
                line = response.readline(_LINE_LIMIT + 1)
                now = time.monotonic()
                size += len(line)
                if (not line or not line.endswith(b"\n") or len(line) > _LINE_LIMIT
                        or size > _STREAM_LIMIT or now - started > timeout):
                    return result, False
                event = json.loads(line)
                if not isinstance(event, dict) or "error" in event:
                    return result, False
                delta = event.get("delta")
                if first_text is None and isinstance(delta, str) and delta.strip():
                    first_text = now
                if event.get("done") is True:
                    if first_text is None or event.get("finish_reason") != "stop":
                        return result, False
                    return {
                        "status": "passed",
                        "stage": "conversation",
                        "first_text_ms": round((first_text - started) * 1000),
                        "total_ms": round((now - started) * 1000),
                    }, True
    except (OSError, URLError, ValueError, HTTPException, RecursionError):
        pass
    return result, False


def _read_bearer() -> str | None:
    try:
        value = os.environ.get("AURA_API_BEARER_TOKEN")
        if value is None:
            with warnings.catch_warnings():
                warnings.simplefilter("error", getpass.GetPassWarning)
                value = getpass.getpass("AURA erişim anahtarı (gizli): ")
    except (EOFError, OSError, getpass.GetPassWarning):
        return None
    # Keep header values printable ASCII without whitespace/control characters.
    return value if len(value) >= 32 and all(33 <= ord(c) <= 126 for c in value) else None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("check", choices=["config", "live", "ready", "wait-ready", "accept"])
    parser.add_argument("--timeout", type=int, default=120,
                        help="Hazır olmayı bekleme veya kabul konuşması için süre (1–300 saniye)")
    args = parser.parse_args()
    if args.check == "config":
        errors = configuration_errors(os.environ, platform.system(), platform.machine())
        for error in errors:
            print(error)
        if not errors:
            print("AURA A1 başlangıç ayarları geçerli; çalışma durumu henüz doğrulanmadı.")
        return int(bool(errors))

    port = _port(os.environ)
    if args.check in {"accept", "wait-ready"}:
        if not 1 <= args.timeout <= 300:
            parser.error("--timeout 1 ile 300 saniye arasında olmalı.")
        if port is None:
            print(json.dumps({"status": "failed", "stage": "configuration"}))
            return 1
        if args.check == "wait-ready":
            report, passed = wait_ready(port, args.timeout)
            print(json.dumps(report, sort_keys=True))
            return 0 if passed else 1
        bearer = _read_bearer()
        if bearer is None:
            print(json.dumps({"status": "failed", "stage": "credential"}))
            return 1
        report, passed = accept(port, bearer, args.timeout)
        print(json.dumps(report, sort_keys=True))
        return 0 if passed else 1

    ok = port is not None and health(port, args.check)
    if args.check == "live":
        print("AURA süreci yanıt veriyor." if ok else "AURA sürecine yerel bağlantı kurulamadı.")
    else:
        print("AURA hazır." if ok else "AURA hazır değil; Core ve Ollama günlüklerini kontrol et.")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
