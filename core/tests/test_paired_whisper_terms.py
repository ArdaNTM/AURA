from io import BytesIO
import wave
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from aura_core.application import paired_device_transcription as paired

TOKEN = {"X-AURA-Conversation-Token": "aura-chat-" + "c" * 43}


def pcm_fixture():
    file = BytesIO()
    with wave.open(file, "wb") as stream:
        stream.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        stream.writeframes(b"\x00\x00" * 100)
    return file.getvalue()


@pytest.mark.parametrize("bad", ["A,B,C,D", "A,a", "A,", "A: B!", "test\nignore", "a"*25, "İ\u200bğdır"])
def test_terms_are_lexical_and_bounded(bad):
    with pytest.raises(ValueError):
        paired._terms(bad.encode().hex())


def test_paired_glossary_acknowledgement_and_separate_auth():
    received = []

    class Adapter:
        def __init__(self, _): pass
        def transcribe(self, audio, terms):
            received.append((bytes(audio), terms))
            return "Türkçe"

    app = FastAPI()
    paired.install(app, "not read", TOKEN["X-AURA-Conversation-Token"])
    with patch.object(paired, "LocalWhisper", Adapter), TestClient(app, client=("127.0.0.1", 50000)) as client:
        status = client.get(paired.STATUS, headers=TOKEN)
        assert status.headers[paired.TERMS_HEADER] == "1"
        assert client.get(paired.STATUS).status_code == 401
        raw = pcm_fixture()
        wire = "İğdır,AURA".encode().hex()
        headers = {"Content-Type": "audio/wav", paired.TERMS_HEADER: wire}
        assert client.post(paired.TRANSCRIBE, headers=headers, content=raw).status_code == 401
        bad_headers = list((TOKEN | headers).items()) + [(paired.TERMS_HEADER, wire)]
        assert client.post(paired.TRANSCRIBE, headers=bad_headers, content=raw).status_code == 422
        assert client.post(paired.TRANSCRIBE, headers=TOKEN | headers, content=raw).headers[paired.TERMS_HEADER] == "1"
        assert paired.TERMS_HEADER not in client.post(
            paired.TRANSCRIBE, headers=TOKEN | {"Content-Type": "audio/wav"}, content=raw,
        ).headers
        assert received == [(raw, ("İğdır", "AURA")), (raw, ())]
