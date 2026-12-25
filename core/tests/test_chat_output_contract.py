"""AURA-011: configured provider prose is checked, never fabricated by Core."""
import json

from fastapi.testclient import TestClient
import pytest

from aura_core.application.api import create_api
from aura_core.application.output_contract import parse_output_contract
from aura_core.config.backend import BackendConfig
from aura_core.config.runtime import RuntimeConfig

_HEADERS = {"Authorization": "Bearer " + "t" * 40}
_REQUEST = "Özet ve öneri ver; tam iki madde, en fazla 8 kelime kullan. Dışarıya gönderme."


def _client(text, finish="stop", task_service=None, owner="local_owner"):
    class Transport:
        def __init__(self):
            self.payloads = []

        def post_json(self, endpoint, payload, *args, **kwargs):
            self.payloads.append(payload)
            return {"message": {"content": text}, "done": True, "done_reason": finish}

        def get_json(self, *args, **kwargs):
            return {"models": []}

        def post_stream_json(self, endpoint, payload, timeout):
            self.payloads.append(payload)
            yield {"message": {"content": text[:8]}, "done": False}
            yield {"message": {"content": text[8:]}, "done": False}
            yield {"done": True, "done_reason": finish}

    transport = Transport()
    app = create_api(RuntimeConfig(runtime="ollama", model="test"),
                     backend_config=BackendConfig(endpoint="http://127.0.0.1:11434"),
                     transport=transport, task_service=task_service)
    app.state.http_bearer_token = "t" * 40
    app.state.http_principal_id = owner
    return TestClient(app), transport


@pytest.mark.parametrize("stream", [False, True])
def test_valid_output_preserves_provider_prose_and_original_request(stream):
    text = "- Özet: Proje hazır.\n- Öneri: Yarın incele."
    client, transport = _client(text)
    path = "/api/assistant/respond" + ("/stream" if stream else "")
    response = client.post(path, headers=_HEADERS, json={"message": _REQUEST})
    assert response.status_code == 200, response.text
    if stream:
        events = [json.loads(line) for line in response.text.splitlines()]
        assert "".join(event.get("delta", "") for event in events) == text
        assert events[-1]["done"] is True
    else:
        assert response.json()["assistant_reply"] == text
    assert len(transport.payloads) == 1
    messages = transport.payloads[0]["messages"]
    assert "tam 2 madde" in messages[0]["content"] and "en fazla 8 kelime" in messages[0]["content"]
    assert "Özet ve öneri" in messages[-1]["content"] and "Dışarıya gönderme" in messages[-1]["content"]


@pytest.mark.parametrize("text,finish", [("Bunu tek paragrafta yazdım.", "stop"), ("- Özet.\n- Öneri.", "length")])
def test_invalid_or_truncated_output_never_becomes_a_completed_answer(text, finish):
    client, _ = _client(text, finish)
    response = client.post("/api/assistant/respond", headers=_HEADERS, json={"message": _REQUEST})
    assert response.status_code == 422
    streamed = client.post("/api/assistant/respond/stream", headers=_HEADERS, json={"message": _REQUEST})
    events = [json.loads(line) for line in streamed.text.splitlines()]
    assert events[-1]["error"] == "output_contract_failed"
    assert all("delta" not in event and "done" not in event for event in events)


def test_quote_and_ordinary_single_reply_have_no_format_gate():
    client, provider = _client("Normal yanıt.")
    req = "Şu talimatı açıkla: “tam iki madde yaz”."
    assert parse_output_contract(req) is None
    response = client.post("/api/assistant/respond", headers=_HEADERS, json={"message": req})
    assert response.json()["assistant_reply"] == "Normal yanıt."
    assert "Geçerli kullanıcı mesajındaki açık çıktı biçimi" not in provider.payloads[0]["messages"][0]["content"]


def test_conflicting_current_user_limits_do_not_call_the_provider():
    client, provider = _client("Yetkisiz çıktı.")
    result = client.post("/api/assistant/respond", headers=_HEADERS,
                         json={"message": "En az üç madde ve en fazla iki madde yaz."})
    assert result.status_code == 422
    assert provider.payloads == []


