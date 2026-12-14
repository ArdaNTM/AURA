"""Bind a reviewed comparison to one on-disk GGUF and one evaluation recipe."""
from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import os
from pathlib import Path
import stat
import sys

import compare_evaluation as evaluation
import dataset_manifest as gate
import inspect_gguf as gguf

BINDING_SCHEMA = "aura.reviewed-model-evaluation.v1"
PROFILE_SCHEMA = "aura.model-evaluation-profile.v1"
JSON_LIMIT = 8192
SHA_KEYS = {
    "cases_sha256", "baseline_verdict_sha256", "candidate_verdict_sha256",
    "baseline_artifact_sha256", "candidate_gguf_sha256", "profile_sha256",
}


def pinned_object(path: Path, expected: str) -> dict:
    if not gate.exact(expected, gate.SHA):
        raise gate.ValidationError("Girdi özeti 64 küçük onaltılık basamak olmalı.")
    descriptor = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    with os.fdopen(descriptor, "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or not 1 <= info.st_size <= JSON_LIMIT:
            raise gate.ValidationError("İnceleme belgesi normal, sınırlı bir dosya olmalı.")
        payload = stream.read(JSON_LIMIT + 1)
    if len(payload) != info.st_size or not hmac.compare_digest(hashlib.sha256(payload).hexdigest(), expected):
        raise gate.ValidationError("İnceleme belgesi sabitlenmiş özetiyle eşleşmiyor.")
    try:
        result = json.loads(payload.decode("utf-8"), object_pairs_hook=gate.unique_object)
    except (UnicodeError, ValueError, RecursionError):
        raise gate.ValidationError("İnceleme belgesi geçersiz.") from None
    if not isinstance(result, dict):
        raise gate.ValidationError("İnceleme belgesi bir JSON nesnesi olmalı.")
    return result


def checked_binding(path: Path, digest: str) -> dict:
    binding = pinned_object(path, digest)
    if (set(binding) != SHA_KEYS | {"schema", "quantization", "reviewed"}
            or binding["schema"] != BINDING_SCHEMA or binding["reviewed"] is not True
            or not all(gate.exact(binding[key], gate.SHA) for key in SHA_KEYS)
            or not isinstance(binding["quantization"], str) or binding["quantization"] not in gguf.QUANTS
            or binding["baseline_artifact_sha256"] == binding["candidate_gguf_sha256"]):
        raise gate.ValidationError("Onaylı değerlendirme bağlama kaydı geçersiz.")
    return binding


def check_profile(path: Path, digest: str) -> None:
    result = pinned_object(path, digest)
    bounds = {"seed": (0, 2**32 - 1), "context_tokens": (512, 131_072),
              "max_output_tokens": (1, 8192), "temperature_milli": (0, 2000),
              "top_p_milli": (1, 1000), "top_k": (1, 256)}
    if (set(result) != set(bounds) | {"schema", "runner_sha256", "prompt_template_sha256"}
            or result["schema"] != PROFILE_SCHEMA
            or not all(gate.exact(result[key], gate.SHA) for key in ("runner_sha256", "prompt_template_sha256"))
            or not all(type(result[key]) is int and low <= result[key] <= high
                       for key, (low, high) in bounds.items())
            or result["max_output_tokens"] >= result["context_tokens"]):
        raise gate.ValidationError("Ortak değerlendirme profili geçersiz.")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="İncelenen Türkçe hükümleri tam GGUF ve çalışma profiline bağla.")
    for key in ("binding", "profile", "gguf", "cases", "baseline", "candidate"):
        parser.add_argument("--" + key, type=Path, required=True)
    parser.add_argument("--binding-sha256", required=True, help="Güvenilir ayrı inceleme kaydından alınmalıdır.")
    parser.add_argument("--max-mib", type=int, default=6144)
    args = parser.parse_args(argv)
    if not 1 <= args.max_mib <= gguf.FILE_LIMIT // 1024**2:
        parser.error("--max-mib 1–16384 aralığında olmalı.")
    try:
        binding = checked_binding(args.binding, args.binding_sha256)
        check_profile(args.profile, binding["profile_sha256"])
        result = evaluation.compare(
            evaluation.pinned_rows(args.cases, binding["cases_sha256"], "cases"),
            evaluation.pinned_rows(args.baseline, binding["baseline_verdict_sha256"], "verdicts"),
            evaluation.pinned_rows(args.candidate, binding["candidate_verdict_sha256"], "verdicts"),
        )
        model = gguf.inspect(args.gguf, binding["candidate_gguf_sha256"], binding["quantization"], args.max_mib)
    except (AttributeError, OSError, OverflowError):
        print("Linux/WSL değerlendirme girdisi güvenli biçimde okunamadı.", file=sys.stderr)
        return 2
    except (gate.ValidationError, gguf.Invalid) as exc:
        print(exc, file=sys.stderr)
        return 2
    result.update(
        scope="pinned_candidate_bytes_profile_and_reviewed_verdicts_no_model_execution",
        binding_sha256=args.binding_sha256,
        candidate_gguf_sha256=model["sha256"],
        candidate_quantization=model["quantization_label"],
        profile_sha256=binding["profile_sha256"],
        declared_baseline_artifact_sha256=binding["baseline_artifact_sha256"],
    )
    print(json.dumps(result, sort_keys=True))
    return 3 if result["status"] == "review_required" else 0


if __name__ == "__main__":
    sys.exit(main())
