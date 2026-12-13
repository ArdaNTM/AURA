"""Verify the offline reference collation contract using only fixed Turkish chats."""
from __future__ import annotations

import argparse
import hashlib
import json
import sys

import dataset_manifest as gate
from prepare_dataset import canonical
import verify_tokenizer as smoke

ABI_VERSION = 1
PAD_TOKEN = "<|endoftext|>"
TENSOR_KEYS = ("input_ids", "attention_mask", "labels")
MAX_BATCH_ROWS = 8
MAX_CONTEXT = 2048
ALIGNMENTS = (1, 8, 16, 32)
IGNORE = smoke.IGNORE_LABEL


def permitted_id(token):
    return type(token) is int and 0 <= token < 2**31


def collate(examples, *, pad_id, max_sequence_tokens, align):
    """Right-pad fully-validated pretokenized examples; no dropping or packing."""
    if (not permitted_id(pad_id) or type(max_sequence_tokens) is not int
            or not 1 <= max_sequence_tokens <= MAX_CONTEXT or type(align) is not int
            or align not in ALIGNMENTS):
        raise gate.ValidationError("Collator sınırı veya padding ayarı geçersiz.")
    if not isinstance(examples, (tuple, list)) or not 1 <= len(examples) <= MAX_BATCH_ROWS:
        raise gate.ValidationError("Collator parti boyutu geçersiz.")
    largest = 0
    for example in examples:
        if (not isinstance(example, (tuple, list)) or len(example) != 2
                or any(not isinstance(value, (tuple, list)) for value in example)):
            raise gate.ValidationError("Collator örneği iki token/etiket dizisi olmalı.")
        ids, labels = example
        size = len(ids)
        if not 1 <= size <= max_sequence_tokens or size != len(labels):
            raise gate.ValidationError("Örnek boş, uzun veya etiket uzunluğu geçersiz.")
        if any(not permitted_id(token) or token == pad_id for token in ids):
            raise gate.ValidationError("Örnek geçersiz token veya gerçek metinde PAD içeriyor.")
        if any(type(label) is not int or (label != IGNORE and label != token)
               for token, label in zip(ids, labels, strict=True)):
            raise gate.ValidationError("Etiket girdideki token ile eşleşmiyor.")
        # CausalLM shifts targets once; a label at column 0 is not a usable target.
        if labels[0] != IGNORE or not any(label >= 0 for label in labels[1:]):
            raise gate.ValidationError("Örnekte kaydırma sonrası eğitilebilir asistan etiketi yok.")
        largest = max(largest, size)
    width = ((largest + align - 1) // align) * align
    if width > max_sequence_tokens:
        raise gate.ValidationError("Padding hizalaması token sınırını aşıyor; örnek kesilmedi.")

    batch = {key: [] for key in TENSOR_KEYS}
    for ids, labels in examples:
        pad_count = width - len(ids)
        batch["input_ids"].append([*ids, *([pad_id] * pad_count)])
        batch["attention_mask"].append([1] * len(ids) + [0] * pad_count)
        batch["labels"].append([*labels, *([IGNORE] * pad_count)])
    return batch


def assert_candidate_parity(reference, candidate):
    """Fail closed on any mismatch in normalized 2D fixture tensor lists."""
    if not isinstance(candidate, dict) or set(candidate) != set(TENSOR_KEYS):
        raise gate.ValidationError("Collator karşılaştırmasında alanlar eşleşmiyor.")
    for key in TENSOR_KEYS:
        actual = candidate[key]
        expected = reference[key]
        if (not isinstance(actual, list) or len(actual) != len(expected)
                or any(not isinstance(row, list) or len(row) != len(expected_row)
                       or any(type(value) is not int for value in row)
                       for row, expected_row in zip(actual, expected))
                or actual != expected):
            raise gate.ValidationError(f"Collator karşılaştırmasında {key} eşleşmiyor.")


def contract(args, tokenizer_factory, env_factory):
    tokenizer, config, special_ids, fixtures = smoke.load_fixture_inputs(args, tokenizer_factory, env_factory)
    pad_id = tokenizer.token_to_id(PAD_TOKEN)
    if (config.get("pad_token") != PAD_TOKEN or pad_id not in special_ids
            or pad_id in (tokenizer.token_to_id(smoke.START), tokenizer.token_to_id(smoke.END))
            or tokenizer.encode(PAD_TOKEN, add_special_tokens=False).ids != [pad_id]):
        raise gate.ValidationError("Qwen PAD ayrı ve tek bir özel token olmalı.")
    names = list(fixtures)
    examples = [(ids, labels) for ids, labels, _ in fixtures.values()]
    padded = collate(examples, pad_id=pad_id, max_sequence_tokens=args.max_sequence_tokens,
                     align=args.pad_alignment)

    # Independently express pad labels and mask from reference lengths and tokenizer turns.
    width = len(padded["input_ids"][0])
    reference = {key: [] for key in TENSOR_KEYS}
    summaries = {}
    for name in names:
        ids, labels, turn_counts = fixtures[name]
        ref_ids, ref_attention, ref_labels = [pad_id] * width, [0] * width, [IGNORE] * width
        for position, (token, label) in enumerate(zip(ids, labels, strict=True)):
            ref_ids[position] = token
            ref_attention[position] = 1
            if label != IGNORE:
                ref_labels[position] = label
        if sum(label >= 0 for label in ref_labels[1:]) != sum(turn_counts):
            raise gate.ValidationError("Asistan hedefleri, kaydırma sonrası etikete denk gelmiyor.")
        for key, row in zip(TENSOR_KEYS, (ref_ids, ref_attention, ref_labels), strict=True):
            reference[key].append(row)
        summaries[name] = {"non_padding_tokens": len(ids), "padding_tokens": width - len(ids),
                           "causal_assistant_targets": sum(turn_counts)}
    assert_candidate_parity(reference, padded)
    checksum = hashlib.sha256(canonical({"abi": ABI_VERSION, "fixture_order": names,
                                         "batch": padded})).hexdigest()
    return {"status": "synthetic_collator_contract_verified", "scope": "fixed_turkish_fixtures_only",
            "model_id": smoke.MODEL_ID, "model_revision_label": args.model_revision,
            "tokenizer_sha256": args.tokenizer_sha256, "tokenizer_config_sha256": args.config_sha256,
            "max_sequence_tokens": args.max_sequence_tokens, "pad_alignment": args.pad_alignment,
            "padded_width": width, "fixture_order": names, "cases": summaries,
            "batch_contract_version": ABI_VERSION, "synthetic_batch_sha256": checksum,
            "policy": "right_pad_ignore_eos_and_pad_no_packing_no_truncation",
            "unverified": ["real_dataset", "external_trainer_collator_parity", "training", "gpu_fit"]}


def main():
    parser = argparse.ArgumentParser(description="Model Factory: sentetik Qwen collator sözleşmesini doğrula")
    smoke.add_asset_arguments(parser)
    parser.add_argument("--pad-alignment", type=int, choices=ALIGNMENTS, default=8)
    args = parser.parse_args()
    try:
        from jinja2.sandbox import ImmutableSandboxedEnvironment
        from tokenizers import Tokenizer
    except ImportError:
        print("Ayrı Model Factory ortamında Jinja2 ve Tokenizers gerekli.", file=sys.stderr)
        return 2
    try:
        report = contract(args, Tokenizer.from_str, ImmutableSandboxedEnvironment)
    except gate.ValidationError as exc:
        print(exc, file=sys.stderr)
        return 2
    except Exception:
        print("Yerel collator denetimi güvenli biçimde tamamlanamadı.", file=sys.stderr)
        return 2
    print(json.dumps(report, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
