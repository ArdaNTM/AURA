"""Optional pretokenized input cache. Never used as dataset authorization."""
import hashlib
import importlib.metadata
import json
import os
import re
import stat
import tempfile

import dataset_manifest as gate

LIMIT = 48 * 1024 * 1024


def digest(payload):
    return hashlib.sha256(payload).hexdigest()


def encode(payload):
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def identity(args, tokenizer, encoder, helper):
    return {
        "format": "aura-pretoken-v1", "revision": args.revision,
        "dataset_sha256": args.dataset_sha256, "licenses": sorted(set(args.allow_license)),
        **gate.language_receipt(getattr(args, "allow_language", None)),
        "context": args.max_length, "encoder": digest(encoder), "label_helper": digest(helper),
        "tokenizer_backend": digest(tokenizer.backend_tokenizer.to_str().encode()),
        "template": digest(encode(tokenizer.chat_template)),
        "special_tokens": tokenizer.all_special_ids,
        "versions": {name: importlib.metadata.version(name)
                     for name in ("transformers", "tokenizers", "Jinja2")},
    }


def private_parent(path):
    info = path.parent.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise gate.ValidationError("Ön token dizini kullanıcıya özel olmalı.")


def records(path, sha, expected):
    private_parent(path)
    if not isinstance(sha, str) or not re.fullmatch(r"[a-f0-9]{64}", sha):
        raise gate.ValidationError("Ön token için beklenen SHA-256 zorunlu.")
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
        info = os.fstat(stream.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                or info.st_nlink != 1 or info.st_mode & 0o077 or info.st_size > LIMIT):
            raise gate.ValidationError("Ön token dosyası özel, tek bağlantılı ve boyut sınırında olmalı.")
        body = stream.read(LIMIT + 1)
    if len(body) != info.st_size or digest(body) != sha:
        raise gate.ValidationError("Ön token SHA-256 eşleşmiyor.")
    payload = json.loads(body)
    if not isinstance(payload, dict) or set(payload) != {"identity", "rows"} or payload["identity"] != expected:
        raise gate.ValidationError("Ön token kaynak kimliği eşleşmiyor.")
    if not isinstance(payload["rows"], list):
        raise gate.ValidationError("Ön token satırları geçersiz.")
    return iter(payload["rows"])


def write(path, key, rows):
    private_parent(path)
    body = encode({"identity": key, "rows": rows})
    if len(body) > LIMIT:
        raise gate.ValidationError("Ön token çıktısı boyut sınırını aştı.")
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stage:
        name = stage.name
        try:
            stage.write(body)
            stage.flush()
            os.fsync(stage.fileno())
            os.link(name, path)  # Atomic, no replacement.
        finally:
            os.unlink(name)
    return digest(body)


def row_digest(messages):
    return digest(encode(messages))


def select(record, split, messages):
    if (not isinstance(record, list) or len(record) != 4
            or record[:2] != [split, row_digest(messages)]
            or not isinstance(record[2], list) or not isinstance(record[3], list)):
        raise gate.ValidationError("Ön token satır sırası veya içeriği eşleşmiyor.")
    return record[2], record[3]