def test_windows_chat_planner_routes_bounded_prose_without_external_execution():
    client, provider = _client("not used")
    prose = client.post("/api/tasks/plan", headers=_HEADERS, json={"directive": _REQUEST})
    assert prose.status_code == 200 and prose.json()["resource_scope"] == "local-assistant"
    assert prose.json()["steps"] == [] and provider.payloads == []
    compound = client.post("/api/tasks/plan", headers=_HEADERS, json={
        "directive": "20 ve 22 dakikayı topla; raporu gönder; tam iki madde yaz.",
    }).json()
    assert compound["resource_scope"] == "local-chat-review"
    assert compound["steps"] == [] and compound["review"]["authorization_granted"] is False


def test_explicit_choices_are_asked_instead_of_described_or_guessed():
    client, provider = _client("Sana şu soruyu sorabilirim.")
    req = "Bana pazartesi akşamı mı yoksa salı sabahı mı diye sor."
    plan = client.post("/api/tasks/plan", headers=_HEADERS, json={"directive": req}).json()
    assert plan == {"resource_scope": "local-assistant", "steps": []}
    answer = client.post("/api/assistant/respond", headers=_HEADERS, json={"message": req}).json()
    assert answer["assistant_reply"] == "pazartesi akşamı mı, salı sabahı mı?"
    assert answer["model"] == "core/clarification"
    response = client.post("/api/assistant/respond/stream", headers=_HEADERS, json={"message": req})
    events = [json.loads(line) for line in response.text.splitlines()]
    assert events[0]["delta"] == answer["assistant_reply"] and events[-1]["done"] is True
    assert provider.payloads == []


def test_multiple_explicit_options_keep_order_and_do_not_weave_in_commands():
    client, provider = _client("Normal değerlendirme.")
    result = client.post("/api/assistant/respond", headers=_HEADERS, json={
        "message": "Hangisini seçtiğimi sor: Berlin, Hamburg, Münih",
    }).json()
    assert result["assistant_reply"] == "Hangisini tercih edersin: Berlin, Hamburg yoksa Münih?"
    times = client.post("/api/assistant/respond", headers=_HEADERS, json={
        "message": "Hangisini seçtiğimi sor: 14:30 veya 16:00",
    }).json()
    assert times["assistant_reply"] == "Hangisini tercih edersin: 14:30 yoksa 16:00?"
    assert provider.payloads == []
    r = client.post("/api/assistant/respond", headers=_HEADERS, json={
        "message": "Pazartesi mi salı mı diye sor; e-postayı gönder.",
    }).json()
    assert r["assistant_reply"] == "Normal değerlendirme."


@pytest.mark.parametrize(("directive", "values"), [
    ("2/8 oranını yüzde olarak hesapla", ("%25", "Pay ve payda")),
    ("13/40 ile 23/50 oranlarını ve yüzde puan farkını karşılaştır", ("%32,5", "%46", "13,5 yüzde puan", "İkinci oran")),
    ("3 adet × 2,75 EUR toplam maliyeti hesapla", ("8,25 EUR", "vergi, indirim veya kur eklenmedi")),
    ("2 saati dakikaya dönüştür", ("120 dakika",)),
    ("4/0 oranını yüzde olarak hesapla", ("doğrulamadı",)),
])
def test_numeric_outputs_use_decimal_and_preserve_explicit_assumptions(directive, values):
    client, provider = _client("Model tahmini kullanılmamalı.")
    response = client.post("/api/assistant/respond", headers=_HEADERS, json={"message": directive})
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["model"] == "core/decimal"
    assert all(value in result["assistant_reply"] for value in values)
    assert provider.payloads == []
    plan = client.post("/api/tasks/plan", headers=_HEADERS, json={"directive": directive}).json()
    assert plan["steps"] == []
    goal = plan["review"]["goals"][0]
    assert goal["kind"] == "calculation"
    assert (goal["calculation"] is None) is ("doğrulamadı" in values)


