"""One local text job or a fixed operator benchmark on a pinned Ollama GPU model."""
from __future__ import annotations

import argparse
import hmac
import http.client
import json
import re
import signal
import sys
import time

TAG = re.compile(r"[a-z0-9][a-z0-9._-]{0,62}:[a-z0-9][a-z0-9._-]{0,62}", re.ASCII)
FACTORY_TAG = re.compile(r"aura-local:[0-9a-f]{64}-q[45]_k_m", re.ASCII)
SHA = re.compile(r"[0-9a-f]{64}", re.ASCII)
INPUT_LIMIT = 8192
OUTPUT_LIMIT = 256 * 1024
MIB = 1024 ** 2
UNBOUNDED_VRAM_MIB = 1024 * 1024
BENCHMARK_CASES = (
    ("baskent", "Türkiye'nin başkenti neresidir? Yalnız şehir adıyla yanıt ver.", "ankara"),
    ("toplama", "Yedi ile beşin toplamı kaçtır? Yalnız rakamla yanıt ver.", "12"),
    ("zit-anlam", "Soğuk sözcüğünün zıttı nedir? Yalnız bir sözcükle yanıt ver.", "sıcak"),
)


class WorkerError(ValueError):
    """Fixed diagnostic, never model or prompt content."""


def allowed_model_tag(value):
    # The only exception to the 63-character component limit is the exact
    # content-addressed alias produced by the Model Factory release registry.
    return ((TAG.fullmatch(value) is not None or FACTORY_TAG.fullmatch(value) is not None)
            and "cloud" not in re.split(r"[:._-]", value))


def unique_pairs(items):
    obj = {}
    for key, value in items:
        if key in obj:
            raise WorkerError("Tekrarlı JSON alanı.")
        obj[key] = value
    return obj


def number(low, high):
    def parse(value):
        try:
            n = int(value)
        except ValueError:
            raise argparse.ArgumentTypeError("Tam sayı gerekli.") from None
        if not low <= n <= high:
            raise argparse.ArgumentTypeError(f"Sınır {low}–{high}.")
        return n
    return parse


def job(stream):
    raw = stream.read(INPUT_LIMIT + 1)
    if not 0 < len(raw) <= INPUT_LIMIT:
        raise WorkerError("İstek boş ya da çok uzun.")
    data = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_pairs)
    if not isinstance(data, dict) or set(data) != {"message"} or not isinstance(data["message"], str):
        raise WorkerError("Yalnız message alanı içeren tek bir metin isteği bekleniyor.")
    text = data["message"].strip()
    if not text or len(text.encode("utf-8")) > 4096 or any(ord(c) < 32 and c not in "\t\r\n" for c in text):
        raise WorkerError("İstek metni sınır dışında.")
    return text


def model_row(payload, tag, digest, *, missing=False):
    models = payload.get("models")
    if not isinstance(models, list):
        raise WorkerError("Yerel Ollama modeli bildirilemedi.")
    matches = [item for item in models if isinstance(item, dict) and item.get("name") == tag]
    if not matches and missing:
        return None
    if len(matches) != 1:
        raise WorkerError("Sabit model etiketi benzersiz olarak bulunamadı.")
    row = matches[0]
    declared = row.get("digest")
    details = row.get("details")
    if (not isinstance(declared, str) or not hmac.compare_digest(declared.removeprefix("sha256:"), digest)
            or not isinstance(details, dict) or details.get("format") != "gguf"
            or any(item.get(key) not in (None, "") for item in (row, details)
                   for key in ("remote_model", "remote_host", "remote_model_id"))):
        raise WorkerError("Yerel GGUF modeli veya bağımsız özeti doğrulanamadı.")
    return row


class Client:
    def __init__(self, port, deadline):
        self.port = port
        self.deadline = deadline

    def request(self, method, path, body=None):
        if (method, path) not in {("GET", "/api/tags"), ("GET", "/api/ps"), ("POST", "/api/chat")}:
            raise WorkerError("İşlem desteklenmiyor.")
        remaining = self.deadline - time.monotonic()
        if remaining <= 0:
            raise WorkerError("Yerel iş zaman sınırını aştı.")
        # Direct literal loopback only; http.client has no proxies/redirects.
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=min(remaining, 6))
        try:
            headers = {"Accept": "application/json"}
            data = None
            if body is not None:
                headers["Content-Type"] = "application/json"
                data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            conn.request(method, path, body=data, headers=headers)
            if conn.sock is not None:
                conn.sock.settimeout(max(.001, self.deadline - time.monotonic()))
            response = conn.getresponse()
            if response.status != 200 or response.headers.get_content_type() != "application/json":
                raise WorkerError("Yerel Ollama beklenen JSON yanıtını vermedi.")
            if response.length is not None and response.length > OUTPUT_LIMIT:
                raise WorkerError("Yerel Ollama yanıtı çok büyük.")
            content = response.read(OUTPUT_LIMIT + 1)
            if len(content) > OUTPUT_LIMIT:
                raise WorkerError("Yerel Ollama yanıtı çok büyük.")
            result = json.loads(content.decode("utf-8"), object_pairs_hook=unique_pairs)
            if not isinstance(result, dict):
                raise WorkerError("Yerel Ollama geçerli bir JSON nesnesi vermedi.")
            return result
        finally:
            conn.close()


