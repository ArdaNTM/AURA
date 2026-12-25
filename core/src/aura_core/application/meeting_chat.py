"""One governed, offline draft workflow for the normal chat's planning route."""
from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date
import re
from threading import RLock
from time import monotonic
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

from aura_core.application.chat_dates import parse_explicit_date
from aura_core.application.goal_planning import GoalStep, plan_goal_steps
from aura_core.kernel.capabilities import CapabilityCategory, CapabilityDefinition, ProviderType
from aura_core.kernel.permissions import (
    AuthorizationDecision, AuthorizationLevel, AuthorizationRequest, PermissionPolicy, RiskLevel,
)
from aura_core.kernel.services import ServiceCategory, ServiceDefinition
from aura_core.quantitative_component import decimal_engine

_CAP = "meeting.invitation.draft"
_SCOPE = "local-chat/invitation-draft"
_TTL = 900
_MAX_PENDING = 256
# Full-clause grammar: no ignored instructions, negations, quoted text or recipients.
_AMOUNT = r"[0-9]{1,14}(?:[.,][0-9]{1,8})?"
_SEP = r"(?:\s*[,;]\s*(?:ve\s+)?|\s+ve\s+)"
_START = re.compile(
    rf"(?:lütfen\s+)?(?P<sum>(?P<left>{_AMOUNT})\s*(?:dakika(?:yı)?\s*)?"
    rf"(?:ve|ile|\+)\s*(?P<right>{_AMOUNT})\s*dakika(?:yı)?\s+(?:topla|hesapla))"
    rf"{_SEP}(?P<date>toplantı(?:nın)?\s+tarihini\s+sor)"
    rf"{_SEP}(?P<draft>(?:bir\s+)?davet\s+taslağı\s+(?:hazırla|oluştur))[.!]?",
    re.IGNORECASE,
)
_CANCEL = frozenset({"iptal", "iptal et", "vazgeç", "vazgeçtim", "durdur"})


class MeetingGoal(BaseModel):
    id: Literal["sum", "date", "draft"]
    start: int
    end: int
    status: Literal["complete", "waiting", "blocked", "failed"]


class MeetingRevisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: str = Field(pattern=r"^[a-f0-9]{32}$")
    field: Literal["date", "body", "amounts"]
    value: str = Field(min_length=1, max_length=2000)


class MeetingDraftState(BaseModel):
    revision: str
    date: str
    minutes: str
    body: str


class MeetingTurn(BaseModel):
    reply: str
    continuation: str | None = None
    draft: str | None = None
    minutes: str | None = None
    goals: list[MeetingGoal] = Field(default_factory=list)
    sent: Literal[False] = False
    editable: MeetingDraftState | None = None


@dataclass(frozen=True, slots=True)
class _Pending:
    owner: str
    minutes: str
    expires: float
    spans: tuple[tuple[int, int], ...]


_DEFAULT_BODY = "Merhaba,\nSizi belirtilen tarihteki toplantıya davet ediyorum.\n"
_REVISED_AMOUNTS = re.compile(rf"({_AMOUNT})\s*\+\s*({_AMOUNT})")


@dataclass(frozen=True, slots=True)
class _Draft:
    request: _Pending
    date: date
    body: str


def _allowed(engine, owner: str, token: str) -> bool:
    if engine is None:
        return False
    decision = engine.authorize(AuthorizationRequest(
        request_id=f"meeting-draft:{uuid4()}", principal_id=owner, capability_id=_CAP,
        operation_id=_CAP, resource_scope=_SCOPE, risk_level=RiskLevel.MINIMAL, task_id=token,
    ))
    return decision.decision is AuthorizationDecision.ALLOW


def _deny() -> MeetingTurn:
    return MeetingTurn(reply="Davet taslağı için izin yok. Hiçbir şey gönderilmedi.")


def install_meeting_draft_policy(kernel, principal_id: str) -> None:
    """Grant only generation of an unsent local preview, never send/schedule."""
    service = kernel.service_registry.register(
        ServiceDefinition(
            name="chat_meeting_draft", version="1.0.0", provider="aura",
            category=ServiceCategory.KERNEL, capabilities={_CAP},
        ),
        object(),
    )
    kernel.capability_registry.register(CapabilityDefinition(
        capability_id=_CAP, name="Unsent invitation draft", version="1.0.0",
        description="Formats an on-screen invitation draft without external actions.",
        provider_id=service.service_id, provider_type=ProviderType.CORE,
        category=CapabilityCategory.PLANNING, required_permissions=frozenset({_CAP}),
    ))
    kernel.permission_engine.add_policy(PermissionPolicy(
        policy_id="local-chat-meeting-draft", policy_version="1",
        principal_id=principal_id, capability_id=_CAP, operation_id=_CAP,
        resource_scope=_SCOPE, authorization_level=AuthorizationLevel.EXECUTE,
        decision=AuthorizationDecision.ALLOW,
    ))


_STEPS = (
    GoalStep("sum", "Süreleri hesapla"),
    GoalStep("date", "Toplantı tarihini sor", dependencies=("sum",)),
    GoalStep("draft", "Gönderilmemiş taslak hazırla", dependencies=("sum", "date")),
)


def _goals(
    pending: _Pending, token: str, *, completed: bool = False, draft_failed: bool = False,
) -> list[MeetingGoal]:
    done = ("sum", "date", "draft") if completed else ("sum", "date") if draft_failed else ("sum",)
    # This projection's identity is internal; the actual principal is checked
    # separately on every load and passed unchanged to the Permission Engine.
    projected = plan_goal_steps(_STEPS, principal_id="chat", goal_id=token, claimed_completed=done)
    return [
        MeetingGoal(id=step.step_id, start=span[0], end=span[1],
                    status=("failed" if draft_failed and step.step_id == "draft" else
                            "complete" if step.step_id in done else
                            "waiting" if step.step_id in projected.current_ready_ids else "blocked"))
        for step, span in zip(_STEPS, pending.spans, strict=True)
    ]


