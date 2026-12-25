"""Authenticated, bounded follow-up for missing fields in review-only chat plans."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
import re
from threading import RLock
from time import monotonic
from typing import Literal, TYPE_CHECKING
from uuid import uuid4

from pydantic import BaseModel

if TYPE_CHECKING:
    from aura_core.application.directive_review import DirectiveReview

FieldKind = Literal["date", "time", "location", "quantity", "recipient"]
_QUESTIONS: dict[FieldKind, str] = {
    "date": "Hangi tarih? Gün.ay.yıl biçiminde yazabilirsin.",
    "time": "Saat kaçta? Örneğin 14:30.",
    "location": "Konum neresi?",
    "quantity": "Kaç adet?",
    "recipient": "Alıcı kim? E-posta adresini yazabilirsin.",
}
_DATE = re.compile(r"(?:[0-9]{1,2}\.[0-9]{1,2}\.[0-9]{4}|[0-9]{4}-[0-9]{2}-[0-9]{2})\Z")
_TIME = re.compile(r"(?:[01]?[0-9]|2[0-3]):[0-5][0-9]\Z")
_QUANTITY = re.compile(r"[1-9][0-9]{0,5}(?:\s*adet)?\Z", re.I)
_RECIPIENT = re.compile(r"[A-Za-z0-9][A-Za-z0-9._+\-]{0,62}@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+\Z")
_LOCATION = re.compile(r"[^;\n\r!?]{1,100}\Z")
_LABELS: dict[FieldKind, str] = {
    "date": "tarih", "time": "saat", "location": "konum", "quantity": "miktar", "recipient": "alıcı",
}
_DATED_DRAFT = re.compile(
    r"\b(?:toplantı|etkinlik)\s+davet\w*.*\b(?:tasla[ğk]\w*|metnini)"
    r".{0,80}\b(?:hazırla|oluştur|yaz)\b"
    r"|\btarihli\b.{0,80}\b(?:tasla[ğk]\w*|metnini)\b"
)
_GATHER = re.compile(r"\b(?:toplantı\w*|randevu\w*|etkinlik\w*)\b.*\b(?:planla|ayarla|takvime ekle)\b")
_SEND = re.compile(r"\b(?:gönder|yolla|ilet)\b")
_BUY = re.compile(r"\b(?:satın al|sipariş ver)\b")
_LOCALE = re.compile(r"\b(?:restoran|mekân|yer|salon)\w*\b.*\b(?:ayır|rezervasyon yap)\b")
_EXPLICIT = re.compile(
    r"(?<!\w)(?P<label>tarih|saat|konum|miktar|alıcı)\s*:\s*(?P<value>[^;\n]{1,120})",
    re.I,
)


class ClarificationValue(BaseModel):
    field: FieldKind
    value: str
    source: Literal["directive", "follow_up"]


class ClarificationPrompt(BaseModel):
    goal_id: str
    field: FieldKind
    question: str


@dataclass(frozen=True, slots=True)
class _ReviewPending:
    owner: str
    review: DirectiveReview
    expires: float


def _validated(kind: FieldKind, raw: str) -> str | None:
    raw = raw.strip()
    if kind == "date":
        if not _DATE.fullmatch(raw):
            return None
        try:
            if "-" in raw:
                return date.fromisoformat(raw).isoformat()
            day, month, year = (int(part) for part in raw.split("."))
            return date(year, month, day).isoformat()
        except ValueError:
            return None
    if kind == "time":
        return raw.zfill(5) if _TIME.fullmatch(raw) else None
    if kind == "quantity":
        return raw.split()[0] if _QUANTITY.fullmatch(raw) else None
    if kind == "recipient":
        return raw if len(raw) <= 254 and _RECIPIENT.fullmatch(raw) else None
    return raw if _LOCATION.fullmatch(raw) and any(c.isalpha() for c in raw) else None


def slots_for_clause(text: str) -> tuple[list[FieldKind], list[ClarificationValue]]:
    """Only explicit values in a relevant clause count as evidence for that goal."""
    # Examples or quoted instructions are not reliable parameter evidence.
    text = re.sub(r'"(?:[^"\\]|\\.)*"|“[^”]*”', " ", text)
    folded = text.lower().replace("i\u0307", "i")
    required: list[FieldKind] = []
    if _GATHER.search(folded):
        required.extend(("date", "time"))
    elif _DATED_DRAFT.search(folded):
        required.append("date")
    if _LOCALE.search(folded):
        required.append("location")
    if _BUY.search(folded):
        required.append("quantity")
    if _SEND.search(folded):
        required.append("recipient")
    found: dict[FieldKind, set[str]] = {field: set() for field in required}
    for match in _EXPLICIT.finditer(text):
        for kind in required:
            if match["label"].lower().replace("i\u0307", "i") == _LABELS[kind]:
                value = _validated(kind, match["value"])
                if value is not None:
                    found[kind].add(value)
    # Unlabelled values count only in their own operation clause and only if unique.
    patterns = {
        "date": r"(?<!\d)(?:\d{1,2}\.\d{1,2}\.\d{4}|\d{4}-\d{2}-\d{2})(?!\d)",
        "time": r"(?<!\d)\d{1,2}:\d{2}(?!\d)",
        "quantity": r"(?<!\w)[1-9]\d{0,5}\s+adet\b",
        "recipient": r"[A-Za-z0-9._+\-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+",
    }
    for kind in required:
        pattern = patterns.get(kind)
        if pattern:
            for match in re.finditer(pattern, text):
                value = _validated(kind, match.group())
                if value is not None:
                    found[kind].add(value)
    values = [ClarificationValue(field=field, value=next(iter(found[field])), source="directive")
              for field in required if len(found[field]) == 1]
    return [field for field in required if len(found[field]) != 1], values


def next_prompt(review: DirectiveReview) -> ClarificationPrompt | None:
    for goal in review.goals:
        if goal.missing:
            field = goal.missing[0]
            return ClarificationPrompt(goal_id=goal.id, field=field, question=_QUESTIONS[field])
    return None


class DirectiveClarification:
    """Hold only a reviewed plan, never a tool call, approval, or execution state."""

    def __init__(self) -> None:
        self._states: dict[str, _ReviewPending] = {}
        self._lock = RLock()

    def turn(
        self, owner: str, *, review: DirectiveReview | None = None,
        reply: str = "", token: str | None = None,
    ) -> DirectiveReview | None:
        from aura_core.application.directive_review import DirectiveReview

        with self._lock:
            now = monotonic()
            for key, old in list(self._states.items()):
                if old.expires <= now:
                    del self._states[key]
            if token is not None:
                pending = self._states.get(token)
                if pending is None or pending.owner != owner:
                    return DirectiveReview(goals=[], notice="Bu önizleme artık geçerli değil. İsteğini yeniden yazabilirsin.")
                if reply.strip().casefold().rstrip(".!") in {"iptal", "iptal et", "vazgeç", "vazgeçtim"}:
                    del self._states[token]
                    return DirectiveReview(goals=[], notice="Önizleme kapatıldı; hiçbir işlem başlatılmadı.")
                review = pending.review
                prompt = next_prompt(review)
                value = _validated(prompt.field, reply) if prompt else None
                if prompt is None or value is None:
                    return review.model_copy(update={"prompt": prompt, "continuation": token})
                goals = [
                    goal.model_copy(update={
                        "missing": goal.missing[1:],
                        "values": [*goal.values, ClarificationValue(field=prompt.field, value=value, source="follow_up")],
                    }) if goal.id == prompt.goal_id else goal
                    for goal in review.goals
                ]
                review = review.model_copy(update={"goals": goals})
                del self._states[token]

            if review is None:
                return None
            prompt = next_prompt(review)
            if not prompt:
                return review.model_copy(update={"continuation": None, "prompt": None})
            if len(self._states) >= 256:
                return review.model_copy(update={"notice": "Önizleme dolu; bu alanı daha sonra tekrar dene."})
            fresh = uuid4().hex
            self._states[fresh] = _ReviewPending(owner, review, now + 900)
            return review.model_copy(update={"continuation": fresh, "prompt": prompt})
