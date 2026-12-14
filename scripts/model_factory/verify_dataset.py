"""Re-validate an exact, previously approved local Parquet handoff; no training."""
import argparse
import hashlib
import hmac
from itertools import combinations
import json
import os
from pathlib import Path
import stat
import sys
import unicodedata

import dataset_manifest as gate
from prepare_dataset import (
    BATCH_ROWS,
    MAX_INPUT_BYTES,
    MAX_ROW_BYTES,
    MINIMUM_SPLITS,
    canonical,
    gated_metadata,
    schema_for,
)

# Allow format overhead above the preparation input budget; cap decoded output
# separately. The owner pins an exact digest before this tool opens it as Parquet.
MAX_ARTIFACT_BYTES = 192 * 1024 * 1024
MAX_DECODED_BYTES = 192 * 1024 * 1024
MAX_GROUPS = (gate.MAX_ROWS + BATCH_ROWS - 1) // BATCH_ROWS
MAX_GROUP_BYTES = 16 * 1024 * 1024


PROMPT_SPLITS = ("train", "validation", "test", "calibration")
PROMPT_SPLIT_BITS = {name: 1 << index for index, name in enumerate(PROMPT_SPLITS)}
MAX_DISTINCT_PROMPTS = 250_000
TURKISH_LOWER = str.maketrans({"I": "ı", "İ": "i"})


class PromptOverlap:
    """Count repeated substantive user turns across splits, without retaining text."""

    def __init__(self):
        self.seen = {}
        self.total_turns = 0
        self.checked_turns = dict.fromkeys(PROMPT_SPLITS, 0)

    def observe(self, split, messages):
        for message in messages:
            if message["role"] != "user":
                continue
            self.total_turns += 1
            text = unicodedata.normalize("NFC", message["content"])
            words = text.translate(TURKISH_LOWER).lower().split()
            # Greetings, confirmations and other brief fragments can legitimately recur.
            if len(words) < 4 or sum(ch.isalnum() for word in words for ch in word) < 24:
                continue
            self.checked_turns[split] += 1
            digest = hashlib.sha256(" ".join(words).encode("utf-8")).digest()
            if digest not in self.seen and len(self.seen) >= MAX_DISTINCT_PROMPTS:
                raise gate.ValidationError("İstem taramasının bellek sınırı aşıldı; sonuç doğrulanmadı.")
            self.seen[digest] = self.seen.get(digest, 0) | PROMPT_SPLIT_BITS[split]

    def report(self):
        pairs = tuple(combinations(PROMPT_SPLITS, 2))
        masks = [(left + ":" + right, PROMPT_SPLIT_BITS[left] | PROMPT_SPLIT_BITS[right])
                 for left, right in pairs]
        overlaps = {key: 0 for key, _ in masks}
        shared = 0
        for split_mask in self.seen.values():
            if split_mask & (split_mask - 1):
                shared += 1
                for key, mask in masks:
                    if split_mask & mask == mask:
                        overlaps[key] += 1
        return {"checked_user_turns_by_split": self.checked_turns,
                "skipped_short_user_turns": self.total_turns - sum(self.checked_turns.values()),
                "distinct_overlapping_prompts": shared, "overlaps_by_split_pair": overlaps}


def verify_footer(metadata):
    if not 1 <= metadata.num_rows <= gate.MAX_ROWS or not 1 <= metadata.num_row_groups <= MAX_GROUPS:
        raise gate.ValidationError("Parquet satır veya grup sınırı geçersiz.")
    total_decoded_bytes = total_rows = 0
    for i in range(metadata.num_row_groups):
        group = metadata.row_group(i)
        if not 1 <= group.num_rows <= BATCH_ROWS or not 1 <= group.total_byte_size <= MAX_GROUP_BYTES:
            raise gate.ValidationError("Parquet satır grubu sınırı geçersiz.")
        total_decoded_bytes += group.total_byte_size
        total_rows += group.num_rows
        for column_index in range(group.num_columns):
            column = group.column(column_index)
            if column.compression != "ZSTD" or column.file_path:
                raise gate.ValidationError("Yalnız tek dosyada ZSTD Parquet kabul edilir.")
    if total_decoded_bytes > MAX_DECODED_BYTES or total_rows != metadata.num_rows:
        raise gate.ValidationError("Parquet toplam sınırı veya satır sayısı doğrulanamadı.")


