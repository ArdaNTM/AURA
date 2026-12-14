"""Local Turkish Piper voice behind AURA's existing MCP/Gateway boundary.

No implicit voice download; voice model and its licensing are managed by the
operator. Cache voice loading to remove the per-utterance ONNX startup cost.
"""
from __future__ import annotations

import asyncio
import base64
import io
import json
import os
import sys
import threading
import wave
from pathlib import Path
from typing import Any

from aura_core.tts.text import clean_for_speech
from aura_core.tts.turkish_numbers import speak_turkish_quantities

import mcp.server.stdio
import mcp.types as types
from mcp.server import Server, ServerRequestContext

_voice_lock = threading.Lock()
_cached_voice: Any = None
_cached_identity: tuple[str, str] | None = None
_paired_low_latency = False


def _voice_paths() -> tuple[Path, Path]:
    raw = os.getenv("AURA_PIPER_MODEL_PATH", "").strip()
    if not raw:
        raise RuntimeError("AURA_PIPER_MODEL_PATH is required for local Turkish Piper speech.")
    model = Path(raw).expanduser()
    config_raw = os.getenv("AURA_PIPER_CONFIG_PATH", "").strip()
    config = Path(config_raw).expanduser() if config_raw else Path(str(model) + ".json")
    if not model.is_file() or model.suffix.lower() != ".onnx":
        raise RuntimeError("Piper ONNX voice model is missing.")
    if not config.is_file():
        raise RuntimeError("Piper voice configuration .onnx.json is missing.")
    # Do not accidentally use an English voice for a Turkish interface.
    metadata = json.loads(config.read_text(encoding="utf-8-sig"))
    language = metadata.get("language", {})
    language_code = language.get("code") if isinstance(language, dict) else language
    if language_code not in ("tr_TR", "tr-TR"):
        raise RuntimeError("AURA Turkish TTS requires a tr_TR Piper voice.")
    return model, config


def _new_voice(model: Path, config: Path):
    if not _paired_low_latency:
        from piper import PiperVoice

        return PiperVoice.load(str(model), config_path=str(config))

    # Paired-device inference shares this host with the text model. Keep a
    # small, non-spinning CPU pool rather than letting each engine take all
    # host cores. Use Piper's same model config and synthesis implementation.
    import onnxruntime as ort
    from piper_tts import PiperVoice
    from piper_tts.config import PiperConfig

    options = ort.SessionOptions()
    options.intra_op_num_threads = 2
    options.inter_op_num_threads = 1
    options.add_session_config_entry("session.intra_op.allow_spinning", "0")
    options.add_session_config_entry("session.inter_op.allow_spinning", "0")
    return PiperVoice(
        session=ort.InferenceSession(str(model), sess_options=options, providers=["CPUExecutionProvider"]),
        config=PiperConfig.from_dict(json.loads(config.read_text(encoding="utf-8"))),
        use_tashkeel=False,
    )


def _get_voice(model: Path, config: Path):
    # Caller holds _voice_lock for both load and inference.
    global _cached_voice, _cached_identity
    identity = (str(model.resolve()), str(config.resolve()))
    if _cached_voice is None or _cached_identity != identity:
        _cached_voice = _new_voice(model, config)
        _cached_identity = identity
    return _cached_voice


def _synthesis_config():
    from piper import SynthesisConfig

    def bounded(name: str, default: str, low: float, high: float) -> float:
        value = float(os.getenv(name, default))
        if not low <= value <= high:
            raise ValueError("Invalid local Piper voice synthesis setting")
        return value

    return SynthesisConfig(
        length_scale=bounded("AURA_PIPER_LENGTH_SCALE", "0.96", 0.7, 1.6),
        noise_scale=bounded("AURA_PIPER_NOISE_SCALE", "0.72", 0.2, 1.2),
        noise_w_scale=bounded("AURA_PIPER_NOISE_W_SCALE", "0.85", 0.2, 1.2),
    )


def synthesize(text: str) -> dict[str, Any]:
    if not text.strip() or len(text) > 4000:
        raise ValueError("Speech text must have 1..4000 characters")
    text = clean_for_speech(text)
    if not text:
        raise ValueError("Speech text has no speakable content")
    text = speak_turkish_quantities(text)
    model, config = _voice_paths()
    with _voice_lock:
        voice = _get_voice(model, config)
        buffer = io.BytesIO()
        with wave.open(buffer, "wb") as wav_file:
            voice.synthesize_wav(text, wav_file, syn_config=_synthesis_config())
    encoded = base64.b64encode(buffer.getvalue()).decode("ascii")
    if len(encoded) > 16_000_000:
        raise RuntimeError("Piper synthesized audio exceeds delivery limit")
    return {
        "mime_type": "audio/wav",
        "audio_base64": encoded,
        "voice": model.stem,
        "provider": "piper",
    }


async def handle_list_tools(ctx: ServerRequestContext, params: Any) -> types.ListToolsResult:
    return types.ListToolsResult(tools=[types.Tool(
        name="synthesize",
        description="Synthesize local Turkish speech with a configured Piper voice.",
        inputSchema={
            "type": "object",
            "properties": {"text": {"type": "string", "maxLength": 4000}},
            "required": ["text"],
            "additionalProperties": False,
        },
    )])


async def handle_call_tool(ctx: ServerRequestContext, params: types.CallToolRequestParams) -> types.CallToolResult:
    if params.name != "synthesize":
        return types.CallToolResult(content=[types.TextContent(type="text", text="Unknown tool")], isError=True)
    try:
        result = await asyncio.to_thread(synthesize, str((params.arguments or {}).get("text", "")))
        # FullDuplexSessionManager's EventBusAudioPlayer consumes the structured
        # result, not a JSON string in the MCP text content.
        return types.CallToolResult(
            content=[types.TextContent(type="text", text=json.dumps({
                "mime_type": result["mime_type"], "voice": result["voice"],
            }))],
            structuredContent=result,
        )
    except Exception as exc:
        # Return only an error class; never include local paths or provider secrets.
        return types.CallToolResult(
            content=[types.TextContent(type="text", text=f"Piper synthesis failed ({type(exc).__name__})")],
            isError=True,
        )


def validate_configuration() -> None:
    """Load the operator's Turkish voice before announcing MCP readiness."""
    model, config = _voice_paths()
    with _voice_lock:
        voice = _get_voice(model, config)
        if _paired_low_latency:
            # Exercise the local graph and phonemizer with constant public text.
            # No request/Gateway call, user data, file, or audible output.
            with wave.open(io.BytesIO(), "wb") as discarded:
                voice.synthesize_wav("Merhaba.", discarded, syn_config=_synthesis_config())


async def main() -> None:
    global _paired_low_latency
    _paired_low_latency = sys.argv[1:] == ["--paired-low-latency"]
    await asyncio.to_thread(validate_configuration)
    server = Server(
        "aura-piper-tts",
        on_list_tools=handle_list_tools,
        on_call_tool=handle_call_tool,
    )
    async with mcp.server.stdio.stdio_server() as (read_stream, write_stream):
        await server.run(read_stream, write_stream, server.create_initialization_options())


if __name__ == "__main__":
    asyncio.run(main())
