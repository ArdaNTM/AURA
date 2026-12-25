import json
import threading
import time

from fastapi.testclient import TestClient

from aura_core.application.api import create_api
from aura_core.config.backend import BackendConfig
from aura_core.config.chat_budget import ChatBudget
from aura_core.config.runtime import RuntimeConfig

TOKEN = {"Authorization": "Bearer " + "A" * 43}
PATH = "/api/assistant/respond"


class Provider:
    def __init__(self, *, slow=False, finish="stop"):
        self.calls = []
        self.slow = slow
        self.finish = finish
        self.closed = threading.Event()

    def post_json(self, endpoint, payload, *args, **kwargs):
        self.calls.append(payload)
        if self.slow:
            time.sleep(0.25)
        return {"message": {"content": "Tam yanıt."}, "done": True, "done_reason": self.finish}

    def post_stream_json(self, endpoint, payload, *args, **kwargs):
        self.calls.append(payload)
        try:
            yield {"message": {"content": "Birinci parça."}, "done": False}
            if self.slow:
                time.sleep(0.25)
            yield {"done": True, "done_reason": self.finish}
        finally:
            self.closed.set()


def app_client(provider):
    app = create_api(RuntimeConfig(runtime="ollama", model="test"),
                     backend_config=BackendConfig(endpoint="http://127.0.0.1:11435"), transport=provider)
    app.state.http_bearer_token = "A" * 43
    app.state.http_principal_id = "local_owner"
    return TestClient(app)


def test_device_budget_retains_local_model_and_rejects_context_instead_of_truncating(monkeypatch):
    monkeypatch.setenv("AURA_CHAT_BUDGET_PROFILE", "a1-candidate")
    provider = Provider()
    client = app_client(provider)
    result = client.post(PATH, headers=TOKEN, json={"message": "Planda son durum nedir?"})
    assert result.status_code == 200 and result.json()["assistant_reply"] == "Tam yanıt."
    payload = provider.calls[0]
    assert payload["keep_alive"] == "2m"
    assert payload["options"]["num_ctx"] == 4096 and payload["options"]["num_predict"] == 640
    too_large = client.post(PATH, headers=TOKEN, json={"message": "ş" * 2350})
    assert too_large.status_code == 422 and len(provider.calls) == 1
    assert client.post(PATH, json={"message": "kontrol"}).status_code == 401


def test_a1_stream_total_deadline_keeps_only_provisional_output(monkeypatch):
    monkeypatch.setattr(ChatBudget, "from_environment", classmethod(lambda cls: cls(deadline_seconds=0.10)))
    provider = Provider(slow=True)
    with app_client(provider) as client:
        response = client.post(PATH + "/stream", headers=TOKEN, json={"message": "Nasılsın?"})
        events = [json.loads(line) for line in response.text.splitlines()]
        assert events[0] == {"delta": "Birinci parça."}
        assert events[-1]["error"] == "chat_deadline"
        assert not any(item.get("done") for item in events)
        assert provider.closed.wait(2)
        assert len(provider.calls) == 1


def test_a1_json_deadline_and_token_limit_are_not_completed_replies(monkeypatch):
    monkeypatch.setattr(ChatBudget, "from_environment", classmethod(lambda cls: cls(deadline_seconds=0.10)))
    slow = Provider(slow=True)
    with app_client(slow) as client:
        response = client.post(PATH, headers=TOKEN, json={"message": "Nasılsın?"})
        assert response.status_code == 504
        assert "assistant_reply" not in response.json()
    limited = Provider(finish="length")
    client = app_client(limited)
    assert client.post(PATH, headers=TOKEN, json={"message": "Nasılsın?"}).status_code == 502
    streamed = client.post(PATH + "/stream", headers=TOKEN, json={"message": "Nasılsın?"})
    events = [json.loads(line) for line in streamed.text.splitlines()]
    assert events[-1]["error"] == "incomplete_reply"
    assert not any(item.get("done") for item in events)