def file_digest(stream):
    stream.seek(0)
    digest = hashlib.sha256()
    size = 0
    while block := stream.read(1024 * 1024):
        size += len(block)
        if size > MAX_ARTIFACT_BYTES:
            raise gate.ValidationError("Parquet dosyası boyut sınırını aşıyor.")
        digest.update(block)
    return digest.hexdigest()


def verify(path, expected_sha, allowed, pa, pq, *, observe=None, languages=None):
    if not gate.exact(expected_sha, gate.SHA):
        raise gate.ValidationError("Beklenen SHA-256, 64 küçük onaltılık basamaktan oluşmalı.")
    if path.suffix.lower() != ".parquet" or not path.is_file():
        raise gate.ValidationError("Girdi normal bir .parquet dosyası olmalı.")
    with path.open("rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= MAX_ARTIFACT_BYTES:
            raise gate.ValidationError("Parquet dosyası boş veya boyut sınırı dışında.")
        digest = file_digest(stream)
        if not hmac.compare_digest(digest, expected_sha):
            raise gate.ValidationError("Dosya özeti onaylanan SHA-256 ile eşleşmiyor.")
        stream.seek(0)
        parquet = pq.ParquetFile(
            stream, thrift_string_size_limit=1024 * 1024, thrift_container_size_limit=128 * 1024,
        )
        if not parquet.schema_arrow.equals(schema_for(pa)):
            raise gate.ValidationError("Parquet alanları veya türleri Model Factory şemasıyla eşleşmiyor.")
        verify_footer(parquet.metadata)

        def metadata_rows():
            total_bytes = 0
            for batch in parquet.iter_batches(batch_size=BATCH_ROWS, use_threads=False):
                for row in batch.to_pylist():
                    row_bytes = len(canonical(row)) + 1
                    total_bytes += row_bytes
                    if row_bytes > MAX_ROW_BYTES or total_bytes > MAX_INPUT_BYTES:
                        raise gate.ValidationError("Parquet içerik boyutu sınırı aşıldı.")
                    entry = gated_metadata(row)
                    yield entry
                    # The gate checks this metadata before the generator resumes.
                    # The caller must not expose observations until verification ends.
                    if observe is not None:
                        observe(entry["split"], row["messages"])

        counts = gate.validate(metadata_rows(), allowed, languages=languages)
        if not MINIMUM_SPLITS.issubset(counts) or sum(counts.values()) != parquet.metadata.num_rows:
            raise gate.ValidationError("Zorunlu kümeler veya toplam satır sayısı doğrulanamadı.")
        if not hmac.compare_digest(file_digest(stream), expected_sha):
            raise gate.ValidationError("Dosya doğrulama sırasında değişti.")
    return counts


def main():
    parser = argparse.ArgumentParser(description="Onaylı yerel veri seti aktarımını yeniden doğrula")
    parser.add_argument("input", type=Path)
    parser.add_argument("--expected-sha256", required=True, help="Hazırlama aşamasında kaydedilen tam dosya özeti")
    parser.add_argument("--allow-license", required=True, action="append")
    gate.add_language_option(parser)
    parser.add_argument("--check-prompt-overlap", action="store_true",
                        help="Kümeler arasında normalleştirilmiş, yeterince uzun kullanıcı istemi tekrarını engelle")
    args = parser.parse_args()
    try:
        import pyarrow as pa
        import pyarrow.parquet as pq
    except ImportError:
        print("Model Factory ortamında PyArrow gerekli.", file=sys.stderr)
        return 2
    overlap = PromptOverlap() if args.check_prompt_overlap else None
    try:
        counts = verify(args.input, args.expected_sha256, set(args.allow_license), pa, pq,
                        observe=overlap.observe if overlap is not None else None, languages=args.allow_language)
    except gate.ValidationError as exc:
        print(exc, file=sys.stderr)
        return 2
    except (OSError, ValueError, pa.ArrowException):
        print("Parquet güvenli biçimde okunamadı.", file=sys.stderr)
        return 2
    report = {"status": "dataset_verified", "sha256": args.expected_sha256, "split_counts": counts}
    if overlap is not None:
        report["prompt_overlap"] = overlap.report()
        if report["prompt_overlap"]["distinct_overlapping_prompts"]:
            report["status"] = "prompt_overlap_blocked"
        elif any(not overlap.checked_turns[split] for split in counts):
            report["status"] = "prompt_overlap_no_coverage"
    print(json.dumps(report, sort_keys=True))
    return 0 if report["status"] == "dataset_verified" else 3


if __name__ == "__main__":
    sys.exit(main())