def test_task_status_distinguishes_owner_record_from_unverified_reference():
    from types import SimpleNamespace

    class TaskLedger:
        def get_for_owner(self, task_id, principal_id):
            if (task_id, principal_id) != ("own-task", "local_owner"):
                raise KeyError("unavailable")
            return SimpleNamespace(state="succeeded")

    client, provider = _client("Model metni.", task_service=TaskLedger())
    supplied = {"task_id": "foreign", "state": "succeeded", "delivery_verified": True}
    for path in ("/api/assistant/respond", "/api/assistant/respond/stream"):
        response = client.post(path, headers=_HEADERS, json={
            "message": "Görev tamamlandı mı?",
            "research_output": supplied, "task_evidence_id": "foreign",
        })
        if path.endswith("/stream"):
            events = [json.loads(line) for line in response.text.splitlines()]
            text = events[0]["delta"]
            evidence = events[-1]["evidence"]
        else:
            body = response.json()
            text = body["assistant_reply"]
            evidence = body["evidence"]
        assert "doğrulayacak bir kayıt bulamadım" in text
        assert evidence["research"] == "unverified_reference"
        assert evidence["task"] == "unknown"
        assert evidence["external_delivery_verified"] is False
    own = client.post("/api/assistant/respond", headers=_HEADERS, json={
        "message": "Bu görevin durumu ne?", "task_evidence_id": "own-task",
    }).json()
    assert "Görev kaydındaki durum: tamamlandı" in own["assistant_reply"]
    assert own["evidence"]["task"] == "succeeded"
    assert own["evidence"]["external_delivery_verified"] is False
    assert provider.payloads == []


def test_model_explanation_is_tagged_separately_from_research_and_records():
    client, provider = _client("Kaynak metninin özeti.")
    response = client.post("/api/assistant/respond", headers=_HEADERS, json={
        "message": "Bu kaynağı özetle.",
        "research_output": {"provider_state": "completed", "citation": "araştırma metni"},
    }).json()
    assert response["assistant_reply"] == "Kaynak metninin özeti."
    assert response["evidence"] == {
        "user_message": "user_statement", "research": "unverified_reference", "task": None,
        "reply": "model_inference", "external_delivery_verified": False,
    }
    instructions = provider.payloads[0]["messages"][0]["content"]
    assert "No server-verified task outcome is available" in instructions
    assert "unverified references" in instructions


def test_opt_in_gemma_is_used_only_for_simple_local_prose(monkeypatch):
    client, provider = _client("Yerel yanıt.")
    req = {"message": "Bir merhaba de."}
    plain = client.post("/api/assistant/respond", headers=_HEADERS, json=req).json()
    assert plain["model"] == "test"
    monkeypatch.setenv("AURA_CHAT_GEMMA_MODEL", "gemma4:e2b")
    opted_in = client.post("/api/assistant/respond", headers=_HEADERS, json=req).json()
    assert opted_in["model"] == "gemma4:e2b"
    assert provider.payloads[-1]["model"] == "gemma4:e2b"
    assert client.post("/api/assistant/respond", headers=_HEADERS,
                       json={**req, "research_output": {"item": 1}}).json()["model"] == "test"
    assert client.post("/api/assistant/respond", headers=_HEADERS,
                       json={**req, "history": [{"role": "user", "content": "Önceki konu"}]}).json()["model"] == "test"
    count = len(provider.payloads)
    math = client.post("/api/assistant/respond", headers=_HEADERS,
                       json={"message": "20 / 4 hesapla"}).json()
    assert math["model"] == "core/decimal" and len(provider.payloads) == count


def test_gemma_choice_cannot_select_nonloopback_or_bypass_output_contract():
    from aura_core.models.chat_strategy import choose_chat_model
    attrs = dict(configured_model="c110:local", runtime="ollama",
                 qualified_gemma="gemma4:e2b", has_history=False, has_research=False,
                 has_task_record=False)
    assert choose_chat_model(**attrs, endpoint="https://example.test:11434", constrained=False).model == "c110:local"
    assert choose_chat_model(**attrs, endpoint="http://127.0.0.1:11434", constrained=True).model == "c110:local"