def running_usage(args, client):
    row = model_row(client.request("GET", "/api/ps"), args.model, args.digest, missing=True)
    if row is None:
        return 0, None
    size = row.get("size_vram")
    if type(size) is not int or not 0 <= size <= 1024 ** 4:
        raise WorkerError("Ollama GPU bellek miktarı doğrulanamadı.")
    return size, row.get("context_length")


def verify_loaded_context(args, context):
    # A finite ceiling only approves an already-resident runtime profile.
    # An Ollama num_ctx change can reload a model and invalidate the sampled
    # VRAM before producing text. Old servers with no effective-context
    # metadata cannot verify a finite profile.
    if args.max_vram_mib != UNBOUNDED_VRAM_MIB and (type(context) is not int or context != args.context):
        raise WorkerError("Sabit VRAM tavanında Ollama'nın yüklü bağlamı onaylanan bağlamla eşleşmeli.")


def model_pin(args, client):
    model_row(client.request("GET", "/api/tags"), args.model, args.digest)


def local_options(args):
    return {"model": args.model, "stream": False, "keep_alive": "2m",
            "options": {"num_ctx": args.context, "num_predict": args.max_tokens, "temperature": 0.0}}


def admit(args, client):
    model_pin(args, client)
    before, context = running_usage(args, client)
    if before < args.min_vram_mib * MIB and args.warmup:
        # Never pass actual user content before verifying GPU residency.
        warm = client.request("POST", "/api/chat", {**local_options(args), "messages": []})
        if warm.get("done") is not True or warm.get("model") != args.model or warm.get("done_reason") != "load":
            raise WorkerError("Modelin yükleme yanıtı doğrulanamadı.")
        model_pin(args, client)
        before, context = running_usage(args, client)
    if before < args.min_vram_mib * MIB:
        raise WorkerError("Yeterli GPU belleği bildirilmedi; kullanıcı metni gönderilmedi.")
    if before > args.max_vram_mib * MIB:
        raise WorkerError("GPU bellek üst sınırı aşıldı; kullanıcı metni gönderilmedi.")
    verify_loaded_context(args, context)
    return before


def valid_budgets(args):
    return (args.max_tokens < args.context and args.min_vram_mib <= args.max_vram_mib
            and (not getattr(args, "warmup", False) or args.max_vram_mib == UNBOUNDED_VRAM_MIB))


def verify_reported_tokens(result, args):
    total = 0
    for name, ceiling in (("prompt_eval_count", args.context), ("eval_count", args.max_tokens)):
        if name in result:
            observed = result[name]
            if type(observed) is not int or not 0 <= observed <= ceiling:
                raise WorkerError("Modelin bildirdiği token sınırı aşıldı; yanıt yayımlanmadı.")
            total += observed
    if total > args.context:
        raise WorkerError("Modelin bildirdiği toplam bağlam sınırı aşıldı; yanıt yayımlanmadı.")


