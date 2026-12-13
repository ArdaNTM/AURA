from time import sleep
from ipaddress import ip_address
from urllib.parse import urlsplit
import json
from typing import Any, Protocol, runtime_checkable

import httpx

from aura_core.runtime.errors import BackendUnavailableError


@runtime_checkable
class JsonTransport(Protocol):
    def get_json(
        self,
        endpoint: str,
        timeout: float,
    ) -> dict[str, Any]:
        ...

    def post_json(
        self,
        endpoint: str,
        payload: dict[str, Any],
        timeout: float,
    ) -> dict[str, Any]:
        ...


def _ollama_http_error(exc: httpx.HTTPStatusError) -> BackendUnavailableError:
    code = exc.response.status_code
    if code == 404:
        return BackendUnavailableError(
            "Ollama model bulunamadi. 'ollama list' ve 'ollama pull qwen3' komutlarini kontrol edin."
        )
    if code in {401, 403}:
        return BackendUnavailableError("Ollama istegi yetkilendirme nedeniyle reddedildi.")
    if code >= 500:
        return BackendUnavailableError("Ollama sunucusu yanit veremiyor (HTTP 5xx).")
    return BackendUnavailableError(f"Ollama istegi reddedildi (HTTP {code}).")


def _bounded_stream_event(line: str, total_bytes: int) -> tuple[dict[str, Any] | None, int]:
    if not line.strip():
        return None, total_bytes
    size = len(line.encode("utf-8"))
    total_bytes += size
    if size > 65536 or total_bytes > 1048576:
        raise ValueError("Inference stream exceeded response budget")
    event = json.loads(line)
    if not isinstance(event, dict):
        raise ValueError("Inference stream emitted a non-object event")
    return event, total_bytes


def _trust_environment(endpoint: str) -> bool:
    """Never put a configured loopback inference request on an ambient proxy."""
    try:
        host = urlsplit(endpoint).hostname
        if host == "localhost":
            return False
        return not ip_address(host).is_loopback
    except (TypeError, ValueError):
        return True


class HttpJsonTransport:
    def get_json(
        self,
        endpoint: str,
        timeout: float,
    ) -> dict[str, Any]:
        try:
            response = httpx.get(
                endpoint,
                timeout=timeout,
                trust_env=_trust_environment(endpoint),
            )
            response.raise_for_status()
        except httpx.RequestError as exc:
            raise BackendUnavailableError(
                "Inference backend is unavailable"
            ) from exc

        return response.json()

    def post_json(
        self,
        endpoint: str,
        payload: dict[str, Any],
        timeout: float,
    ) -> dict[str, Any]:
        # Inference calls do not execute tools, but a retry can still consume
        # GPU resources. Retry only when connection/transport setup fails;
        # never replay a request after a read timeout or HTTP status error,
        # because generation may still be running on the backend.
        for attempt in range(2):
            try:
                response = httpx.post(
                    endpoint,
                    json=payload,
                    timeout=timeout,
                    trust_env=_trust_environment(endpoint),
                )
                response.raise_for_status()
                return response.json()
            except (httpx.ConnectError, httpx.ConnectTimeout, httpx.RemoteProtocolError) as exc:
                if attempt == 0:
                    sleep(0.3)
                    continue
                raise BackendUnavailableError(
                    "Inference backend is unavailable (transient connection failed twice)"
                ) from exc
            except httpx.ReadTimeout as exc:
                raise BackendUnavailableError(
                    "Inference backend is unavailable (model response timed out; "
                    "review AURA_BACKEND_TIMEOUT and Ollama model resources)"
                ) from exc
            except httpx.RequestError as exc:
                raise BackendUnavailableError(
                    "Inference backend is unavailable"
                ) from exc
        raise AssertionError("Inference transport retry loop exhausted")

    def post_stream_json(
        self,
        endpoint: str,
        payload: dict[str, Any],
        timeout: float,
    ):
        """Yield bounded NDJSON from Ollama without buffering the full answer.

        Streaming is not retried after the first byte; a replay may duplicate
        GPU inference. This method is transport-only, never tool dispatch.
        """
        total_bytes = 0
        try:
            with httpx.Client(timeout=httpx.Timeout(timeout, connect=min(timeout, 10.0)),
                              trust_env=_trust_environment(endpoint)) as client:
                with client.stream("POST", endpoint, json=payload) as response:
                    response.raise_for_status()
                    for line in response.iter_lines():
                        event, total_bytes = _bounded_stream_event(line, total_bytes)
                        if event is None:
                            continue
                        yield event
                        if event.get("done") is True:
                            return
                    raise ValueError("Inference stream closed without terminal completion")
        except httpx.HTTPStatusError as exc:
            raise _ollama_http_error(exc) from exc
        except httpx.ReadTimeout as exc:
            raise BackendUnavailableError(
                "Ollama model yaniti zaman asimina ugradi; AURA_BACKEND_TIMEOUT ve model kaynaklarini kontrol edin."
            ) from exc
        except httpx.ConnectError as exc:
            raise BackendUnavailableError(
                "Ollama baglantisi kurulamadi; yerel Ollama servisini kontrol edin."
            ) from exc
        except httpx.RequestError as exc:
            raise BackendUnavailableError("Ollama akisi sirasinda baglanti kesildi.") from exc


    async def post_stream_json_async(
        self, endpoint: str, payload: dict[str, Any], timeout: float,
    ):
        """Native cancellable HTTP stream: closing the client drops the model request."""
        total_bytes = 0
        try:
            async with httpx.AsyncClient(
                timeout=httpx.Timeout(timeout, connect=min(timeout, 10.0)),
                trust_env=_trust_environment(endpoint),
            ) as client:
                async with client.stream("POST", endpoint, json=payload) as response:
                    response.raise_for_status()
                    async for line in response.aiter_lines():
                        event, total_bytes = _bounded_stream_event(line, total_bytes)
                        if event is None:
                            continue
                        yield event
                        if event.get("done") is True:
                            return
                    raise ValueError("Inference stream closed without terminal completion")
        except httpx.HTTPStatusError as exc:
            raise _ollama_http_error(exc) from exc
        except httpx.ReadTimeout as exc:
            raise BackendUnavailableError(
                "Ollama model yaniti zaman asimina ugradi; AURA_BACKEND_TIMEOUT ve model kaynaklarini kontrol edin."
            ) from exc
        except httpx.ConnectError as exc:
            raise BackendUnavailableError(
                "Ollama baglantisi kurulamadi; yerel Ollama servisini kontrol edin."
            ) from exc
        except httpx.RequestError as exc:
            raise BackendUnavailableError("Ollama akisi sirasinda baglanti kesildi.") from exc
