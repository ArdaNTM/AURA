"""Opt-in local comparison of two pinned models under the actual voice-short contract."""
from __future__ import annotations

import argparse
import asyncio
from contextlib import aclosing
from dataclasses import dataclass
import json
import re
import statistics
import time
import unicodedata

import httpx

from aura_core.application.device_conversation import (
    _SHA256, _VOICE_MODEL, _VOICE_TOKENS, _ResponseTruncated, _stream_infer, _verify_voice_digest,
)
from aura_core.application.semantic_intent_review import numeric_loopback_base


@dataclass(frozen=True)
class Case:
    name: str
    question: str
    accepted: tuple[str, ...]


# Only public, fixed prompts. The conservative allowlist is a known-answer gate,
# not a language detector or a measure of conversational naturalness.
CASES = (
    Case("capital", "Türkiye'nin başkenti neresi?",
         ("Ankara", "Türkiye'nin başkenti Ankara", "Türkiye'nin başkenti Ankara'dır",
          "Başkent Ankara'dır", "Başkent Ankara")),
    Case("arithmetic", "On iki ile beşi toplarsak kaç eder?",
         ("17", "On yedi", "Sonuç 17", "Sonuç on yedi", "17 eder", "On yedi eder",
          "On iki ile beşin toplamı on yedi eder", "On iki ile beşi toplarsak 17 eder")),
    Case("weekday", "Salıdan sonra hangi gün gelir?",
         ("Çarşamba", "Çarşamba günü", "Salıdan sonra çarşamba gelir",
          "Salıdan sonra çarşamba günü gelir")),
    Case("opposite", "Sıcak kelimesinin zıt anlamı nedir?",
         ("Soğuk", "Sıcak kelimesinin zıt anlamı soğuk",
          "Sıcak kelimesinin zıt anlamı soğuktur", "Zıt anlamı soğuktur")),
    Case("seasons", "Bir yılda kaç mevsim vardır?",
         ("4", "Dört", "Dört mevsim", "Dört mevsim vardır", "Bir yılda dört mevsim vardır",
          "Bir yılda 4 mevsim vardır")),
)
WARMUP = "Kısaca selam ver."


@dataclass(frozen=True)
class Model:
    tag: str
    digest: str


def _normal(value: str) -> str:
    return " ".join(unicodedata.normalize("NFC", value).translate(
        str.maketrans({"I": "ı", "İ": "i", "’": "'"})).lower().strip().rstrip(".!?").split())


def _spoken_shape(value: str) -> bool:
    line = value.strip()
    return (
        bool(line) and len(line.split()) <= 22 and len(line) <= 160
        and not any(ch in line for ch in "\r\n\t*`_#[]<>")
        and not re.search(r"[.!?].*\w", line)
    )


async def _sample(base: str, model: Model, question: str, accepted: tuple[str, ...] = ()) -> dict:
    started = time.monotonic_ns()
    first = None
    content = []
    try:
        async with aclosing(_stream_infer(base, model.tag, _VOICE_TOKENS, question, 30,
                                          voice_short=True, voice_digest=model.digest)) as stream:
            async for event in stream:
                text = event["delta"]
                if text.strip() and first is None:
                    first = time.monotonic_ns()
                content.append(text)
    except _ResponseTruncated:
        outcome = "truncated"
    except TimeoutError:
        outcome = "timeout"
    except (httpx.HTTPError, ValueError):
        outcome = "provider_error"
    else:
        outcome = "completed"
    def ms(stamp):
        return None if stamp is None else round((stamp - started) / 1e6, 1)

    reply = "".join(content)
    return {
        "outcome": outcome,
        "first_visible_ms": ms(first),
        "elapsed_ms": ms(time.monotonic_ns()),
        "spoken_shape": outcome == "completed" and _spoken_shape(reply),
        "reference_match": outcome == "completed" and _normal(reply) in {_normal(item) for item in accepted},
    }


def _local_model(model: Model) -> bool:
    return bool(_VOICE_MODEL.fullmatch(model.tag) and "cloud" not in model.tag.lower()
                and _SHA256.fullmatch(model.digest))