def work(args, text, client, *, benchmark_sample=None):
    before = admit(args, client)
    started = time.monotonic_ns() if benchmark_sample is not None else None
    result = client.request("POST", "/api/chat", {
        **local_options(args), "messages": [{"role": "user", "content": text}],
    })
    elapsed_ns = time.monotonic_ns() - started if started is not None else None
    message = result.get("message")
    if (result.get("model") != args.model or result.get("done") is not True
            or result.get("done_reason") not in {"stop", "length"} or not isinstance(message, dict)
            or message.get("role") != "assistant" or message.get("tool_calls")
            or not isinstance(message.get("content"), str) or not message["content"].strip()
            or len(message["content"].encode("utf-8")) > 32768):
        raise WorkerError("Modelin tamamlanmış metin yanıtı doğrulanamadı.")
    verify_reported_tokens(result, args)
    model_pin(args, client)
    after, context = running_usage(args, client)
    if not args.min_vram_mib * MIB <= after <= args.max_vram_mib * MIB:
        raise WorkerError("GPU bellek doğrulaması değişti; yanıt yayımlanmadı.")
    verify_loaded_context(args, context)
    if benchmark_sample is not None:
        benchmark_sample["request_ms"] = round(elapsed_ns / 1_000_000, 3)
        # Optional server counters, distinct from round-trip wall time.
        for field in ("prompt_eval_count", "eval_count"):
            if field in result:
                benchmark_sample[field] = result[field]
    return {"ok": True, "text": message["content"], "finish_reason": result["done_reason"],
            "ollama_reported_gpu_mib": min(before, after) // MIB,
            "ollama_reported_gpu_peak_sample_mib": (max(before, after) + MIB - 1) // MIB}


def benchmark(args, client):
    cases = []
    started = time.monotonic_ns()
    for case, fixed_prompt, expected in BENCHMARK_CASES:
        sample = {"case": case}
        result = work(args, fixed_prompt, client, benchmark_sample=sample)
        answer = result["text"].strip().removesuffix(".").strip()
        # Turkish case handling before casefold (not locale-dependent).
        normalized = answer.translate(str.maketrans("Iİ", "ıi")).casefold()
        cases.append({
            **sample, "exact_expected_answer": result["finish_reason"] == "stop" and normalized == expected,
            "finish_reason": result["finish_reason"],
            "ollama_reported_gpu_mib": result["ollama_reported_gpu_mib"],
            "ollama_reported_gpu_peak_sample_mib": result["ollama_reported_gpu_peak_sample_mib"],
        })
    return {
        "ok": True, "benchmark": "aura-tr-warm-v1", "model": args.model, "model_digest": args.digest,
        "context": args.context, "max_tokens": args.max_tokens, "min_vram_mib": args.min_vram_mib,
        "max_vram_mib": args.max_vram_mib,
        "total_ms": round((time.monotonic_ns() - started) / 1_000_000, 3),
        "median_request_ms": sorted(case["request_ms"] for case in cases)[len(cases) // 2],
        "exact_expected_answers": sum(case["exact_expected_answer"] for case in cases),
        "cases": cases,
    }


def timeout_handler(signum, frame):
    raise WorkerError("Yerel iş zaman sınırını aştı.")


def main(argv=None):
    p = argparse.ArgumentParser(description="Tek bir metin işini GPU kullanımı bildiren sabit yerel Ollama modeline ver.")
    p.add_argument("--model", required=True, help="Ayrıca kurduğun yerel ad:etiket.")
    p.add_argument("--digest", required=True, help="Güvenilir kurulum kaydından bağımsız SHA-256.")
    p.add_argument("--port", type=number(1, 65535), default=11434)
    p.add_argument("--context", type=number(256, 8192), default=2048)
    p.add_argument("--max-tokens", type=number(1, 1024), default=256)
    p.add_argument("--min-vram-mib", type=number(1, UNBOUNDED_VRAM_MIB), default=256)
    p.add_argument("--max-vram-mib", type=number(1, UNBOUNDED_VRAM_MIB), default=UNBOUNDED_VRAM_MIB)
    p.add_argument("--timeout", type=number(1, 120), default=45)
    p.add_argument("--warmup", action="store_true", help="Gerekirse modelin boş mesajla yüklenmesine izin ver.")
    args = p.parse_args(argv)
    if (not allowed_model_tag(args.model) or not SHA.fullmatch(args.digest) or args.digest == "0" * 64
            or not valid_budgets(args)):
        p.error("Sabit bir yerel model etiketi, bağımsız özet ve geçerli bağlam sınırı gerekli.")
    if sys.platform != "linux":
        p.error("Bu işlem sınırlı zamanlayıcılı Linux veya WSL2 çalıştırması gerektirir.")
    previous = signal.signal(signal.SIGALRM, timeout_handler)
    try:
        signal.setitimer(signal.ITIMER_REAL, args.timeout)
        result = work(args, job(sys.stdin.buffer), Client(args.port, time.monotonic() + args.timeout))
    except KeyboardInterrupt:
        print("Yerel iş kesildi.", file=sys.stderr)
        return 130
    except WorkerError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except (OSError, ValueError, RecursionError, http.client.HTTPException):
        print("Yerel GPU işi tamamlanamadı.", file=sys.stderr)
        return 2
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)
    sys.stdout.buffer.write((json.dumps(result, ensure_ascii=False) + "\n").encode("utf-8"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
