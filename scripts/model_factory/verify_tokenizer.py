"""Offline Turkish template/label smoke for the reviewed Qwen tokenizer assets."""
from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import os
from pathlib import Path
import stat
import sys

import dataset_manifest as gate
from plan_training import MODEL_ID, pinned_revision

MAX_TOKENIZER_BYTES = 32 * 1024 * 1024
MAX_CONFIG_BYTES = 512 * 1024
MAX_RENDER_CHARS = 32 * 1024
START, END = "<|im_start|>", "<|im_end|>"
IGNORE_LABEL = -100

CASES = {
    "single_turn": (
        ("user", "İzmir'de sabah nasıl başlar?"),
        ("assistant", "Güneş yükselir, deniz ışıldar."),
    ),
    "system_multi_turn": (
        ("system", "Örnek cümleleri doğal Türkçe kur."),
        ("user", "Şu sözcükleri karşılaştır: kır, kar."),
        ("assistant", "Kır ve kar farklı seslerle söylenir."),
        ("user", "Bir de üç kısa sözcük söyle."),
        ("assistant", "Göl, çığ ve üzüm."),
    ),
    "unicode_multiline": (
        ("user", "Noktalama ve Türkçe karakter içeren iki satır yaz."),
        ("assistant", "Çağrı hazır mı?\n Evet: ışık, örüntü, ağaç."),
    ),
}


def pinned_text(path: Path, expected: str, limit: int) -> str:
    if not gate.exact(expected, gate.SHA):
        raise gate.ValidationError("Onaylı varlık SHA-256 biçimi geçersiz.")
    if not path.is_file():
        raise gate.ValidationError("Normal bir yerel tokenizer dosyası gerekli.")
    with path.open("rb") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise gate.ValidationError("Normal bir yerel tokenizer dosyası gerekli.")
        raw = stream.read(limit + 1)
    if not 0 < len(raw) <= limit:
        raise gate.ValidationError("Tokenizer dosya boyutu sınırı dışında.")
    if not hmac.compare_digest(hashlib.sha256(raw).hexdigest(), expected):
        raise gate.ValidationError("Tokenizer varlığının onaylı SHA-256 özeti eşleşmiyor.")
    return raw.decode("utf-8")


def expected_chat(case):
    parts, spans, index = [], [], 0
    for role, text in case:
        prefix, suffix = f"{START}{role}\n", f"{END}\n"
        begin = index + len(prefix)
        finish = begin + len(text)
        if role == "assistant":
            spans.append((begin, finish))
        parts.extend((prefix, text, suffix))
        index = finish + len(suffix)
    return "".join(parts), spans


def render_plain(compiled, case, config):
    parts, size = [], 0
    for chunk in compiled.generate(
        messages=[{"role": role, "content": content, "tool_calls": None} for role, content in case],
        add_generation_prompt=False, tools=None, documents=None,
        bos_token=config.get("bos_token"), eos_token=config.get("eos_token"),
    ):
        size += len(chunk)
        if size > MAX_RENDER_CHARS:
            raise gate.ValidationError("Şablon çıktı boyutu sınırını aştı.")
        parts.append(chunk)
    return "".join(parts)


def verify_boundaries(tokenizer, special_ids):
    for boundary in (START, END):
        encoding = tokenizer.encode(boundary, add_special_tokens=False)
        if len(encoding.ids) != 1 or encoding.ids[0] not in special_ids:
            raise gate.ValidationError("Qwen konuşma sınır işareti ayrı özel token değil.")


def derive_labels(rendered, token_ids, offsets, spans, special_ids):
    if len(token_ids) != len(offsets):
        raise gate.ValidationError("Token ve karakter konum sayıları eşleşmiyor.")
    labels = [IGNORE_LABEL] * len(token_ids)
    covered = [set() for _ in spans]
    span_token_counts = [0] * len(spans)
    for position, (token, (start, end)) in enumerate(zip(token_ids, offsets, strict=True)):
        if not 0 <= start <= end <= len(rendered):
            raise gate.ValidationError("Tokenizer karakter konumu geçersiz.")
        if start == end:
            continue
        for span_index, (left, right) in enumerate(spans):
            if end <= left or start >= right:
                continue
            if token in special_ids or start < left or end > right:
                # A cross-boundary token must never train on the adjacent role/marker.
                if rendered[max(start, left):min(end, right)].strip():
                    raise gate.ValidationError("Asistan metni sınırı bir token içinde karışıyor.")
                continue
            labels[position] = token
            covered[span_index].update(range(start, end))
            span_token_counts[span_index] += 1
            break
    for (left, right), char_indices, count in zip(spans, covered, span_token_counts, strict=True):
        if not count or any(index not in char_indices and not rendered[index].isspace()
                            for index in range(left, right)):
            raise gate.ValidationError("Asistan metninin tamamı güvenli etiketlenemedi.")
    return labels, span_token_counts


