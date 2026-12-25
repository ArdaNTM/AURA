"""Generate editable, unsent plain-text correspondence from explicit chat input."""
from __future__ import annotations

import re
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel

from aura_core.kernel.capabilities import CapabilityCategory, CapabilityDefinition, ProviderType
from aura_core.kernel.permissions import (
    AuthorizationDecision, AuthorizationLevel, AuthorizationRequest, PermissionPolicy, RiskLevel,
)
from aura_core.kernel.services import ServiceCategory, ServiceDefinition

_CAPABILITY = "communication.draft.preview"
_SCOPE = "local-chat/unsent-correspondence"
_CHANNEL = r"(?P<kind>e[ -]?posta|mesaj)"
_VERB = r"\s+taslağı\s+(?:hazırla|oluştur|yaz)"
_EXPLICIT = re.compile(rf"(?:lütfen\s+)?{_CHANNEL}{_VERB}\s*:\s*(?P<body>.{{1,1800}})", re.I | re.S)
_TOPIC = re.compile(
    rf"(?:lütfen\s+)?[“\"](?P<topic>[^”\"\r\n]{{2,160}})[”\"]\s+hakkında\s+"
    rf"{_CHANNEL}{_VERB}[.!]?", re.I,
)


class CommunicationDraft(BaseModel):
    channel: Literal["email", "message"]
    subject: str | None = None
    body: str
    sent: Literal[False] = False


class CommunicationTurn(BaseModel):
    reply: str
    draft: CommunicationDraft | None = None


def install_communication_draft_policy(kernel, principal_id: str) -> None:
    service = kernel.service_registry.register(ServiceDefinition(
        name="chat_communication_draft", version="1.0.0", provider="aura",
        category=ServiceCategory.KERNEL, capabilities={_CAPABILITY},
    ), object())
    kernel.capability_registry.register(CapabilityDefinition(
        capability_id=_CAPABILITY, name="Unsent correspondence preview", version="1.0.0",
        description="Formats an on-screen draft from explicit text; cannot access accounts or send.",
        provider_id=service.service_id, provider_type=ProviderType.CORE, category=CapabilityCategory.PLANNING,
        required_permissions=frozenset({_CAPABILITY}),
    ))
    kernel.permission_engine.add_policy(PermissionPolicy(
        policy_id="local-chat-communication-draft", policy_version="1",
        principal_id=principal_id, capability_id=_CAPABILITY, operation_id=_CAPABILITY,
        resource_scope=_SCOPE, authorization_level=AuthorizationLevel.EXECUTE,
        decision=AuthorizationDecision.ALLOW,
    ))


def prepare_communication(text: str, owner: str, engine) -> CommunicationTurn | None:
    raw = text.strip()
    match = _EXPLICIT.fullmatch(raw) or _TOPIC.fullmatch(raw)
    if match is None:
        return None
    explicit = match.groupdict().get("body", "").strip()
    topic = match.groupdict().get("topic", "").strip()
    if not (explicit or topic) or any(
        (ord(ch) < 32 and ch not in "\n\r\t") or ord(ch) == 127 for ch in explicit + topic
    ):
        return CommunicationTurn(reply="Taslak için geçerli bir konu veya metin yaz.")
    if engine is None or engine.authorize(AuthorizationRequest(
        request_id=f"communication-preview:{uuid4()}", principal_id=owner,
        capability_id=_CAPABILITY, operation_id=_CAPABILITY, resource_scope=_SCOPE,
        risk_level=RiskLevel.MINIMAL,
    )).decision is not AuthorizationDecision.ALLOW:
        return CommunicationTurn(reply="Yerel taslak için izin yok. Hiçbir şey gönderilmedi.")
    email = match["kind"].casefold() != "mesaj"
    body = explicit or f"Merhaba,\n\n{topic} hakkında görüşmek isterim. Uygun olduğunda haber verir misin?"
    if email and not explicit:
        body += "\n\nTeşekkürler."
    return CommunicationTurn(
        reply="Düzenlenebilir taslak hazır. Hiçbir şey gönderilmedi.",
        draft=CommunicationDraft(
            channel="email" if email else "message",
            subject=(topic or "Taslak") if email else None,
            body=body,
        ),
    )
