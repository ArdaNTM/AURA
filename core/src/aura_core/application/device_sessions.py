"""Opt-in in-process session records for a future conversation-only gateway.

No routes, login, owner permissions, or persistent or shared session storage.
Only an already-trusted host may issue or revoke records.
"""
from __future__ import annotations

from dataclasses import dataclass
import hmac
import math
import re
import secrets
from threading import Lock
from time import monotonic
from typing import Callable, ClassVar, Literal

_PREFIX = "aura-ds.v1."
_BEARER = re.compile(r"aura-ds\.v1\.[A-Za-z0-9_-]{43}", re.ASCII)
_IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", re.ASCII)
_SESSION_ID = re.compile(r"[a-f0-9]{32}", re.ASCII)
_CONTEXT = b"aura-conversation-device-session-v1\x00"
MAX_SESSION_CAPACITY = 128
MAX_SESSION_SECONDS = 3600


class DeviceSessionError(RuntimeError):
    """Fixed, safe lifecycle error without supplied identifiers or tokens."""


class _ClockError(DeviceSessionError):
    pass


@dataclass(frozen=True, slots=True)
class DeviceSession:
    """Snapshot of an authenticated conversation-only record, not future authorization."""

    session_id: str
    subject_id: str
    device_id: str
    expires_at_monotonic: float
    scope: ClassVar[Literal["conversation"]] = "conversation"


class IssuedDeviceSession:
    # Not a dataclass or dict: generic JSON/asdict helpers must not export the bearer.
    __slots__ = ("_session", "_bearer")

    def __init__(self, session: DeviceSession, bearer: str) -> None:
        self._session = session
        self._bearer = bearer

    @property
    def session(self) -> DeviceSession:
        return self._session

    @property
    def bearer(self) -> str:
        return self._bearer

    def __repr__(self) -> str:
        return "IssuedDeviceSession(bearer=<redacted>)"

    def __reduce_ex__(self, protocol: int):
        raise TypeError("Cihaz oturum sırrı serileştirilemez.")


class ConversationDeviceSessions:
    """Process-local sessions. A fresh host must authenticate every request.

    Subject and device IDs are opaque and issued by a trusted host; callers
    cannot prove identity by providing a matching string. Authorize before
    calling issue/revoke. Never expose a loopback service key as a device bearer.
    """

    def __init__(
        self,
        *,
        enabled: bool = False,
        ttl_seconds: int = 900,
        capacity: int = 32,
        clock: Callable[[], float] = monotonic,
    ) -> None:
        if type(enabled) is not bool:
            raise ValueError("Oturum özelliği yalnız açık boolean tercih ile etkinleşebilir.")
        if type(ttl_seconds) is not int or not 1 <= ttl_seconds <= MAX_SESSION_SECONDS:
            raise ValueError("Oturum süresi 1–3600 saniye arasında olmalı.")
        if type(capacity) is not int or not 1 <= capacity <= MAX_SESSION_CAPACITY:
            raise ValueError("Oturum kapasitesi 1–128 arasında olmalı.")
        self._enabled = enabled
        self._ttl_seconds = ttl_seconds
        self._capacity = capacity
        self._clock = clock
        self._last_now: float | None = None
        self._lock = Lock()
        self._key = secrets.token_bytes(32) if enabled else b""
        self._records: dict[bytes, DeviceSession] = {}
        self._by_session: dict[str, bytes] = {}
        self._by_device: dict[tuple[str, str], bytes] = {}

    def _digest(self, bearer: str) -> bytes:
        return hmac.digest(self._key, _CONTEXT + bearer.encode("ascii"), "sha256")

    def _remove(self, digest: bytes) -> None:
        entry = self._records.pop(digest)
        del self._by_session[entry.session_id]
        del self._by_device[(entry.subject_id, entry.device_id)]

    def _now(self) -> float:
        try:
            now = self._clock()
            valid = (type(now) in (float, int) and math.isfinite(now) and now >= 0
                     and (self._last_now is None or now >= self._last_now))
        except (OverflowError, OSError):
            valid = False
        if not valid:
            self._records.clear()
            self._by_session.clear()
            self._by_device.clear()
            raise _ClockError("Oturum saati doğrulanamadı; kayıtlar geçersiz.")
        self._last_now = float(now)
        return self._last_now

    def _expire(self, now: float) -> None:
        expired = [digest for digest, entry in self._records.items()
                   if now >= entry.expires_at_monotonic]
        for digest in expired:
            self._remove(digest)

    def issue(
        self, subject_id: str, device_id: str, *, replace_existing: bool = False,
    ) -> IssuedDeviceSession:
        """Trusted host operation. Never automatically evict an active client."""
        if not self._enabled:
            raise DeviceSessionError("Cihaz sohbet oturumları kapalı.")
        if (type(subject_id) is not str or not _IDENTIFIER.fullmatch(subject_id)
                or type(device_id) is not str or not _IDENTIFIER.fullmatch(device_id)
                or type(replace_existing) is not bool):
            raise DeviceSessionError("Cihaz oturumu tanıtıcısı geçersiz.")
        with self._lock:
            now = self._now()
            self._expire(now)
            key = (subject_id, device_id)
            old_digest = self._by_device.get(key)
            if old_digest is not None and not replace_existing:
                raise DeviceSessionError("Bu cihazın etkin oturumu var.")
            if old_digest is None and len(self._records) >= self._capacity:
                raise DeviceSessionError("Etkin cihaz oturumu kapasitesi dolu.")

            for _ in range(8):
                bearer = _PREFIX + secrets.token_urlsafe(32)
                digest = self._digest(bearer)
                session_id = secrets.token_hex(16)
                if digest not in self._records and session_id not in self._by_session:
                    break
            else:
                raise DeviceSessionError("Benzersiz cihaz oturumu üretilemedi.")

            expires = now + self._ttl_seconds
            if not math.isfinite(expires) or expires <= now:
                raise _ClockError("Oturumun sona eriş zamanı hesaplanamadı.")
            entry = DeviceSession(session_id, subject_id, device_id, expires)
            if old_digest is not None:
                self._remove(old_digest)
            self._records[digest] = entry
            self._by_session[session_id] = digest
            self._by_device[key] = digest
            return IssuedDeviceSession(entry, bearer)

    def authenticate(self, bearer: str) -> DeviceSession | None:
        """Check the current record and absolute TTL. Never extend the TTL."""
        if (not self._enabled or type(bearer) is not str or len(bearer) != len(_PREFIX) + 43
                or not _BEARER.fullmatch(bearer)):
            return None
        with self._lock:
            try:
                self._expire(self._now())
            except _ClockError:
                return None
            return self._records.get(self._digest(bearer))

    def revoke(self, subject_id: str, session_id: str) -> bool:
        """Trusted host operation; one subject cannot revoke another's record."""
        if (not self._enabled or type(subject_id) is not str or not _IDENTIFIER.fullmatch(subject_id)
                or type(session_id) is not str or not _SESSION_ID.fullmatch(session_id)):
            return False
        with self._lock:
            try:
                self._expire(self._now())
            except _ClockError:
                return False
            digest = self._by_session.get(session_id)
            if digest is None or self._records[digest].subject_id != subject_id:
                return False
            self._remove(digest)
            return True