def load_fixture_inputs(args, tokenizer_factory, env_factory):
    token_json = pinned_text(args.tokenizer, args.tokenizer_sha256, MAX_TOKENIZER_BYTES)
    config_json = pinned_text(args.tokenizer_config, args.config_sha256, MAX_CONFIG_BYTES)
    config = json.loads(config_json, object_pairs_hook=gate.unique_object)
    if not isinstance(config, dict) or not isinstance(config.get("chat_template"), str):
        raise gate.ValidationError("Tokenizer ayarında tek bir chat_template metni gerekli.")
    if config.get("eos_token") != END or config.get("bos_token") not in (None, START):
        raise gate.ValidationError("Qwen EOS/BOS yapılandırması beklenen profil değil.")
    source = config["chat_template"]
    tokenizer = tokenizer_factory(token_json)
    if getattr(tokenizer.model, "dropout", None) not in (None, 0):
        raise gate.ValidationError("Rastgele tokenizer bölme ayarı bu profilde kabul edilmez.")
    tokenizer.no_truncation()
    tokenizer.no_padding()
    special_ids = {index for index, token in tokenizer.get_added_tokens_decoder().items() if token.special}
    verify_boundaries(tokenizer, special_ids)
    environment = env_factory(trim_blocks=True, lstrip_blocks=True, autoescape=False)
    # This profile is plain chat. No external includes, dynamic model code or tool calls.
    environment.globals.clear()
    environment.filters = {key: value for key, value in environment.filters.items() if key == "tojson"}
    compiled = environment.from_string(source)
    fixtures = {}
    for name, messages in CASES.items():
        expected, spans = expected_chat(messages)
        rendered = render_plain(compiled, messages, config)
        if rendered != expected:
            raise gate.ValidationError(f"{name}: Qwen düz sohbet şablonu değişti.")
        encoded = tokenizer.encode(rendered, add_special_tokens=False)
        size = len(encoded.ids)
        if size > args.max_sequence_tokens:
            raise gate.ValidationError(f"{name}: token sınırı aşıldı; metin kesilmedi.")
        if tokenizer.decode(encoded.ids, skip_special_tokens=False) != rendered:
            raise gate.ValidationError(f"{name}: tokenizer metni kayıpsız geri döndürmedi.")
        labels, counts = derive_labels(rendered, encoded.ids, encoded.offsets, spans, special_ids)
        fixtures[name] = (encoded.ids, labels, counts)
    return tokenizer, config, special_ids, fixtures


def inspect(args, tokenizer_factory, env_factory):
    _, _, _, fixtures = load_fixture_inputs(args, tokenizer_factory, env_factory)
    cases = {name: {"tokens": len(ids), "assistant_label_tokens": sum(counts),
                    "ignored_tokens": labels.count(IGNORE_LABEL), "assistant_turns": len(counts)}
             for name, (ids, labels, counts) in fixtures.items()}
    return {"status": "synthetic_template_and_labels_verified", "scope": "fixed_turkish_fixtures_only",
            "model_id": MODEL_ID, "model_revision_label": args.model_revision,
            "tokenizer_sha256": args.tokenizer_sha256, "tokenizer_config_sha256": args.config_sha256,
            "max_sequence_tokens": args.max_sequence_tokens, "cases": cases,
            "policy": "assistant_content_only_no_eos_no_truncation",
            "unverified": ["model_asset_origin", "dataset_tokenization", "trainer_collator_parity", "training"]}


def add_asset_arguments(parser):
    parser.add_argument("--tokenizer", type=Path, required=True)
    parser.add_argument("--tokenizer-sha256", required=True)
    parser.add_argument("--tokenizer-config", type=Path, required=True)
    parser.add_argument("--config-sha256", required=True)
    parser.add_argument("--model-revision", required=True, type=pinned_revision)
    parser.add_argument("--max-sequence-tokens", required=True, type=int, choices=(256, 512, 1024, 2048))


def main():
    parser = argparse.ArgumentParser(description="Model Factory: yerel Qwen şablonu ve etiket denetimi")
    add_asset_arguments(parser)
    args = parser.parse_args()
    try:
        from jinja2.sandbox import ImmutableSandboxedEnvironment
        from tokenizers import Tokenizer
    except ImportError:
        print("Ayrı Model Factory ortamında Jinja2 ve Tokenizers gerekli.", file=sys.stderr)
        return 2
    try:
        report = inspect(args, Tokenizer.from_str, ImmutableSandboxedEnvironment)
    except gate.ValidationError as exc:
        print(exc, file=sys.stderr)
        return 2
    except Exception:
        # The Rust tokenizer raises generic Exception on invalid local JSON.
        print("Tokenizer varlıkları güvenli biçimde işlenemedi.", file=sys.stderr)
        return 2
    print(json.dumps(report, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