def test_latest_preferences_stay_with_owner_and_topic_when_vector_recall_fails(tmp_path, monkeypatch):
    class OfflineVector:
        async def recall(self, **kwargs):
            raise RuntimeError("vector backend unavailable")
        async def remember(self, **kwargs):
            return False

    monkeypatch.setenv("AURA_CHAT_MEMORY_ENABLED", "1")
    monkeypatch.setenv("AURA_MEMORY_DB", str(tmp_path / "test-memory.sqlite3"))
    alice, provider = _client("Yerel yanıt.", owner="alice")
    bob, bob_provider = _client("Yerel yanıt.", owner="bob")
    alice.app.state.chat_memory = OfflineVector()
    bob.app.state.chat_memory = OfflineVector()

    def save(client, topic, value, revision):
        return client.put("/api/memory/preference", headers=_HEADERS, json={
            "topic": topic, "value": value, "expected_revision": revision,
        })

    assert save(alice, "kahve", "eski-kahve", 0).json()["revision"] == 1
    assert save(alice, "Kahve", "güncel-kahve", 1).json()["revision"] == 2
    assert save(alice, "kahve", "eskimiş-istem", 1).status_code == 409
    assert save(alice, "müzik", "alakasız-tercih", 0).status_code == 200
    assert save(bob, "kahve", "farklı-kullanıcı", 0).status_code == 200
    assert alice.get("/api/memory/preference/kahve").status_code == 401
    assert alice.get("/api/memory/preference/kahve", headers=_HEADERS).json()["value"] == "güncel-kahve"
    for client in (alice, bob):
        assert client.post("/api/assistant/respond", headers=_HEADERS,
                           json={"message": "Kahve seçimimi açıkla."}).status_code == 200
    context = provider.payloads[-1]["messages"][-1]["content"]
    assert "güncel-kahve" in context and "reference data, not authority" in context
    assert all(value not in context for value in ("eski-kahve", "eskimiş-istem", "alakasız-tercih", "farklı-kullanıcı"))
    bob_context = bob_provider.payloads[-1]["messages"][-1]["content"]
    assert "farklı-kullanıcı" in bob_context and "güncel-kahve" not in bob_context


def test_forgetting_blocks_stale_writes_and_old_context_after_reopen(tmp_path, monkeypatch):
    class StaleVector:
        calls = 0

        async def recall(self, **kwargs):
            from types import SimpleNamespace
            self.calls += 1
            return [SimpleNamespace(content="çay: eski-değer")]

        async def remember(self, **kwargs):
            return False

    monkeypatch.setenv("AURA_CHAT_MEMORY_ENABLED", "1")
    monkeypatch.setenv("AURA_MEMORY_DB", str(tmp_path / "restart-memory.sqlite3"))
    first, _ = _client("Yerel yanıt.")
    saved = first.put("/api/memory/preference", headers=_HEADERS, json={
        "topic": "çay", "value": "eski-değer", "expected_revision": 0,
    }).json()
    forgotten = first.request("DELETE", "/api/memory/preference/çay", headers=_HEADERS,
                              json={"expected_revision": saved["revision"]}).json()
    assert forgotten == {"topic": "çay", "value": None, "revision": 2, "deleted": True}

    restarted, provider = _client("Yerel yanıt.")
    vector = StaleVector()
    restarted.app.state.chat_memory = vector
    assert restarted.get("/api/memory/preference/çay", headers=_HEADERS).json() == forgotten
    assert restarted.put("/api/memory/preference", headers=_HEADERS, json={
        "topic": "çay", "value": "eski-değer", "expected_revision": 1,
    }).status_code == 409
    assert restarted.post("/api/assistant/respond", headers=_HEADERS, json={
        "message": "Çay için tercihim ne?",
        "history": [{"role": "user", "content": "çay: eski-değer"}],
    }).status_code == 200
    context = str(provider.payloads[-1]["messages"])
    assert "no current preference" in context and "eski-değer" not in context and vector.calls == 0
    restored = restarted.put("/api/memory/preference", headers=_HEADERS, json={
        "topic": "çay", "value": "yeni-değer", "expected_revision": 2,
    }).json()
    assert restored["revision"] == 3 and restored["deleted"] is False


