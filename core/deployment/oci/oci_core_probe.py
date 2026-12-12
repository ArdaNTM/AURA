"""Deployment checks for the Oracle Ampere A1 AURA Core profile.

The probe uses only the standard library. The service must still pass the real
Core liveness and readiness endpoints, which are intentionally separate.
"""
from __future__ import annotations

import argparse
import json
import os
import platform
from collections.abc import Mapping
from urllib.error import URLError
from urllib.parse import urlsplit
from urllib.request import ProxyHandler, build_opener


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


def health(port: int, stage: str, timeout: float = 4) -> bool:
    """Check exact HTTP and payload contract; do not use proxy configuration."""
    expected = {"live": "ok", "ready": "ready"}[stage]
    opener = build_opener(ProxyHandler({}))
    try:
        with opener.open(f"http://127.0.0.1:{port}/api/health/{stage}", timeout=timeout) as response:
            payload = json.loads(response.read(8193))
            return response.status == 200 and isinstance(payload, dict) and payload.get("status") == expected
    except (OSError, URLError, ValueError):
        return False


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("check", choices=["config", "live", "ready"])
    args = parser.parse_args()
    if args.check == "config":
        errors = configuration_errors(os.environ, platform.system(), platform.machine())
        for error in errors:
            print(error)
        if not errors:
            print("AURA A1 başlangıç ayarları geçerli; çalışma durumu henüz doğrulanmadı.")
        return int(bool(errors))

    port = _port(os.environ)
    ok = port is not None and health(port, args.check)
    if args.check == "live":
        print("AURA süreci yanıt veriyor." if ok else "AURA sürecine yerel bağlantı kurulamadı.")
    else:
        print("AURA hazır." if ok else "AURA hazır değil; Core ve Ollama günlüklerini kontrol et.")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
