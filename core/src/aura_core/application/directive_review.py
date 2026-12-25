"""Recognize independent goals for a source-bound, non-executable chat preview."""
from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, Field

from aura_core.application.directive_clarification import (
    ClarificationPrompt, ClarificationValue, FieldKind, slots_for_clause,
)
from aura_core.application.directive_decimal import VerifiedCalculation, calculation_clause, verify_calculation
from aura_core.application.goal_planning import GoalStep, plan_goal_steps

_DURATION_REFERENCE = re.compile(
    r"\b(?:bu süreyle|bu süre(?:yi)? kullanarak|hesaplanan süreyle|çıkan süreyle)\b",
    re.IGNORECASE,
)
_DURATION_UNITS = frozenset({"dakika", "saat", "saniye"})

GoalKind = Literal["calculation", "draft", "clarification", "external", "review"]
_SEPARATORS = re.compile(r",(?=\s)|[;\n]+|\b(?:ardından|sonra|ayrıca|ve)\b", re.IGNORECASE)
_DRAFT = re.compile(r"\b(?:tasla[ğk]\w*|metnini)\b[^;\n]{0,80}\b(?:hazırla|oluştur|yaz)\w*\b")
_CLARIFY = re.compile(r"\b(?:sor|netleştir|teyit et)(?:un|er misin|abilir misin)?\b")
_EXTERNAL = re.compile(
    r"\b(?:gönder\w*|paylaş\w*|yolla\w*|sil\w*|yükle\w*|indir\w*|yayımla\w*|"
    r"rezervasyon yap\w*|satın al\w*|araştır\w*|(?:takvime|listeye) ekle\w*)\b"
)
_CALCULATE = re.compile(
    r"\b(?:topla\w*|hesapla\w*|çıkar\w*|böl\w*|çarp\w*|dönüştür\w*|çevir\w*)\b"
)
_WORDS = re.compile(r"\S")
ScopeKind = Literal["prohibited", "conditional", "priority", "withdrawn"]
_WITHDRAWAL = re.compile(r"\b(?:vazgeç(?:tim|tik)?|iptal et(?:tim)?|geri al(?:dım)?|artık istemiyorum)\b")
_NEGATION = re.compile(
    r"\b(?:gönderme(?:yin)?|paylaşma(?:yın)?|yollama|silme(?:yin)?|yükleme|indirme|"
    r"araştırma|yayımlama|hazırlama|oluşturma|hesaplama|toplama|yazma|ekleme|çıkarma|"
    r"satın alma|yapma|istemiyorum)(?=\s*[.!?]*\s*$)|\b(?:asla|sakın)\b"
)
_CONDITION = re.compile(
    r"\b(?:eğer|(?:verir|ister|yetkilendirir|belirtir)(?:sem|sen|se|sek)|"
    r"(?:olur|var|yok|gelir|yeterli)(?:sa|se)|(?:izin|onay)\s+(?:varsa|gelince))\b"
)
_PRIORITY = re.compile(r"\b(?:ilk önce|önce|öncelikle|ilk olarak|en son|son olarak)\b")
_ORDER_CONNECTOR = re.compile(r"\b(?:ardından|sonra)\b", re.IGNORECASE)
_QUOTED = re.compile(r'"(?:[^"\\]|\\.)*"|“[^”]*”')



class DirectiveGoal(BaseModel):
    id: str
    kind: GoalKind
    start: int
    end: int
    constraints: list[ScopeKind]
    follows: str | None = None
    missing: list[FieldKind] = Field(default_factory=list)
    values: list[ClarificationValue] = Field(default_factory=list)
    calculation: VerifiedCalculation | None = None
    calculation_from: str | None = None
    linked_calculation: VerifiedCalculation | None = None
    duration_unresolved: bool = False


class DirectiveReview(BaseModel):
    goals: list[DirectiveGoal]
    authorization_granted: Literal[False] = False
    continuation: str | None = None
    prompt: ClarificationPrompt | None = None
    notice: str | None = None


def _kind(raw: str) -> GoalKind:
    text = raw.lower().replace("i\u0307", "i")
    if _EXTERNAL.search(text):
        return "external"
    if _DRAFT.search(text):
        return "draft"
    if _CLARIFY.search(text):
        return "clarification"
    if calculation_clause(raw) or (_CALCULATE.search(text) and any(ch.isdecimal() for ch in text)):
        return "calculation"
    return "review"


def _constraints(raw: str) -> list[ScopeKind]:
    text = _QUOTED.sub(" ", raw).lower().replace("i\u0307", "i")
    constraints: list[ScopeKind] = []
    for pattern, kind in (
        (_WITHDRAWAL, "withdrawn"), (_NEGATION, "prohibited"),
        (_CONDITION, "conditional"), (_PRIORITY, "priority"),
    ):
        if pattern.search(text):
            constraints.append(kind)
    return constraints


