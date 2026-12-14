"""Offline gate for dataset metadata only; does not read training examples."""
import argparse
from collections import Counter
import json
from pathlib import Path
import re
import sys

MAX_LINE = 4096
MAX_ROWS = 100_000
ID = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,95}", re.ASCII)
LICENSE = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9.+-]{0,63}", re.ASCII)
SHA = re.compile(r"[a-f0-9]{64}", re.ASCII)
LANGUAGES = frozenset({"tr", "en", "de", "es", "fr", "it", "pt"})
DEFAULT_LANGUAGES = frozenset({"tr"})
SPLITS = {"train", "validation", "test", "calibration"}
REQUIRED = {
    "id", "source_id", "group_id", "license", "approved",
    "privacy_reviewed", "split", "lang", "content_sha256",
}


class ValidationError(ValueError):
    pass


def exact(value, pattern):
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValidationError("Tekrarlanan JSON alanı.")
        result[key] = value
    return result


def rows_from(path):
    with path.open("rb") as stream:
        index = 0
        while raw := stream.readline(MAX_LINE + 1):
            index += 1
            if len(raw) > MAX_LINE:
                raise ValidationError(f"Satır {index}: boyut sınırı aşıldı.")
            try:
                yield json.loads(raw.decode("utf-8"), object_pairs_hook=unique_object)
            except (UnicodeError, ValueError, RecursionError):
                raise ValidationError(f"Satır {index}: geçersiz JSON.") from None


def allowed_languages(values=None):
    if values is None:
        return DEFAULT_LANGUAGES
    if (not isinstance(values, (list, tuple, set, frozenset)) or not values
            or not all(type(v) is str and v in LANGUAGES for v in values)):
        raise ValidationError("Dil izni yalnız tr, en, de, es, fr, it, pt kodlarını kabul eder.")
    return frozenset(values)


def add_language_option(parser):
    parser.add_argument("--allow-language", action="append", choices=sorted(LANGUAGES),
                        help="İzinli dil kodu (tekrarlanabilir; verilmezse yalnız tr).")


def language_receipt(values=None):
    languages = allowed_languages(values)
    return {} if languages == DEFAULT_LANGUAGES else {"languages": sorted(languages)}


def receipt_languages(identity):
    if "languages" not in identity:
        return None
    options = identity["languages"]
    if type(options) is not list or language_receipt(options).get("languages") != options:
        raise ValidationError("Çalışma dil izinleri kanonik değil.")
    return options


def validate(rows, allowed, *, languages=None):
    languages = allowed_languages(languages)
    if not allowed or any(
        not exact(x, LICENSE) or x.upper() in {"NONE", "NOASSERTION", "UNKNOWN", "UNLICENSED"}
        for x in allowed
    ):
        raise ValidationError("Açık bir izinli lisans kimliği listesi gerekiyor.")
    ids, hashes, groups = set(), set(), {}
    counts = Counter()
    for index, row in enumerate(rows, 1):
        if index > MAX_ROWS:
            raise ValidationError("Kayıt sayısı sınırı aşıldı.")
        if not isinstance(row, dict) or set(row) != REQUIRED:
            raise ValidationError(f"Satır {index}: meta veri alanları geçersiz.")
        if not all(exact(row[key], ID) for key in ("id", "source_id", "group_id")):
            raise ValidationError(f"Satır {index}: kimlik biçimi geçersiz.")
        split, sha = row["split"], row["content_sha256"]
        if not isinstance(split, str) or split not in SPLITS or not isinstance(row["lang"], str) or row["lang"] not in languages or not exact(sha, SHA):
            raise ValidationError(f"Satır {index}: küme, dil veya SHA-256 geçersiz.")
        if not exact(row["license"], LICENSE) or row["license"] not in allowed:
            raise ValidationError(f"Satır {index}: lisans izin listesinde değil.")
        if row["approved"] is not True or row["privacy_reviewed"] is not True:
            raise ValidationError(f"Satır {index}: eğitim onayı ve gizlilik incelemesi gerekli.")
        if row["id"] in ids or sha in hashes:
            raise ValidationError(f"Satır {index}: aynı kayıt veya içerik özeti tekrar ediyor.")
        group = row["group_id"]
        if group in groups and groups[group] != split:
            raise ValidationError(f"Satır {index}: grup birden fazla kümeye sızıyor.")
        ids.add(row["id"])
        hashes.add(sha)
        groups[group] = split
        counts[split] += 1
    if not counts:
        raise ValidationError("Manifest boş.")
    return dict(counts)


def main():
    parser = argparse.ArgumentParser(description="Yerel eğitim meta verisini denetle")
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--allow-license", required=True, action="append")
    add_language_option(parser)
    args = parser.parse_args()
    try:
        counts = validate(rows_from(args.manifest), set(args.allow_license), languages=args.allow_language)
    except OSError:
        print("Manifest açılamadı.", file=sys.stderr)
        return 2
    except ValidationError as error:
        print(error, file=sys.stderr)
        return 2
    print(json.dumps({"status": "metadata_pass", "split_counts": counts}, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