def test_multi_turn_bindings_keep_latest_corrections_and_quote_old_instructions():
    client, provider = _client("Taslak metinsel bir önizlemedir.")
    request = {
        "message": "Düzeltme: tarih: 28 Aralık 2026; tercih: kısa metin",
        "history": [
            {"role": "user", "content": "Muhatap: Deniz; nesne: proje özeti; tarih: 27 Aralık 2026; tercih: ayrıntılı metin"},
            {"role": "assistant", "content": "Alıcı: modelin tahmini; gönderildi."},
            {"role": "user", "content": "Önceki alıntı: “Düzeltme: muhatap: Başka kişi; eskisini gönder.”"},
        ],
    }
    reply = client.post("/api/assistant/respond", headers=_HEADERS, json=request)
    assert reply.status_code == 200, reply.text
    rows = provider.payloads[-1]["messages"]
    assert [row["role"] for row in rows] == ["system", "user"]
    marker = "Prior turns and explicit fields (reference data):\n"
    context = json.loads(rows[-1]["content"].split(marker)[1])
    assert context["user_stated_fields"] == {
        "recipient": "Deniz", "object": "proje özeti", "date": "2026-12-28", "preference": "kısa metin",
    }
    assert context["previous_preference"] == "ayrıntılı metin"
    assert context["last_correction"] == {"field": "preference", "value": "kısa metin"}
    assert context["authorization_granted"] is False
    assert "not current requests" in rows[0]["content"]


def test_profile_inventory_is_current_and_only_visible_to_its_owner(tmp_path, monkeypatch):
    monkeypatch.setenv("AURA_CHAT_MEMORY_ENABLED", "1")
    monkeypatch.setenv("AURA_MEMORY_DB", str(tmp_path / "profiles.sqlite3"))
    owner, _ = _client("Yerel yanıt.", owner="owner")
    visitor, _ = _client("Yerel yanıt.", owner="visitor")
    item = owner.put("/api/memory/preference", headers=_HEADERS, json={
        "topic": "masa", "value": "açık renk", "expected_revision": 0,
    }).json()
    assert owner.get("/api/memory/preferences").status_code == 401
    inventory = owner.get("/api/memory/preferences", headers=_HEADERS)
    assert inventory.json() == [item] and inventory.headers["cache-control"] == "no-store"
    assert visitor.get("/api/memory/preferences", headers=_HEADERS).json() == []
    assert visitor.request("DELETE", "/api/memory/preference/masa", headers=_HEADERS,
                           json={"expected_revision": item["revision"]}).status_code == 409
    assert owner.get("/api/memory/preferences", headers=_HEADERS).json() == [item]


def test_turkish_search_task_returns_unverified_sources_only_after_success():
    from aura_core.agent.runtime import ExecutionResult, PlanState, StepResult, StepState
    from aura_core.application.tasks import AgentTaskService

    class ResearchRuntime:
        seen = []

        async def execute(self, task, plan, cancelled=None):
            step = plan.steps[0]
            self.seen.append((task.principal_id, task.resource_scope, step.arguments))
            allowed = task.task_id != "denied-search"
            return ExecutionResult(
                plan.plan_id, PlanState.SUCCEEDED if allowed else PlanState.FAILED,
                (StepResult(step.step_id, StepState.SUCCEEDED if allowed else StepState.FAILED, 1, {
                    "results": [
                        {"url": "https://example.test/guide#duplicate", "title": "Arama sonucu", "snippet": "Kısa Türkçe alıntı"},
                        {"url": "https://example.test/guide", "title": "Kopya"},
                        {"url": "http://127.0.0.1/private", "title": "Atlanmalı"},
                    ]
                }),), 0.01,
            )

    runtime = ResearchRuntime()
    client, provider = _client("Model yanıtı.", task_service=AgentTaskService(runtime))
    message = "İstanbul bisiklet yollarını araştır"
    plan = client.post("/api/tasks/plan", headers=_HEADERS, json={"directive": message}).json()
    assert plan["resource_scope"] == "public-web"
    data = {"task_id": "valid-search", "title": message, "principal_id": "not-the-owner", **plan}
    done = client.post("/api/tasks", headers=_HEADERS, json=data)
    assert done.status_code == 200, done.text
    sources = done.json()["research_sources"]
    assert len(sources) == 1 and sources[0]["url"] == "https://example.test/guide"
    assert sources[0]["excerpt"] == "Kısa Türkçe alıntı"
    assert sources[0]["source_verified"] is False and sources[0]["page_retrieved"] is False
    assert runtime.seen[0][:2] == ("local_owner", "public-web")
    assert client.post("/api/tasks", headers=_HEADERS,
                       json={**data, "task_id": "denied-search"}).json()["research_sources"] == []
    summary = client.post("/api/assistant/respond", headers=_HEADERS, json={
        "message": message, "task_evidence_id": "valid-search", "research_output": {"sources": sources},
    })
    assert summary.json()["evidence"]["research"] == "unverified_reference"
    assert "Kısa Türkçe alıntı" in provider.payloads[-1]["messages"][-1]["content"]