def _segments(text: str) -> list[tuple[int, int]]:
    """Only treat delimiters outside quotes and brackets as possible boundaries."""
    endings = {match.start(): match.end() for match in _SEPARATORS.finditer(text)}
    closing: list[str] = []
    delimiters = {'"': '"', "“": "”", "(": ")", "[": "]", "{": "}"}
    result = []
    start = i = 0
    while i < len(text):
        char = text[i]
        if closing and char == closing[-1]:
            closing.pop()
        elif closing and closing[-1] in ('"', "”"):
            if char == "\\":
                i += 1
        elif char in delimiters:
            closing.append(delimiters[char])
        elif not closing and i in endings:
            result.append((start, i))
            start = i = endings[i]
            continue
        i += 1
    result.append((start, len(text)))
    return result


def review_compound_directive(text: str) -> DirectiveReview | None:
    """Preserve source order and uncertain fragments; authorize or execute nothing."""
    spans: list[tuple[int, int, GoalKind]] = []
    for start, end in _segments(text):
        original = text[start:end]
        if not _WORDS.search(original):
            continue
        start += len(original) - len(original.lstrip())
        end = start + len(text[start:end].rstrip())
        kind = _kind(text[start:end])
        if spans and kind in {"calculation", "review"}:
            previous_start, previous_end, previous_kind = spans[-1]
            # Do not mistake “12 ve 8 dakikayı topla” for two goals.
            if (previous_kind == "review"
                    and re.fullmatch(r"\s*ve\s*", text[previous_end:start], re.IGNORECASE)
                    and calculation_clause(text[previous_start:end])):
                spans.pop()
                start = previous_start
                kind = "calculation"
        spans.append((start, end, kind))
    prepared = []
    for start, end, kind in spans:
        clause = text[start:end]
        constraints = _constraints(clause)
        blocked = bool(set(constraints) & {"prohibited", "withdrawn", "conditional"})
        missing, values = ([], []) if blocked else slots_for_clause(clause)
        calculation = verify_calculation(clause) if kind == "calculation" and not blocked else None
        if kind == "review" and (missing or values):
            kind = "external"
        prepared.append((start, end, kind, constraints, missing, values, calculation))
    if (sum(kind != "review" for _, _, kind, _, _, _, _ in prepared) < 2
            and not any(missing or (kind == "calculation" and calculation_clause(text[start:end]))
                        for start, end, kind, _, missing, _, _ in prepared)
            and not any(
                scope in {"prohibited", "withdrawn"} or (kind != "review" and scope == "conditional")
                for _, _, kind, constraints, _, _, _ in prepared for scope in constraints
            )):
        return None
    if len(prepared) > 40:
        # Keep the entire request visible rather than silently dropping goals.
        return DirectiveReview(goals=[DirectiveGoal(
            id="goal-01", kind="review", start=0, end=len(text), constraints=_constraints(text),
        )])

    goals: list[DirectiveGoal] = []
    for index, (start, end, kind, constraints, missing, values, calculation) in enumerate(prepared, 1):
        previous = goals[-1] if goals else None
        follows = (previous.id if previous is not None
                   and _ORDER_CONNECTOR.search(text[previous.end:start]) else None)
        if follows and "priority" not in constraints:
            constraints.append("priority")
        linked = None
        needs_duration = kind == "draft" and bool(_DURATION_REFERENCE.search(text[start:end]))
        if needs_duration:
            candidates = [goal for goal in goals
                          if goal.calculation is not None and goal.calculation.unit in _DURATION_UNITS]
            if len(candidates) == 1:
                linked = candidates[0]
        goals.append(DirectiveGoal(
            id=f"goal-{index:02d}", kind=kind, start=start, end=end,
            constraints=constraints, follows=follows, missing=missing, values=values,
            calculation=calculation, calculation_from=linked.id if linked else None,
            linked_calculation=linked.calculation if linked else None,
            duration_unresolved=needs_duration and linked is None,
        ))
    steps = tuple(GoalStep(g.id, g.kind, dependencies=tuple(dict.fromkeys(
        goal_id for goal_id in (g.follows, g.calculation_from) if goal_id is not None
    ))) for g in goals)
    projection = plan_goal_steps(steps, principal_id="chat", goal_id="intent-review")
    # Dependencies are planning data only; the display remains in exact source order.
    if len(projection.ordered_step_ids) != len(goals):
        raise RuntimeError("Compound preview lost a goal")
    return DirectiveReview(goals=goals)
