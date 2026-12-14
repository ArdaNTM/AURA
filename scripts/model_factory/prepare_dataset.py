"""Write a reviewed Turkish dataset to one local Parquet/ZSTD file."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import stat
import sys
import tempfile

import dataset_manifest as gate

MAX_ROW_BYTES = 64 * 1024
MAX_INPUT_BYTES = 128 * 1024 * 1024
MAX_MESSAGES = 33
MAX_MESSAGE_CHARS = 8192
BATCH_ROWS = 128
MINIMUM_SPLITS = {"train", "validation", "test"}


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def content_digest(messages):
    return hashlib.sha256(canonical(messages)).hexdigest()


def validate_messages(messages):
    if not isinstance(messages, list) or not 2 <= len(messages) <= MAX_MESSAGES:
        raise gate.ValidationError("İleti sayısı geçersiz.")
    roles = []
    for message in messages:
        if not isinstance(message, dict) or set(message) != {"role", "content"}:
            raise gate.ValidationError("İleti alanları geçersiz.")
        role, content = message["role"], message["content"]
        if not isinstance(role, str) or role not in {"system", "user", "assistant"}:
            raise gate.ValidationError("İleti rolü geçersiz.")
        if not isinstance(content, str) or not content.strip() or len(content) > MAX_MESSAGE_CHARS:
            raise gate.ValidationError("İleti metni boş veya boyut sınırını aşıyor.")
        roles.append(role)
    conversation = roles[1:] if roles[0] == "system" else roles
    if len(conversation) < 2 or conversation != ["user", "assistant"] * (len(conversation) // 2):
        raise gate.ValidationError("İletiler kullanıcı ve asistan sırasıyla tamamlanmalı.")


def gated_metadata(row):
    """Bind the existing manifest gate to the conversation it describes."""
    if not isinstance(row, dict) or set(row) != gate.REQUIRED | {"messages"}:
        raise gate.ValidationError("Veri alanları geçersiz.")
    validate_messages(row["messages"])
    if row["content_sha256"] != content_digest(row["messages"]):
        raise gate.ValidationError("İleti özeti eşleşmiyor.")
    return {key: row[key] for key in gate.REQUIRED}


def records(path):
    if not path.is_file():
        raise gate.ValidationError("Girdi normal bir yerel dosya olmalı.")
    with path.open("rb") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise gate.ValidationError("Girdi normal bir yerel dosya olmalı.")
        total_bytes = 0
        index = 0
        while raw := stream.readline(MAX_ROW_BYTES + 1):
            index += 1
            total_bytes += len(raw)
            if len(raw) > MAX_ROW_BYTES or total_bytes > MAX_INPUT_BYTES:
                raise gate.ValidationError(f"Satır {index}: veri boyutu sınırı aşıldı.")
            if index > gate.MAX_ROWS:
                raise gate.ValidationError("Kayıt sayısı sınırı aşıldı.")
            try:
                row = json.loads(raw.decode("utf-8"), object_pairs_hook=gate.unique_object)
                metadata = gated_metadata(row)
            except gate.ValidationError as exc:
                raise gate.ValidationError(f"Satır {index}: {exc}") from None
            except (UnicodeError, ValueError, RecursionError):
                raise gate.ValidationError(f"Satır {index}: geçersiz JSON veya UTF-8.") from None
            yield metadata, row


def schema_for(pa):
    return pa.schema([
        pa.field("id", pa.string(), nullable=False),
        pa.field("source_id", pa.string(), nullable=False),
        pa.field("group_id", pa.string(), nullable=False),
        pa.field("license", pa.string(), nullable=False),
        pa.field("approved", pa.bool_(), nullable=False),
        pa.field("privacy_reviewed", pa.bool_(), nullable=False),
        pa.field("split", pa.string(), nullable=False),
        pa.field("lang", pa.string(), nullable=False),
        pa.field("content_sha256", pa.string(), nullable=False),
        pa.field("messages", pa.list_(pa.struct([
            pa.field("role", pa.string(), nullable=False),
            pa.field("content", pa.string(), nullable=False),
        ])), nullable=False),
    ])


def prepare(input_path, output_path, allowed, pa, pq, *, languages=None):
    if output_path.suffix.lower() != ".parquet":
        raise gate.ValidationError("Çıktı uzantısı .parquet olmalı.")
    if output_path.exists() or output_path.is_symlink():
        raise gate.ValidationError("Mevcut çıktı değiştirilmeyecek.")
    schema = schema_for(pa)
    expected = hashlib.sha256()
    observed = hashlib.sha256()
    # Temporary output stays in the destination filesystem, with a private file mode.
    fd, filename = tempfile.mkstemp(prefix=".aura-dataset-", dir=output_path.parent)
    os.close(fd)
    temporary = Path(filename)
    try:
        with pq.ParquetWriter(temporary, schema, compression="ZSTD", compression_level=3) as writer:
            pending = []

            def metadata():
                for entry, row in records(input_path):
                    # Gate consumes this metadata before the generator resumes and stages the row.
                    yield entry
                    expected.update(canonical(row) + b"\n")
                    pending.append(row)
                    if len(pending) == BATCH_ROWS:
                        writer.write_table(pa.Table.from_pylist(pending, schema=schema))
                        pending.clear()

            counts = gate.validate(metadata(), allowed, languages=languages)
            if not MINIMUM_SPLITS.issubset(counts):
                raise gate.ValidationError("Train, validation ve test kümelerinin her biri gerekli.")
            if pending:
                writer.write_table(pa.Table.from_pylist(pending, schema=schema))
        # Verify exact logical round-trip and physical codec before no-clobber publication.
        with temporary.open("rb") as stream:
            parquet = pq.ParquetFile(stream)
            if parquet.metadata.num_rows != sum(counts.values()):
                raise gate.ValidationError("Parquet satır doğrulaması başarısız.")
            for i in range(parquet.metadata.num_row_groups):
                group = parquet.metadata.row_group(i)
                if any(group.column(c).compression != "ZSTD" for c in range(group.num_columns)):
                    raise gate.ValidationError("Parquet sıkıştırma doğrulaması başarısız.")
            for batch in parquet.iter_batches(batch_size=BATCH_ROWS):
                for row in batch.to_pylist():
                    observed.update(canonical(row) + b"\n")
        if expected.digest() != observed.digest():
            raise gate.ValidationError("Parquet içerik doğrulaması başarısız.")
        with temporary.open("rb") as stream:
            artifact_sha = hashlib.file_digest(stream, "sha256").hexdigest()
        os.link(temporary, output_path)  # Atomic no-clobber: never replace an existing file.
    finally:
        temporary.unlink()
    return counts, artifact_sha


def main():
    parser = argparse.ArgumentParser(description="Onaylı Türkçe veri setini yerel Parquet/ZSTD dosyasına hazırla")
    parser.add_argument("input", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--allow-license", required=True, action="append")
    gate.add_language_option(parser)
    args = parser.parse_args()
    try:
        import pyarrow as pa
        import pyarrow.parquet as pq
    except ImportError:
        print("Model Factory ortamında PyArrow gerekli.", file=sys.stderr)
        return 2
    try:
        counts, artifact_sha = prepare(args.input, args.output, set(args.allow_license), pa, pq,
                                       languages=args.allow_language)
    except gate.ValidationError as exc:
        print(exc, file=sys.stderr)
        return 2
    except (OSError, pa.ArrowException):
        print("Girdi okunamadı veya güvenli Parquet çıktısı yazılamadı.", file=sys.stderr)
        return 2
    print(json.dumps({"status": "dataset_prepared", "sha256": artifact_sha, "split_counts": counts}, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
