"""Combine separately reviewed Turkish verdicts; never run either model."""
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

MAX_ROWS = 5_000
MAX_LINE = 1024
FIELDS = {
    "cases": {"id", "lang", "split", "approved", "privacy_reviewed", "critical"},
    "verdicts": {"id", "passed"},
}


def pinned_rows(path: Path, expected: str, kind: str) -> dict[str, bool]:
    if not gate.exact(expected, gate.SHA):
        raise gate.ValidationError("Girdi özeti 64 küçük onaltılık basamak olmalı.")
    initial = path.lstat()
    if not stat.S_ISREG(initial.st_mode):
        raise gate.ValidationError("Girdi normal bir dosya olmalı.")
    digest = hashlib.sha256()
    rows: dict[str, bool] = {}
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_NONBLOCK", 0)
                 | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0))
    with os.fdopen(fd, "rb") as stream:
        opened = os.fstat(stream.fileno())
        if not stat.S_ISREG(opened.st_mode) or not os.path.samestat(initial, opened):
            raise gate.ValidationError("Değerlendirme dosyası açılırken değişti.")
        while raw := stream.readline(MAX_LINE + 1):
            if len(raw) > MAX_LINE or len(rows) == MAX_ROWS:
                raise gate.ValidationError("Değerlendirme girdi sınırı aşıldı.")
            digest.update(raw)
            try:
                row = json.loads(raw.decode("utf-8"), object_pairs_hook=gate.unique_object)
            except (UnicodeError, ValueError, RecursionError):
                raise gate.ValidationError("Geçersiz değerlendirme satırı.") from None
            if (not isinstance(row, dict) or set(row) != FIELDS[kind]
                    or not gate.exact(row["id"], gate.ID) or row["id"] in rows):
                raise gate.ValidationError("Değerlendirme alanı veya kimliği geçersiz.")
            if kind == "cases":
                if (row["lang"] != "tr" or row["split"] != "test" or
                        row["approved"] is not True or row["privacy_reviewed"] is not True or
                        type(row["critical"]) is not bool):
                    raise gate.ValidationError("Yalnızca onaylı Türkçe test kümesi kabul edilir.")
                rows[row["id"]] = row["critical"]
            else:
                if type(row["passed"]) is not bool:
                    raise gate.ValidationError("Hüküm açıkça true veya false olmalı.")
                rows[row["id"]] = row["passed"]
    if not rows or not hmac.compare_digest(digest.hexdigest(), expected):
        raise gate.ValidationError("Girdi boş veya sabitlenmiş özetiyle eşleşmiyor.")
    return rows


def compare(cases: dict[str, bool], baseline: dict[str, bool], candidate: dict[str, bool]) -> dict[str, object]:
    if cases.keys() != baseline.keys() or cases.keys() != candidate.keys():
        raise gate.ValidationError("Her iki hüküm dosyası da aynı test kümesini eksiksiz kapsamalı.")
    if not any(cases.values()):
        raise gate.ValidationError("Test kümesi en az bir kritik vaka içermeli.")
    gains = sum(candidate[key] and not baseline[key] for key in cases)
    losses = sum(baseline[key] and not candidate[key] for key in cases)
    critical_failed = sum(cases[key] and not candidate[key] for key in cases)
    status = "review_required" if losses or critical_failed else "no_observed_regression"
    return {
        "schema_version": 1,
        "scope": "provided_review_verdicts_only_no_model_execution",
        "status": status, "cases": len(cases), "critical_cases": sum(cases.values()),
        "baseline_passed": sum(baseline.values()), "candidate_passed": sum(candidate.values()),
        "improvements": gains, "regressions": losses, "candidate_critical_failed": critical_failed,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description="Türkçe test hükümlerini çevrimdışı karşılaştır.")
    for key in ("cases", "baseline", "candidate"):
        parser.add_argument("--" + key, type=Path, required=True)
        parser.add_argument("--" + key + "-sha256", required=True)
    args = parser.parse_args(argv)
    try:
        cases = pinned_rows(args.cases, args.cases_sha256, "cases")
        baseline = pinned_rows(args.baseline, args.baseline_sha256, "verdicts")
        candidate = pinned_rows(args.candidate, args.candidate_sha256, "verdicts")
        result = compare(cases, baseline, candidate)
    except OSError:
        print("Değerlendirme girdisi okunamadı.", file=sys.stderr)
        return 2
    except gate.ValidationError as e:
        print(e, file=sys.stderr)
        return 2
    result["input_sha256"] = {key: getattr(args, key + "_sha256") for key in ("cases", "baseline", "candidate")}
    print(json.dumps(result, sort_keys=True))
    return 3 if result["status"] == "review_required" else 0


if __name__ == "__main__":
    sys.exit(main())