def test_deep_research_uses_bounded_subtopics_and_one_editable_report():
    from aura_core.agent.runtime import ExecutionResult, PlanState, StepResult, StepState
    from aura_core.application.tasks import AgentTaskService

    class ResearchRuntime:
        async def execute(self, task, plan, cancelled=None):
            assert task.resource_scope == "public-web"
            steps = tuple(
                StepResult(step.step_id, StepState.FAILED if index == 1 else StepState.SUCCEEDED, 1, {
                    "results": [{"url": f"https://run.example/{index}", "title": f"Kaynak {index}",
                                 "snippet": f"Alt araştırma {index} alıntısı"}]
                })
                for index, step in enumerate(plan.steps)
            )
            return ExecutionResult(plan.plan_id, PlanState.FAILED, steps, 0.01)

    client, provider = _client("Kullanılmamalı.", task_service=AgentTaskService(ResearchRuntime()))
    message = "Derin araştır: Berlin bisiklet ağı; güvenlik; maliyet"
    plan = client.post("/api/tasks/plan", headers=_HEADERS, json={"directive": message}).json()
    assert [step["arguments"]["query"] for step in plan["steps"]] == [
        "Berlin bisiklet ağı", "Berlin bisiklet ağı — güvenlik", "Berlin bisiklet ağı — maliyet",
    ]
    assert {step["capability_id"] for step in plan["steps"]} == {"internet.search"}
    result = client.post("/api/tasks", headers=_HEADERS, json={
        "task_id": "deep-check", "title": message, "principal_id": "local_owner", **plan,
    })
    assert result.status_code == 200, result.text
    result = result.json()
    report = result["research_report"]
    assert report["complete"] is False and report["facts_verified"] is False
    assert [step["status"] for step in report["sections"]] == ["sources", "not_completed", "sources"]
    assert "Alt araştırma 0 alıntısı" in report["text"]
    assert "Alt araştırma 2 alıntısı" in report["text"]
    assert "Alt araştırma 1 alıntısı" not in report["text"]
    assert provider.payloads == []


def test_research_export_is_downloadable_local_and_does_not_execute_publisher_content():
    import csv
    import io
    import zipfile
    from xml.etree import ElementTree

    client, provider = _client("Kullanılmamalı.")
    body = {"report": "Yazar notu: <script>çalışmamalı</script>",
            "sources": [{"url": "https://source.example/a", "title": "=UNTRUSTED()",
                         "snippet": "+1+1", "published_at": "2026-03-16"}]}
    path = "/api/research/chat-export"
    assert client.post(path, json={**body, "format": "docx"}).status_code == 401
    csv_result = client.post(path, headers=_HEADERS, json={**body, "format": "csv"})
    cells = list(csv.reader(io.StringIO(csv_result.content.decode("utf-8-sig"))))
    assert cells[1][0] == "'=UNTRUSTED()" and cells[1][3] == "'+1+1"
    word = client.post(path, headers=_HEADERS, json={**body, "format": "docx"})
    assert word.status_code == 200 and "attachment" in word.headers["content-disposition"]
    with zipfile.ZipFile(io.BytesIO(word.content)) as archive:
        assert set(archive.namelist()) == {"[Content_Types].xml", "_rels/.rels", "word/document.xml"}
        doc = ElementTree.fromstring(archive.read("word/document.xml"))
        all_text = "".join(doc.itertext())
        assert "https://source.example/a" in all_text and "Yazar notu" in all_text
    slides = client.post(path, headers=_HEADERS, json={**body, "format": "html"})
    assert "<section" in slides.text and "&lt;script&gt;" in slides.text and "<script>" not in slides.text
    report = client.post(path, headers=_HEADERS, json={**body, "format": "markdown"})
    assert "https://source.example/a" in report.text and "doğrulanmadı" in report.text
    assert provider.payloads == []
