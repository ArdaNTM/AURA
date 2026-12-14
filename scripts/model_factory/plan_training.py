"""Plan a bounded local QLoRA smoke run without starting a trainer."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import sys

import dataset_manifest as gate
from prepare_dataset import canonical
from verify_dataset import verify

MODEL_ID = "Qwen/Qwen3-4B-Instruct-2507"
RECEIPT_VERSION = 1
SPLITS = ("train", "validation", "test", "calibration")
ROLE_NAMES = ("system", "user", "assistant")
TEXT_BUCKETS = (512, 1024, 2048, 4096, 8192)


def bounded_int(lower: int, upper: int):
    def parse(value: str) -> int:
        if not re.fullmatch(r"[0-9]{1,9}", value):
            raise argparse.ArgumentTypeError("Sınırlar pozitif ondalık tamsayı olmalı.")
        number = int(value)
        if not lower <= number <= upper:
            raise argparse.ArgumentTypeError(f"Sınır {lower} ile {upper} arasında olmalı.")
        return number
    return parse


def pinned_revision(value: str) -> str:
    if not re.fullmatch(r"[0-9a-f]{40}", value) or not any(c != "0" for c in value):
        raise argparse.ArgumentTypeError("Model sürümü sıfır olmayan tam commit SHA olmalı.")
    return value


def split_summary() -> dict:
    return {"text_bytes": {role: 0 for role in ROLE_NAMES},
            "message_counts": {role: 0 for role in ROLE_NAMES},
            "conversation_size_buckets": {str(limit): 0 for limit in TEXT_BUCKETS} | {"over_8192": 0}}


def ceildiv(count: int, size: int) -> int:
    return (count + size - 1) // size


def build_plan(args, pa, pq):
    summaries = {split: split_summary() for split in SPLITS}

    def observe(split, messages):
        stats = summaries[split]
        total = 0
        for message in messages:
            role = message["role"]
            length = len(message["content"].encode("utf-8"))
            total += length
            stats["message_counts"][role] += 1
            stats["text_bytes"][role] += length
        bucket = next((str(limit) for limit in TEXT_BUCKETS if total <= limit), "over_8192")
        stats["conversation_size_buckets"][bucket] += 1

    allowed = set(args.allow_license)
    counts = verify(args.input, args.expected_sha256, allowed, pa, pq, observe=observe,
                    languages=getattr(args, "allow_language", None))
    minimums = {"train": args.min_train, "validation": args.min_validation, "test": args.min_test}
    below = [split for split, minimum in minimums.items() if counts.get(split, 0) < minimum]
    if below:
        raise gate.ValidationError("Asgari kayıt sayısı karşılanmadı: " + ", ".join(below) + ".")
    if args.microbatch > counts["train"]:
        raise gate.ValidationError("Mikro parti eğitim kayıt sayısını aşamaz.")
    microbatches = ceildiv(counts["train"], args.microbatch)
    updates = ceildiv(microbatches, args.accumulate)
    estimated_updates = updates * args.epochs
    if estimated_updates > args.max_updates:
        raise gate.ValidationError("Taslak güncelleme bütçesi aşıldı; profil ayarlarını gözden geçir.")

    profile = {
        "model_id": MODEL_ID, "model_revision": args.model_revision,
        "method": "qlora_4bit_nf4_intent", "train_labels": "assistant_only_intent",
        "max_sequence_tokens": args.max_sequence_tokens,
        "lora_rank": args.lora_rank, "lora_alpha": 2 * args.lora_rank,
        "learning_rate_millionths": args.learning_rate_millionths,
        "epochs": args.epochs, "seed": args.seed, "microbatch": args.microbatch,
        "gradient_accumulation": args.accumulate, "max_planned_updates": args.max_updates,
    }
    receipt = {
        "schema_version": RECEIPT_VERSION,
        "status": "training_plan_only",
        "dataset": {"sha256": args.expected_sha256,
                    "license_allowlist": sorted(allowed),
                    **gate.language_receipt(getattr(args, "allow_language", None)),
                    "minimum_split_rows": minimums, "split_counts": counts},
        "profile": profile,
        "workload": {"training_rows_per_epoch": counts["train"],
                     "planned_row_visits": counts["train"] * args.epochs,
                     "microbatches_per_epoch": microbatches,
                     "optimizer_updates_per_epoch": updates,
                     "planned_optimizer_updates": estimated_updates,
                     "final_microbatch_rows": counts["train"] - (microbatches - 1) * args.microbatch,
                     "final_update_microbatches": microbatches - (updates - 1) * args.accumulate,
                     "accounting": "single_device_no_packing_no_drop_last_flush_at_epoch_end"},
        "raw_utf8_text_statistics": {split: summaries[split] for split in SPLITS if split in counts},
        "unverified": ["model_revision_availability", "tokenizer_template_and_label_mask",
                       "token_counts_and_truncation", "wsl_cuda_and_memory_fit", "trainer_execution"],
    }
    receipt["plan_sha256"] = hashlib.sha256(canonical(receipt)).hexdigest()
    return receipt


def main():
    parser = argparse.ArgumentParser(description="Model Factory: salt okunur yerel QLoRA deneme planı")
    parser.add_argument("input", type=Path)
    parser.add_argument("--expected-sha256", required=True, help="Hazırlamada onaylanan Parquet SHA-256")
    parser.add_argument("--allow-license", required=True, action="append")
    gate.add_language_option(parser)
    parser.add_argument("--model-revision", required=True, type=pinned_revision)
    parser.add_argument("--min-train", type=bounded_int(1, gate.MAX_ROWS), default=8)
    parser.add_argument("--min-validation", type=bounded_int(1, gate.MAX_ROWS), default=2)
    parser.add_argument("--min-test", type=bounded_int(1, gate.MAX_ROWS), default=2)
    parser.add_argument("--max-sequence-tokens", type=int, choices=(256, 512, 1024, 2048), default=512)
    parser.add_argument("--lora-rank", type=int, choices=(4, 8, 16, 32), default=8)
    parser.add_argument("--learning-rate-millionths", type=bounded_int(1, 1000), default=100)
    parser.add_argument("--microbatch", type=bounded_int(1, 8), default=1)
    parser.add_argument("--accumulate", type=bounded_int(1, 64), default=4)
    parser.add_argument("--epochs", type=bounded_int(1, 3), default=1)
    parser.add_argument("--max-updates", type=bounded_int(1, 10000), default=200)
    parser.add_argument("--seed", type=bounded_int(0, 999999999), default=42)
    args = parser.parse_args()
    try:
        import pyarrow as pa
        import pyarrow.parquet as pq
    except ImportError:
        print("Model Factory ortamında PyArrow gerekli.", file=sys.stderr)
        return 2
    try:
        receipt = build_plan(args, pa, pq)
    except gate.ValidationError as exc:
        print(exc, file=sys.stderr)
        return 2
    except (OSError, ValueError, pa.ArrowException):
        print("Plan için Parquet güvenli biçimde okunamadı.", file=sys.stderr)
        return 2
    print(json.dumps(receipt, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
