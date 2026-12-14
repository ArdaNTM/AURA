"""Opt-in real Chromium barge-in regression, using built Web and loopback TLS.

Run npm run build --prefix aura-ui first. PW must name the Playwright Node
package, CHROME the Chromium executable, and WAV a synthetic audio fixture.
Inference, ASR and TTS are deterministic local test providers.
Set DEVICE_LIVE_TRANSCRIPT=1 to test the separate live-preview mode.
Optionally set DEVICE_WHISPER_PIN for a real pinned local Whisper in that test.
"""
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import os
from pathlib import Path
import ssl
import subprocess
import tempfile
import threading
import time
import wave

ROOT = Path(__file__).resolve().parents[2]
DEVICE_KEY = "aura-web-" + "a" * 43
buffer = io.BytesIO()
with wave.open(buffer, "wb") as w:
    w.setparams((1, 2, 22050, 0, "NONE", "not compressed"))
    w.writeframes(b"\x01\x00" * 110250)
AUDIO = buffer.getvalue()


class FixtureServer(ThreadingHTTPServer):
    daemon_threads = False  # Join in-flight native ASR before interpreter shutdown.

    def handle_error(self, request, client_address):
        import sys
        if not isinstance(sys.exception(), (ConnectionError, ssl.SSLError)):
            super().handle_error(request, client_address)


class Handler(SimpleHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=ROOT / "aura-ui/dist", **kwargs)

    def log_message(self, *_):
        pass

    def do_GET(self):
        if self.path == "/cihaz":
            self.path = "/index.html"
        super().do_GET()

    def send(self, value, content_type, headers=()):
        payload = value if isinstance(value, bytes) else json.dumps(value, ensure_ascii=False).encode()
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        for key, value in headers:
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(payload)

    def chunk(self, value):
        payload = json.dumps(value, ensure_ascii=False).encode() + b"\n"
        self.wfile.write(f"{len(payload):X}\r\n".encode() + payload + b"\r\n")
        self.wfile.flush()

    def do_POST(self):
        size = int(self.headers.get("Content-Length", "0"))
        if not 0 < size < 500_000:
            return self.send_error(413)
        raw = self.rfile.read(size)
        if self.headers.get("Authorization") != "Bearer " + DEVICE_KEY:
            return self.send_error(401)
        if self.path in {"/chat/voice/status", "/chat/voice/transcribe-status"}:
            return self.send({"available": True}, "application/json", [("X-AURA-Device-Microphone", "1")])
        if self.path == "/chat/voice/transcribe":
            self.server.stt += 1
            if self.server.live:
                with wave.open(io.BytesIO(raw)) as recording:
                    assert (recording.getnchannels(), recording.getsampwidth(), recording.getframerate()) == (1, 2, 16000)
                    count = recording.getnframes()
                    assert count * 2 + 44 == len(raw)
                    self.server.preview_frames.append(count)
            if self.server.live and self.server.stt == 3:
                time.sleep(1)
            text = self.server.whisper.transcribe(raw) if self.server.whisper else f"Sesli soru {self.server.stt}"
            return self.send({"text": text}, "application/json")
        if self.path == "/chat/voice/synthesize":
            return self.send(AUDIO, "audio/wav")
        if self.path != "/chat/reply":
            return self.send_error(404)
        self.server.n += 1
        if self.server.n == 1:
            assert json.loads(raw)["speak_early"] is True
            self.send_response(200)
            self.send_header("Content-Type", "application/x-ndjson")
            self.send_header("Transfer-Encoding", "chunked")
            self.end_headers()
            self.chunk({"delta": "İlk yanıt çalıyor."})
            self.chunk({"speech": "İlk yanıt çalıyor."})
            time.sleep(6)
            self.chunk({"delta": "Geç gelen eski metin"})
            self.wfile.write(b"0\r\n\r\n")
        else:
            frames = '{"delta":"Yeni yanıt tamamlandı."}\n{"done":true}\n'
            self.send(frames.encode(), "application/x-ndjson")


def main():
    if not (ROOT / "aura-ui/dist/index.html").is_file() or not all(os.getenv(x) for x in ("PW", "CHROME", "WAV")):
        raise SystemExit("Build aura-ui first and set PW, CHROME and WAV fixture paths.")
    with tempfile.TemporaryDirectory() as directory, FixtureServer(("127.0.0.1", 0), Handler) as server:
        cert, key = str(Path(directory) / "cert"), str(Path(directory) / "key")
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
                        "-subj", "/CN=127.0.0.1", "-out", cert, "-keyout", key],
                       capture_output=True, check=True, timeout=15)
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        tls.minimum_version = ssl.TLSVersion.TLSv1_2
        tls.load_cert_chain(cert, key)
        server.socket = tls.wrap_socket(server.socket, server_side=True)
        server.n = server.stt = 0
        server.live = os.getenv("DEVICE_LIVE_TRANSCRIPT") == "1"
        server.whisper = None
        server.preview_frames = []
        if server.live and (pin := os.getenv("DEVICE_WHISPER_PIN")):
            from aura_core.application.paired_device_transcription import LocalWhisper

            server.whisper = LocalWhisper(pin)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            script = "device-live-transcript-browser.cjs" if server.live else "device-barge-in-browser.cjs"
            subprocess.run(["node", str(ROOT / "aura-ui/tests" / script)],
                           env={**os.environ, "DEVICE_TEST_STUB": str(int(server.whisper is None)), "URL": f"https://127.0.0.1:{server.server_port}"},
                           check=True, timeout=50)
            if server.live:
                first, final, canceled, *segments = server.preview_frames
                assert segments == [40000, 40000, 40000], segments
                assert first == canceled == 40_000 and 40_000 < final <= 240_000
                print(f"Accepted WAV frame counts: preview={first}, full={final}, canceled preview already disclosed={canceled}, segments={segments}")
        finally:
            server.shutdown()
            thread.join(5)


if __name__ == "__main__":
    main()
