"""Stage 1: the desktop's authenticated chat planning request end to end."""
import socket

from fastapi.testclient import TestClient
import pytest

from aura_core.application.api import create_api
from aura_core.application.communication_draft import install_communication_draft_policy
from aura_core.application.meeting_chat import install_meeting_draft_policy
from aura_core.config.runtime import RuntimeConfig
from aura_core.config.kernel import KernelConfig
from aura_core.kernel.permissions import AuthorizationDecision
from aura_core.kernel.runtime import AuraKernel
from aura_core.quantitative_component import decimal_engine

_MESSAGE = "18 ve 24 dakikayı topla, toplantının tarihini sor ve davet taslağı hazırla"
_HEADERS = {"Authorization": "Bearer " + "t" * 40}


@pytest.fixture
def client(monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("The offline draft cannot make network, inference, or MCP calls")

    monkeypatch.setenv("AURA_MODEL", "unused")
    monkeypatch.setenv("AURA_RUNTIME", "mock")
    kernel = AuraKernel(KernelConfig.from_environment())
    kernel.bootstrap()
    install_meeting_draft_policy(kernel, "local_owner")
    install_communication_draft_policy(kernel, "local_owner")
    app = create_api(config=RuntimeConfig(runtime="mock", model="unused"))
    app.state.permission_engine = kernel.permission_engine
    app.state.http_bearer_token = "t" * 40
    app.state.http_principal_id = "local_owner"
    monkeypatch.setattr(socket.socket, "connect", forbidden)
    monkeypatch.setattr(app.state.directive_planner, "plan", forbidden)
    return TestClient(app), app


def test_single_chat_calculates_once_then_drafts_under_permission(client, monkeypatch):
    api, app = client
    calls = []
    calculate = decimal_engine.calculate_decimal

    def counted(left, operation, right):
        calls.append((left, operation, right))
        return calculate(left, operation, right)

    monkeypatch.setattr(decimal_engine, "calculate_decimal", counted)
    first = api.post("/api/tasks/plan", headers=_HEADERS, json={"directive": _MESSAGE})
    assert first.status_code == 200, first.text
    plan = first.json()
    assert plan["steps"] == []
    meeting = plan["meeting"]
    assert meeting["reply"] == "Toplam 42 dakika. Toplantı hangi tarihte?"
    assert meeting["draft"] is None
    assert [g["status"] for g in meeting["goals"]] == ["complete", "waiting", "blocked"]
    assert [_MESSAGE[g["start"]:g["end"]] for g in meeting["goals"]] == [
        "18 ve 24 dakikayı topla", "toplantının tarihini sor", "davet taslağı hazırla",
    ]
    assert len(calls) == 1
    assert not app.state.permission_engine.audit_records()

    body = {"directive": "27 Aralık 2026.", "meeting_continuation": meeting["continuation"]}
    assert api.post("/api/tasks/plan", json=body).status_code == 401
    app.state.http_principal_id = "another_owner"
    assert api.post("/api/tasks/plan", headers=_HEADERS, json=body).json()["meeting"]["draft"] is None
    app.state.http_principal_id = "local_owner"
    ambiguous = api.post("/api/tasks/plan", headers=_HEADERS, json={**body, "directive": "31.02.2027"}).json()
    assert ambiguous["meeting"]["continuation"] == meeting["continuation"]
    assert ambiguous["meeting"]["draft"] is None

    follow = api.post("/api/tasks/plan", headers=_HEADERS, json=body)
    assert follow.status_code == 200, follow.text
    result = follow.json()
    assert result["steps"] == []
    draft = result["meeting"]
    assert "Tarih: 27.12.2026" in draft["draft"]
    assert "Süre: 42 dakika" in draft["draft"]
    assert draft["sent"] is False
    assert [g["status"] for g in draft["goals"]] == ["complete"] * 3
    assert len(calls) == 1
    record, = app.state.permission_engine.audit_records()
    assert record.decision.decision is AuthorizationDecision.ALLOW
    assert record.request.capability_id == "meeting.invitation.draft"
    assert api.post("/api/tasks/plan", headers=_HEADERS, json=body).json()["meeting"]["draft"] is None


def test_revoked_permission_blocks_draft_and_no_fallback_runs(client):
    api, app = client
    first = api.post("/api/tasks/plan", headers=_HEADERS,
        json={"directive": "Lütfen 11 ile 7 dakikayı hesapla; toplantı tarihini sor ve bir davet taslağı oluştur."})
    assert first.status_code == 200, first.text
    assert "18 dakika" in first.json()["meeting"]["reply"]
    token = first.json()["meeting"]["continuation"]
    app.state.permission_engine.revoke_policy("local-chat-meeting-draft")
    last = api.post("/api/tasks/plan", headers=_HEADERS,
        json={"directive": "2026-12-27", "meeting_continuation": token}).json()
    assert last["steps"] == []
    assert last["meeting"]["sent"] is False
    assert last["meeting"]["draft"] is None
    assert "Hesap sonucu korundu" in last["meeting"]["reply"]
    assert last["meeting"]["minutes"] == "18"
    assert [g["status"] for g in last["meeting"]["goals"]] == ["complete", "complete", "failed"]
    record, = app.state.permission_engine.audit_records()
    assert record.decision.decision is AuthorizationDecision.DENY


def test_compound_chat_preserves_four_source_goals_without_executing(client):
    api, app = client
    text = (
        "📋 12 ve 8 dakikayı topla; toplantının saatini sor; "
        "“Gündem ve kararlar” için e-posta taslağı yaz; raporu gönder"
    )
    response = api.post("/api/tasks/plan", headers=_HEADERS, json={"directive": text})
    assert response.status_code == 200, response.text
    plan = response.json()
    assert plan["resource_scope"] == "local-chat-review"
    assert plan["steps"] == []
    assert plan["review"]["authorization_granted"] is False
    goals = plan["review"]["goals"]
    assert [g["kind"] for g in goals] == ["calculation", "clarification", "draft", "external"]
    assert [text[g["start"]:g["end"]] for g in goals] == [
        "📋 12 ve 8 dakikayı topla", "toplantının saatini sor",
        "“Gündem ve kararlar” için e-posta taslağı yaz", "raporu gönder",
    ]
    assert not app.state.permission_engine.audit_records()


def test_compound_chat_keeps_unknown_phrase_and_source_order(client):
    api, _ = client
    text = "  Taslağı hazırla; bağlamı göz önünde bulundur; 1,5 ve 2,5 saati topla  "
    response = api.post("/api/tasks/plan", headers=_HEADERS, json={"directive": text})
    assert response.status_code == 200, response.text
    goals = response.json()["review"]["goals"]
    assert [g["kind"] for g in goals] == ["draft", "review", "calculation"]
    assert [text[g["start"]:g["end"]] for g in goals] == [
        "Taslağı hazırla", "bağlamı göz önünde bulundur", "1,5 ve 2,5 saati topla",
    ]


def test_scope_is_visible_but_never_turns_into_authority(client):
    api, app = client
    text = (
        "Önce rapor taslağını hazırla; sonra onay verirsem Deniz'e gönder; "
        "asla dosyaları silme; raporu göndermekten vazgeçtim"
    )
    response = api.post("/api/tasks/plan", headers=_HEADERS, json={"directive": text})
    assert response.status_code == 200, response.text
    plan = response.json()
    assert plan["steps"] == []
    assert plan["review"]["authorization_granted"] is False
    first, second, third, fourth = plan["review"]["goals"]
    assert first["constraints"] == ["priority"]
    assert second["constraints"] == ["conditional", "priority"]
    assert second["follows"] == first["id"]
    assert third["constraints"] == ["prohibited"]
    assert fourth["constraints"] == ["withdrawn"]
    assert not app.state.permission_engine.audit_records()


def test_single_denial_does_not_fall_through_to_model_selection(client, monkeypatch):
    api, app = client
    monkeypatch.setenv("AURA_ASSISTANT_AUTO_TOOLS_ENABLED", "1")
    response = api.post("/api/tasks/plan", headers=_HEADERS, json={"directive": "Dosyayı gönderme"})
    assert response.status_code == 200, response.text
    assert response.json()["steps"] == []
    assert response.json()["review"]["goals"][0]["constraints"] == ["prohibited"]
    assert not app.state.permission_engine.audit_records()


def test_clarification_only_asks_missing_slot_and_never_grants_action(client):
    api, app = client
    first = api.post("/api/tasks/plan", headers=_HEADERS, json={
        "directive": "27.12.2026 tarihli toplantıyı planla; e-posta taslağı yaz; raporu gönder"
    }).json()["review"]
    assert first["prompt"]["field"] == "time"
    assert first["prompt"]["goal_id"] == first["goals"][0]["id"]
    assert first["goals"][0]["values"] == [
        {"field": "date", "value": "2026-12-27", "source": "directive"}
    ]
    token = first["continuation"]
    body = {"directive": "14:30", "review_continuation": token}
    app.state.http_principal_id = "another_owner"
    wrong = api.post("/api/tasks/plan", headers=_HEADERS, json=body).json()["review"]
    assert wrong["goals"] == []
    app.state.http_principal_id = "local_owner"
    bad = api.post("/api/tasks/plan", headers=_HEADERS,
                   json={**body, "directive": "25:90"}).json()["review"]
    assert bad["continuation"] == token
    assert bad["prompt"]["field"] == "time"
    next_plan = api.post("/api/tasks/plan", headers=_HEADERS, json=body).json()
    assert next_plan["steps"] == []
    second = next_plan["review"]
    assert second["continuation"] != token
    assert second["prompt"]["field"] == "recipient"
    assert second["prompt"]["goal_id"] == second["goals"][2]["id"]
    assert api.post("/api/tasks/plan", headers=_HEADERS, json=body).json()["review"]["goals"] == []
    done = api.post("/api/tasks/plan", headers=_HEADERS, json={
        "directive": "review@example.test", "review_continuation": second["continuation"],
    }).json()["review"]
    assert done["prompt"] is None and done["continuation"] is None
    assert done["authorization_granted"] is False
    assert done["goals"][0]["values"][1]["value"] == "14:30"
    assert done["goals"][2]["values"] == [
        {"field": "recipient", "value": "review@example.test", "source": "follow_up"}
    ]
    assert not app.state.permission_engine.audit_records()


@pytest.mark.parametrize(("directive", "missing"), [
    ("Toplantıyı planla", "date"),
    ("Salonu ayır", "location"),
    ("Kalem satın al", "quantity"),
])
def test_review_targets_only_the_relevant_kind_of_missing_information(client, directive, missing):
    api, _ = client
    result = api.post("/api/tasks/plan", headers=_HEADERS, json={"directive": directive})
    assert result.status_code == 200, result.text
    plan = result.json()
    assert plan["steps"] == []
    assert plan["review"]["prompt"]["field"] == missing


def test_independent_calculation_is_verified_before_waiting_for_other_goal(client, monkeypatch):
    api, _ = client
    calls = []
    actual = decimal_engine.calculate_decimal

    def counted(left, operation, right):
        calls.append(operation)
        return actual(left, operation, right)

    monkeypatch.setattr(decimal_engine, "calculate_decimal", counted)
    first = api.post("/api/tasks/plan", headers=_HEADERS, json={
        "directive": "0,1 ve 0,2 dakikayı topla; toplantıyı planla",
    }).json()["review"]
    calculation = first["goals"][0]["calculation"]
    assert calculation == {
        "value": "0,3", "unit": "dakika", "operands": ["0,1", "0,2"],
        "operation": "+", "source": "aura-decimal", "details": [],
    }
    assert calls == ["+"]
    assert first["prompt"]["field"] == "date"
    follow = api.post("/api/tasks/plan", headers=_HEADERS, json={
        "directive": "27.12.2026", "review_continuation": first["continuation"],
    }).json()["review"]
    assert follow["goals"][0]["calculation"] == calculation
    assert follow["prompt"]["field"] == "time"
    assert calls == ["+"]


@pytest.mark.parametrize(("directive", "expected"), [
    ("2 saati dakikaya dönüştür", "120"),
    ("20 / 4 hesapla", "5"),
    ("20 / 0 hesapla", None),
    ("2 saati kilograma dönüştür", None),
])
def test_only_decimal_result_is_exposed_and_bad_math_fails_closed(client, directive, expected):
    api, _ = client
    response = api.post("/api/tasks/plan", headers=_HEADERS, json={"directive": directive})
    assert response.status_code == 200, response.text
    plan = response.json()
    assert plan["steps"] == []
    result = plan["review"]["goals"][0]["calculation"]
    assert (result["value"] if result else None) == expected


def test_draft_waits_for_date_without_blocking_its_verified_duration(client):
    api, _ = client
    first = api.post("/api/tasks/plan", headers=_HEADERS, json={
        "directive": "20 ve 22 dakikayı topla; bu süreyle toplantı daveti taslağı yaz",
    }).json()["review"]
    calculation, draft = first["goals"]
    assert calculation["calculation"]["value"] == "42"
    assert calculation["missing"] == []
    assert draft["calculation_from"] == calculation["id"]
    assert draft["linked_calculation"] == calculation["calculation"]
    assert draft["missing"] == ["date"]
    assert first["prompt"]["goal_id"] == draft["id"]
    last = api.post("/api/tasks/plan", headers=_HEADERS, json={
        "directive": "28.12.2026", "review_continuation": first["continuation"],
    }).json()["review"]
    assert last["goals"][0]["calculation"] == calculation["calculation"]
    assert last["goals"][1]["linked_calculation"] == calculation["calculation"]
    assert last["goals"][1]["missing"] == []
    assert last["prompt"] is None
    assert last["authorization_granted"] is False


def test_meeting_revisions_change_only_requested_dependencies(client, monkeypatch):
    api, app = client
    calls = []
    actual = decimal_engine.calculate_decimal

    def counted(left, operation, right):
        calls.append(operation)
        return actual(left, operation, right)

    monkeypatch.setattr(decimal_engine, "calculate_decimal", counted)
    first = api.post("/api/tasks/plan", headers=_HEADERS, json={"directive": _MESSAGE}).json()["meeting"]
    done = api.post("/api/tasks/plan", headers=_HEADERS,
                    json={"directive": "27.12.2026", "meeting_continuation": first["continuation"]}).json()["meeting"]

    def revise(revision, field, value):
        result = api.post("/api/assistant/meeting-draft/revise", headers=_HEADERS,
                          json={"revision": revision, "field": field, "value": value})
        assert result.status_code == 200, result.text
        assert result.json()["sent"] is False
        return result.json()

    token = done["editable"]["revision"]
    app.state.http_principal_id = "another_owner"
    assert revise(token, "body", "Yabancı taslak")["editable"] is None
    app.state.http_principal_id = "local_owner"
    body_fix = revise(token, "body", "Gündemi birlikte gözden geçirelim.")
    assert body_fix["editable"]["body"] == "Gündemi birlikte gözden geçirelim."
    assert body_fix["editable"]["minutes"] == "42"
    assert body_fix["editable"]["date"] == "2026-12-27"
    assert revise(token, "date", "28.12.2026")["editable"] is None
    date_fix = revise(body_fix["editable"]["revision"], "date", "28.12.2026")
    assert date_fix["editable"]["date"] == "2026-12-28"
    assert date_fix["editable"]["body"] == body_fix["editable"]["body"]
    assert date_fix["editable"]["minutes"] == "42"
    assert calls == ["+"]
    amounts_fix = revise(date_fix["editable"]["revision"], "amounts", "19 + 26")
    assert amounts_fix["editable"]["minutes"] == "45"
    assert amounts_fix["editable"]["date"] == "2026-12-28"
    assert "Gündemi birlikte" not in amounts_fix["draft"]
    assert calls == ["+", "+"]
    app.state.permission_engine.revoke_policy("local-chat-meeting-draft")
    assert revise(amounts_fix["editable"]["revision"], "date", "29.12.2026")["editable"] is None


def test_correspondence_drafts_are_editable_data_not_delivery(client):
    api, app = client
    email = api.post("/api/tasks/plan", headers=_HEADERS, json={
        "directive": "“Proje takvimi” hakkında e-posta taslağı yaz",
    }).json()
    assert email["steps"] == []
    draft = email["correspondence"]["draft"]
    assert draft["subject"] == "Proje takvimi" and "Proje takvimi" in draft["body"]
    assert draft["channel"] == "email" and draft["sent"] is False
    message = api.post("/api/tasks/plan", headers=_HEADERS, json={
        "directive": "Mesaj taslağı yaz: Yarın için notları hazırladım. Bu metin gönderilmesin.",
    }).json()
    assert message["steps"] == []
    assert message["correspondence"]["draft"] == {
        "channel": "message", "subject": None,
        "body": "Yarın için notları hazırladım. Bu metin gönderilmesin.", "sent": False,
    }
    app.state.permission_engine.revoke_policy("local-chat-communication-draft")
    denied = api.post("/api/tasks/plan", headers=_HEADERS, json={
        "directive": "Mesaj taslağı yaz: Merhaba.",
    }).json()
    assert denied["steps"] == [] and denied["correspondence"]["draft"] is None


def test_mixed_failure_does_not_remove_verified_result_or_waiting_draft(client):
    api, _ = client
    first = api.post("/api/tasks/plan", headers=_HEADERS, json={
        "directive": "18 ve 24 dakikayı topla; 1 / 0 hesapla; bu süreyle toplantı daveti taslağı yaz",
    }).json()["review"]
    valid, failed, waiting = first["goals"]
    assert valid["calculation"]["value"] == "42"
    assert failed["calculation"] is None
    assert waiting["missing"] == ["date"]
    assert waiting["linked_calculation"] == valid["calculation"]
    assert first["prompt"]["goal_id"] == waiting["id"]
    last = api.post("/api/tasks/plan", headers=_HEADERS, json={
        "directive": "28 Aralık 2026.",
        "review_continuation": first["continuation"],
    }).json()["review"]
    assert last["goals"][0]["calculation"] == valid["calculation"]
    assert last["goals"][1]["calculation"] is None
    assert [v["value"] for v in last["goals"][2]["values"]] == ["2026-12-28"]
