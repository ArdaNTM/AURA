from datetime import datetime, timezone
import json

import pytest
from fastapi.testclient import TestClient

from aura_core.application.api import create_api
from aura_core.application.local_clock import configured_zone, exact_clock_reply
from aura_core.config.backend import BackendConfig
from aura_core.config.runtime import RuntimeConfig

TOKEN = "fixture-local-key-" * 3
AUTH = {"Authorization": "Bearer " + TOKEN}
SYNC = "/api/assistant/respond"
STREAM = SYNC + "/stream"
DAY = datetime(2026, 12, 12, 23, 5, tzinfo=timezone.utc)


@pytest.mark.parametrize(("question", "expected"), [
    ("  ŞU AN SAAT KAÇ?  ", "Saat sıfır sıfır beş."),
    ("BUGÜN GÜNLERDEN NE", "Bugün pazar."),
    ("Bugünün tarihi nedir?", "Bugün 13 Aralık 2026, pazar."),
    ("Saat kaç ve yarına alarm kur.", None),
    ("Yarın günlerden ne?", None),
    ("Saat kaç? İngilizceye çevir.", None),
    ('"Saat kaç?"', None),
    ("Hava kaç derece?", None),
])
def test_exact_clock_is_localized_and_uses_configured_day_rollover(question, expected):
    assert exact_clock_reply(question, configured_zone("Europe/Berlin"), now=DAY) == expected


def test_clock_config_must_be_explicit_valid_tzdata():
    assert configured_zone("") is None
    for value in ("Berlin", "/etc/localtime", "Europe/Berlin/../../UTC", "../UTC"):
        with pytest.raises(ValueError, match="IANA"):
            configured_zone(value)


class Transport:
    calls = 0

    def post_json(self, *args, **kwargs):
        self.calls += 1
        return {"message": {"content": "Normal yanıt."}, "done": True}

    def post_stream_json(self, *args, **kwargs):
        self.calls += 1
        yield {"message": {"content": "Normal yanıt."}, "done": False}
        yield {"done": True, "done_reason": "stop"}


def client(monkeypatch, *, zone="", principal="local_owner", host="127.0.0.1"):
    monkeypatch.setenv("AURA_LOCAL_CLOCK_TIMEZONE", zone)
    transport = Transport()
    app = create_api(RuntimeConfig(runtime="ollama", model="test"),
                     BackendConfig(endpoint="http://127.0.0.1:11434"), transport)
    app.state.http_bearer_token = TOKEN
    app.state.http_principal_id = principal
    return TestClient(app, client=(host, 4567)), transport


def test_owner_clock_short_circuit_in_both_real_http_routes(monkeypatch):
    core, transport = client(monkeypatch, zone="Europe/Berlin")
    data = {"message": "Bugün günlerden ne?"}
    assert core.post(SYNC, json=data).status_code == 401
    normal = core.post(SYNC, json=data, headers=AUTH).json()
    stream = core.post(STREAM, json=data, headers=AUTH)
    events = [json.loads(line) for line in stream.text.splitlines()]
    assert stream.headers["cache-control"] == "no-store"
    assert normal["model"] == events[-1]["model"] == "aura-local-clock"
    assert normal["assistant_reply"] == events[0]["delta"]
    assert normal["assistant_reply"].startswith("Bugün ")
    assert events[-1]["done"] and transport.calls == 0


@pytest.mark.parametrize("zone,principal,host,message,research", [
    ("", "local_owner", "127.0.0.1", "Saat kaç?", None),
    ("Europe/Berlin", "local_owner", "192.0.2.1", "Saat kaç?", None),
    ("Europe/Berlin", "another-user", "127.0.0.1", "Saat kaç?", None),
    ("Europe/Berlin", "local_owner", "127.0.0.1", "Saat kaç ve ne yapayım?", None),
    ("Europe/Berlin", "local_owner", "127.0.0.1", "Saat kaç?", {"some": "evidence"}),
])
def test_other_requests_remain_in_existing_model_flow(monkeypatch, zone, principal, host, message, research):
    core, transport = client(monkeypatch, zone=zone, principal=principal, host=host)
    response = core.post(STREAM, json={"message": message, "research_output": research}, headers=AUTH)
    assert response.status_code == 200 and "Normal yanıt." in response.text
    assert "aura-local-clock" not in response.text and transport.calls == 1
