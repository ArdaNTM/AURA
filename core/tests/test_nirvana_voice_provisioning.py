"""Model installer is offline-testable and rejects bad archives."""
import io
import tarfile
from pathlib import Path

import pytest


def _load_installer():
    import importlib.util
    script = Path(__file__).resolve().parents[1] / "scripts" / "install_nirvana_voice_models.py"
    spec = importlib.util.spec_from_file_location("aura_voice_installer", script)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_provisioning_archive_rejects_symlink(tmp_path):
    install = _load_installer()
    archive = tmp_path / "bad.tar.bz2"
    with tarfile.open(archive, "w:bz2") as t:
        member = tarfile.TarInfo("models/link.onnx")
        member.type = tarfile.SYMTYPE
        member.linkname = "../../sensitive"
        t.addfile(member)
    with pytest.raises(RuntimeError, match="links or devices"):
        install.unpack_safe(archive, tmp_path / "output")


def test_provisioning_uses_bounded_pinned_kokoro_hashes():
    install = _load_installer()
    sources = {name: (url, size, checksum)
               for name, url, size, checksum in install.ASSETS}
    assert sources["kws"][2] is None
    assert sources["asr"][2] is None
    assert len(sources["kokoro"][2]) == 64
    assert len(sources["voices"][2]) == 64
    assert all(url.startswith("https://github.com/") for url, _, _ in sources.values())


@pytest.mark.parametrize("native_ok", [True, False])
def test_turkish_installer_reuses_local_models_and_only_provisions_wake(
    tmp_path, monkeypatch, native_ok
):
    import json
    import sys
    from types import SimpleNamespace
    install = _load_installer()
    whisper = tmp_path / "whisper"
    whisper.mkdir()
    for name in ("config.json", "model.bin", "tokenizer.json"):
        (whisper / name).touch()
    piper = tmp_path / "piper.onnx"
    piper.touch()
    (tmp_path / "piper.onnx.json").write_text('{"language":{"code":"tr_TR"}}')
    env = tmp_path / ".env.local"
    env.write_text("KEEP=unchanged\nAURA_TTS_PROVIDER=kokoro\n")
    root = tmp_path / "voice"
    seen = []

    def downloaded(url, dest, length, expected):
        seen.append(url)
        with tarfile.open(dest, "w:bz2") as tar:
            for leaf in ("encoder.onnx", "decoder.onnx", "joiner.onnx", "bpe.model", "tokens.txt"):
                data = b"HEY 1\nAURA 2\n" if leaf == "tokens.txt" else b"fixture"
                member = tarfile.TarInfo(f"kws/{leaf}")
                member.size = len(data)
                tar.addfile(member, io.BytesIO(data))
        return "a" * 64

    def spotter(**kwargs):
        assert Path(kwargs["keywords_file"]).read_text() == "HEY AURA @HEY_AURA\n"
        assert kwargs["provider"] == "cpu"
        if not native_ok:
            raise OSError("native load failed")

    monkeypatch.setattr(install, "download", downloaded)
    monkeypatch.setattr(install, "_turkish_kws_runtime", lambda: spotter)
    monkeypatch.setitem(sys.modules, "sentencepiece", SimpleNamespace(
        SentencePieceProcessor=lambda **kwargs: SimpleNamespace(encode=lambda *_, **__: ["HEY", "AURA"]),
    ))
    monkeypatch.setattr(sys, "argv", ["install", "--profile", "turkish", "--accept-model-licenses",
        "--destination", str(root), "--env-file", str(env), "--whisper-model", str(whisper),
        "--piper-model", str(piper)])
    if not native_ok:
        with pytest.raises(OSError):
            install.main()
        assert env.read_text() == "KEEP=unchanged\nAURA_TTS_PROVIDER=kokoro\n"
        assert not (root / "turkish-install-receipts.json").exists()
        return
    install.main()
    updated = env.read_text()
    assert "KEEP=unchanged" in updated
    assert "AURA_TTS_PROVIDER=piper" in updated and "AURA_TTS_PROVIDER=kokoro" not in updated
    assert "AURA_NIRVANA_ASR=whisper-tr" in updated
    assert "AURA_KOKORO_ONNX_ENABLED=0" in updated
    assert len(seen) == 1 and "/kws-models/" in seen[0]
    assert set(json.loads((root / "turkish-install-receipts.json").read_text())) == {"kws"}
    assert not (root / "asr").exists() and not (root / "kokoro").exists()