class MeetingChat:
    """Ephemeral opaque continuation bound to the authenticated principal."""

    def __init__(self) -> None:
        self._pending: dict[str, _Pending] = {}
        self._drafts: dict[str, _Draft] = {}
        self._lock = RLock()

    def turn(self, text: str, owner: str, token: str | None, permission_engine) -> MeetingTurn | None:
        with self._lock:
            now = monotonic()
            for key, pending in list(self._pending.items()):
                if pending.expires <= now:
                    del self._pending[key]
            if token is not None:
                return self._resume(text.strip(), owner, token, permission_engine)
            match = _START.fullmatch(text.strip())
            if not match:
                return None
            left, right = (decimal_engine.parse_decimal(match[group]) for group in ("left", "right"))
            minutes = decimal_engine.decimal_text(decimal_engine.calculate_decimal(left, "+", right))
            if len(self._pending) >= _MAX_PENDING:
                return MeetingTurn(reply="Şu anda yeni toplantı taslağı başlatılamıyor. Lütfen daha sonra tekrar dene.")
            token = uuid4().hex
            offset = len(text) - len(text.lstrip())
            pending = _Pending(owner, minutes, now + _TTL, tuple(
                (offset + match.start(step.step_id), offset + match.end(step.step_id))
                for step in _STEPS
            ))
            self._pending[token] = pending
            return MeetingTurn(
                reply=f"Toplam {minutes} dakika. Toplantı hangi tarihte?",
                continuation=token, minutes=pending.minutes, goals=_goals(pending, token),
            )

    def _resume(self, text: str, owner: str, token: str, engine) -> MeetingTurn:
        pending = self._pending.get(token)
        if pending is None or pending.owner != owner:
            return MeetingTurn(reply="Bu taslak oturumu artık geçerli değil. İstersen isteğini yeniden yaz.")
        if text.casefold().rstrip(".!") in _CANCEL:
            del self._pending[token]
            return MeetingTurn(reply="Toplantı taslağı iptal edildi. Hiçbir şey gönderilmedi.")
        meeting_date = parse_explicit_date(text)
        if meeting_date is None:
            return MeetingTurn(
                reply="Toplantı tarihini gün.ay.yıl biçiminde yazar mısın? İptal etmek için “iptal” yaz.",
                continuation=token, minutes=pending.minutes, goals=_goals(pending, token),
            )
        del self._pending[token]
        try:
            allowed = _allowed(engine, owner, token)
        except (RuntimeError, ValueError):
            allowed = False  # Permission failure never drops the independent result.
        if not allowed:
            return MeetingTurn(
                reply="Davet taslağı oluşturulamadı. Hesap sonucu korundu; hiçbir şey gönderilmedi.",
                minutes=pending.minutes, goals=_goals(pending, token, draft_failed=True),
            )
        return self._publish(
            _Draft(pending, meeting_date, _DEFAULT_BODY),
            "Davet taslağı hazır. Düzenleyebilirsin; hiçbir şey gönderilmedi.",
        )

    def _publish(self, draft: _Draft, message: str) -> MeetingTurn:
        now = monotonic()
        for key, old in list(self._drafts.items()):
            if old.request.expires <= now:
                del self._drafts[key]
        if len(self._drafts) >= _MAX_PENDING:
            self._drafts.pop(next(iter(self._drafts)))
        revision = uuid4().hex
        self._drafts[revision] = draft
        return MeetingTurn(
            reply=message,
            draft=(f"Konu: Toplantı daveti\nTarih: {draft.date:%d.%m.%Y}\n"
                   f"Süre: {draft.request.minutes} dakika\n\n{draft.body}"),
            goals=_goals(draft.request, revision, completed=True),
            editable=MeetingDraftState(
                revision=revision, date=draft.date.isoformat(),
                minutes=draft.request.minutes, body=draft.body,
            ),
        )

    def revise(self, owner: str, body: MeetingRevisionRequest, engine) -> MeetingTurn:
        with self._lock:
            draft = self._drafts.get(body.revision)
            if draft is None or draft.request.owner != owner or draft.request.expires <= monotonic():
                return MeetingTurn(reply="Bu taslağın düzenleme oturumu artık geçerli değil.")
            new_date = parse_explicit_date(body.value.strip()) if body.field == "date" else None
            if body.field == "date" and new_date is None:
                return MeetingTurn(reply="Geçerli bir tarih gir: gün.ay.yıl.")
            amounts = _REVISED_AMOUNTS.fullmatch(body.value.strip()) if body.field == "amounts" else None
            if body.field == "amounts" and amounts is None:
                return MeetingTurn(reply="İki süreyi dakika olarak yaz: örneğin 18 + 24.")
            if body.field == "body" and not body.value.strip():
                return MeetingTurn(reply="Taslak metni boş olamaz.")
            if not _allowed(engine, owner, body.revision):
                del self._drafts[body.revision]
                return _deny()
            if new_date is not None:
                revised = replace(draft, date=new_date)
            elif amounts is not None:
                left, right = (decimal_engine.parse_decimal(value) for value in amounts.groups())
                minutes = decimal_engine.decimal_text(decimal_engine.calculate_decimal(left, "+", right))
                revised = _Draft(replace(draft.request, minutes=minutes), draft.date, _DEFAULT_BODY)
            else:
                revised = replace(draft, body=body.value)
            del self._drafts[body.revision]
            return self._publish(revised, "Taslak güncellendi. Hiçbir şey gönderilmedi.")
