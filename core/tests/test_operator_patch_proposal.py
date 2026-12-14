"""One real loopback review request; generated code is data only."""
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import sys
from threading import Thread

import pytest

from aura_core.evolution.operator_patch_proposal import propose, STOCK_MODEL, STOCK_PIN
from aura_core.evolution.self_patch_review import PatchRejected, export_review_patch

pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="explicit local Linux operator")

TARGET = "core/src/aura_core/research/citations.py"
SOURCE = "def _escape_markdown(value: str) -> str:\n    return value.upper()\n"
CHANGE = {
    "summary": "Ara değer ile okunabilirlik",
    "old": "    return value.upper()",
    "new": "    escaped = value.upper()\n    return escaped",
    "test_plan": "a ve boş metin için mevcut sonucu koru.",
}


@pytest.fixture
def local_review(tmp_path):
    root, directory = tmp_path / "source", tmp_path / "review"
    source = root / TARGET
    source.parent.mkdir(parents=True)
    source.write_bytes(SOURCE.encode())
    directory.mkdir(mode=0o700)
    sha = hashlib.sha256(source.read_bytes()).hexdigest()
    pin = "sha256:" + hashlib.sha256(f"{TARGET}\t{sha}\n".encode()).hexdigest()
    (root / "release-manifest.final.json").write_text(json.dumps({
        "algorithm": "SHA-256", "release_digest": pin, "file_count": 1,
        "files": [{"path": TARGET, "sha256": sha}],
    }))
    return root, directory, source, pin


@pytest.fixture
def ollama():
    events = []
    changes = {"response": CHANGE, "manifest": STOCK_PIN, "after_manifest": STOCK_PIN}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def emit(self, body):
            raw = json.dumps(body).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):
            assert self.path == "/api/tags"
            events.append(self.path)
            pin = changes["after_manifest" if "/api/chat" in events else "manifest"]
            self.emit({"models": [{"name": STOCK_MODEL, "model": STOCK_MODEL, "size": 1, "digest": pin}]})

        def do_POST(self):
            assert self.path == "/api/chat"
            events.append(self.path)
            request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            assert request["model"] == STOCK_MODEL and request["stream"] is False
            assert "tools" not in request and request["options"]["num_predict"] == 640
            data = json.loads(request["messages"][1]["content"])
            assert data["path"] == TARGET and data["untrusted_source"] == SOURCE
            self.emit({"model": STOCK_MODEL, "done": True, "done_reason": "stop",
                       "message": {"role": "assistant", "content": json.dumps(changes["response"])}})

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever)
        thread.start()
        try:
            yield server.server_port, events, changes
        finally:
            server.shutdown()
            thread.join(3)


def run(local_review, ollama, **opts):
    root, directory, _, pin = local_review
    port, _, _ = ollama
    return propose(root, directory, **({
        "task": "kaynakca", "expected_release": pin, "model": STOCK_MODEL,
        "expected_model": STOCK_PIN, "port": port, "timeout": 5,
    } | opts))


def test_creates_exportable_private_draft_without_running_or_editing_code(local_review, ollama):
    result = run(local_review, ollama)
    root, directory, source, _ = local_review
    assert result["state"] == "NEEDS_OWNER_REVIEW" and not result["execution_performed"]
    assert not result["authorization_granted"] and not result["tests_passed"]
    draft = directory / (result["draft_id"] + ".patch-review.json")
    assert "+    return escaped" in export_review_patch(root, draft, expected_id=result["draft_id"])
    assert ollama[1] == ["/api/tags", "/api/chat", "/api/tags"]
    assert source.read_bytes() == SOURCE.encode()


@pytest.mark.parametrize("when", ["manifest", "after_manifest"])
def test_manifest_mismatch_never_stages_a_draft(local_review, ollama, when):
    ollama[2][when] = "a" * 64
    with pytest.raises(PatchRejected):
        run(local_review, ollama)
    assert not list(local_review[1].iterdir())
    if when == "manifest":
        assert ollama[1] == ["/api/tags"]


def test_unapproved_release_stops_before_model_request(local_review, ollama):
    with pytest.raises(PatchRejected):
        run(local_review, ollama, expected_release="sha256:" + "a" * 64)
    assert ollama[1] == []


def test_model_can_decline_without_creating_review(local_review, ollama):
    ollama[2]["response"] = {}
    assert run(local_review, ollama)["state"] == "NO_PROPOSAL"
    assert not list(local_review[1].iterdir())