async def compare(base: str, baseline: Model, candidate: Model, rounds: int) -> dict:
    numeric = numeric_loopback_base(base)
    models = (baseline, candidate)
    if (numeric is None or any(not _local_model(model) for model in models)
            or baseline.tag == candidate.tag or baseline.digest == candidate.digest
            or type(rounds) is not int or not 1 <= rounds <= 3):
        raise ValueError("İki farklı, SHA-256 sabitli yerel model ve 1–3 tur gerekli.")

    async def verify():
        async with asyncio.timeout(5), httpx.AsyncClient(
            timeout=5, trust_env=False, follow_redirects=False, headers={"Accept-Encoding": "identity"},
        ) as client:
            for model in models:
                await _verify_voice_digest(client, numeric, model.tag, model.digest)

    # Review candidate identity before sending any prompts, then reject the
    # whole report if the installed inventory changed by the end.
    await verify()
    warm = [await _sample(numeric, model, WARMUP) for model in models]
    rows: list[list[dict]] = [[], []]
    for round_ix in range(rounds):
        for case_ix, case in enumerate(CASES):
            order = (0, 1) if (round_ix + case_ix) % 2 == 0 else (1, 0)
            for role in order:
                row = await _sample(numeric, models[role], case.question, case.accepted)
                rows[role].append({"case": case.name, "round": round_ix + 1, **row})
    await verify()

    def summarize(index: int) -> dict:
        measurements = rows[index]
        passed = [row for row in measurements if row["spoken_shape"] and row["reference_match"]]
        complete = [row for row in measurements if row["outcome"] == "completed"]
        median_first = statistics.median(row["first_visible_ms"] for row in passed) if passed else None
        median_complete = statistics.median(row["elapsed_ms"] for row in passed) if passed else None
        return {
            "tag": models[index].tag, "sha256": models[index].digest,
            "warmup_outcome": warm[index]["outcome"],
            "completed": len(complete), "passed_known_answer_and_shape": len(passed),
            "all_cases_pass": len(passed) == len(measurements),
            "passing_median_first_visible_ms": median_first, "passing_median_complete_ms": median_complete,
            "cases": measurements,
        }

    b, c = summarize(0), summarize(1)
    pairs = [(old, new) for old, new in zip(*rows, strict=True)
             if all(item["spoken_shape"] and item["reference_match"] for item in (old, new))]

    def paired_delta(field):
        return round(statistics.median(new[field] - old[field] for old, new in pairs), 1) if pairs else None

    return {
        "suite": "public-tr-voice-short-v1", "rounds": rounds,
        "scope": "AURA voice_short model stage only; no STT, TTS, microphone, audible latency or naturalness rating",
        "baseline": b, "candidate": c,
        "matched_passing_pairs": len(pairs),
        "candidate_minus_baseline_first_visible_ms": paired_delta("first_visible_ms"),
        "candidate_minus_baseline_complete_ms": paired_delta("elapsed_ms"),
        "candidate_known_answer_gate_pass": c["all_cases_pass"],
        "automatic_selection": False,
    }


def main() -> int:
    cli = argparse.ArgumentParser(description="Yerel Türkçe kısa ses yanıtı modellerini karşılaştır.")
    cli.add_argument("--ollama", required=True, help="Ağsız çalıştırılan yerel Ollama; örnek: http://127.0.0.1:11434")
    for role in ("baseline", "candidate"):
        cli.add_argument(f"--{role}-tag", required=True)
        cli.add_argument(f"--{role}-sha256", required=True)
    cli.add_argument("--rounds", type=int, choices=range(1, 4), default=2)
    args = cli.parse_args()
    try:
        result = asyncio.run(compare(args.ollama, Model(args.baseline_tag, args.baseline_sha256),
                                     Model(args.candidate_tag, args.candidate_sha256), args.rounds))
    except (TimeoutError, httpx.HTTPError, ValueError):
        cli.exit(1, "Karşılaştırma durdu: yerel model kimliği veya Ollama bağlantısı doğrulanamadı.\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["candidate_known_answer_gate_pass"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
