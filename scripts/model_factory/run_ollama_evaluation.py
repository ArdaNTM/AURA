"""Run paired known-answer Turkish evaluation against the installed loopback Ollama."""
from __future__ import annotations

import argparse
import hashlib
import hmac
import http.client
import json
import math
import os
from pathlib import Path
import re
import stat
import statistics
import sys
import time
import tempfile
import unicodedata

import compare_evaluation as review
import dataset_manifest as gate
import produce_gguf as produce
from release_registry import checked_transfer, private_dir

CASE_KEYS = review.FIELDS["cases"] | {"prompt", "accepted_answers"}
# Preserve case-sensitive stock variant tags such as qwen3:4b-instruct-2507-q4_K_M.
TAG = re.compile(r"[a-z0-9][a-z0-9._-]{0,62}:[A-Za-z0-9][A-Za-z0-9._-]{0,62}", re.ASCII)
RELEASE_TAG = re.compile(r"aura-local:[0-9a-f]{64}-(?:q4_k_m|q5_k_m)", re.ASCII)
STORE_BLOB = re.compile(
    r"(?:/(?!/)[^\r\n]*|[A-Za-z]:[/\\][^\r\n]*)[/\\]blobs[/\\]sha256[-:]([a-f0-9]{64})", re.ASCII)
MAX_CASES = 256
CASE_BYTES = 2 * 1024 * 1024
RESPONSE_BYTES = 2 * 1024 * 1024
NORMALIZE_TR = str.maketrans({"I": "ı", "İ": "i"})


def normal(answer: str) -> str:
    return " ".join(unicodedata.normalize("NFC", answer).translate(NORMALIZE_TR).lower().split())


def bounded_text(value: object, max_bytes: int) -> bool:
    return (
        isinstance(value, str) and bool(value.strip()) and len(value.encode("utf-8")) <= max_bytes
        and not any(ord(ch) < 32 and ch not in "\t\r\n" for ch in value)
    )


def load_cases(path: Path, expected: str) -> dict:
    if not gate.exact(expected, gate.SHA):
        raise gate.ValidationError("Vaka dosyası için bağımsız SHA-256 gerekli.")
    flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    if not stat.S_ISREG(path.lstat().st_mode):
        raise gate.ValidationError("Vaka dosyası normal dosya olmalı.")
    with os.fdopen(os.open(path, flags), "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or not 1 <= info.st_size <= CASE_BYTES:
            raise gate.ValidationError("Vaka dosyasının boyutu sınır dışında.")
        data = stream.read(CASE_BYTES + 1)
    if len(data) != info.st_size or not hmac.compare_digest(hashlib.sha256(data).hexdigest(), expected):
        raise gate.ValidationError("Vaka dosyası beklenen SHA-256 ile eşleşmedi.")
    rows = {}
    seen_prompts = set()
    for raw in data.splitlines():
        if len(rows) == MAX_CASES or not 1 <= len(raw) <= 8192:
            raise gate.ValidationError("Vaka satırı sınırı aşıldı veya boş satır bulundu.")
        row = json.loads(raw.decode("utf-8"), object_pairs_hook=gate.unique_object)
        if (
            not isinstance(row, dict) or set(row) != CASE_KEYS or not gate.exact(row["id"], gate.ID)
            or row["id"] in rows or row["lang"] != "tr" or row["split"] != "test"
            or row["approved"] is not True or row["privacy_reviewed"] is not True
            or type(row["critical"]) is not bool or not bounded_text(row["prompt"], 4096)
            or not isinstance(row["accepted_answers"], list) or not 1 <= len(row["accepted_answers"]) <= 8
            or not all(bounded_text(answer, 512) for answer in row["accepted_answers"])
        ):
            raise gate.ValidationError("Yalnızca onaylı Türkçe test vakası ve açık beklenen yanıt kabul edilir.")
        prompt = normal(row["prompt"])
        if prompt in seen_prompts:
            raise gate.ValidationError("Aynı değerlendirme istemi birden çok kez kullanılamaz.")
        seen_prompts.add(prompt)
        rows[row["id"]] = (row["critical"], row["prompt"], {normal(x) for x in row["accepted_answers"]})
    if not rows or not any(row[0] for row in rows.values()):
        raise gate.ValidationError("En az bir kritik test vakası gerekli.")
    return rows


class Ollama:
    def __init__(self, port: int, timeout: int):
        self.port = port
        self.timeout = timeout

    def request(self, method: str, path: str, data: dict | None = None) -> dict:
        if (method, path) not in {("GET", "/api/tags"), ("POST", "/api/chat"), ("POST", "/api/show")}:
            raise gate.ValidationError("Bu Ollama işlemi desteklenmiyor.")
        body = json.dumps(data, ensure_ascii=False).encode("utf-8") if data is not None else None
        # HTTPConnection has no system proxy routing or redirect following.
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=self.timeout)
        deadline = time.monotonic() + self.timeout
        try:
            headers = {"Accept": "application/json"}
            if body is not None:
                headers["Content-Type"] = "application/json"
            connection.request(method, path, body=body, headers=headers)
            response = connection.getresponse()
            if response.status != 200 or response.headers.get_content_type() != "application/json":
                raise gate.ValidationError("Yerel Ollama beklenen JSON yanıtını vermedi.")
            if response.length is not None and response.length > RESPONSE_BYTES:
                raise gate.ValidationError("Yerel Ollama yanıtı boyut sınırını aştı.")
            chunks = bytearray()
            while True:
                left = deadline - time.monotonic()
                if left <= 0 or len(chunks) > RESPONSE_BYTES:
                    raise gate.ValidationError("Yerel Ollama yanıtı süre veya boyut sınırını aştı.")
                if connection.sock is not None:
                    connection.sock.settimeout(left)
                raw = response.read1(min(65536, RESPONSE_BYTES + 1 - len(chunks)))
                if not raw:
                    break
                chunks.extend(raw)
            result = json.loads(chunks.decode("utf-8"), object_pairs_hook=gate.unique_object)
            if not isinstance(result, dict):
                raise gate.ValidationError("Yerel Ollama geçerli bir JSON nesnesi vermedi.")
            return result
        finally:
            connection.close()

    def pin(self, expected: dict[str, str]) -> None:
        models = self.request("GET", "/api/tags").get("models")
        if not isinstance(models, list):
            raise gate.ValidationError("Yerel Ollama model listesi okunamadı.")
        for tag, digest in expected.items():
            matching = [m for m in models if isinstance(m, dict) and m.get("name") == tag]
            if len(matching) != 1 or matching[0].get("digest") not in {digest, "sha256:" + digest}:
                raise gate.ValidationError("Kurulu model etiketi ve bağımsız özeti eşleşmedi.")
            model = matching[0]
            details = model.get("details")
            if (
                model.get("remote_model") not in (None, "") or model.get("remote_host") not in (None, "")
                or not isinstance(details, dict) or details.get("format") != "gguf"
            ):
                raise gate.ValidationError("Yalnızca kurulu yerel GGUF kabul edilir; bulut modeli çalıştırılmadı.")

    def confirm_candidate_blob(self, tag: str, expected: str, quantization: str) -> None:
        # Ollama's generated Modelfile exposes its content-addressed FROM
        # model blob (upstream docs/api.md, docs/modelfile.mdx). Only compare
        # the digest; no server-derived filesystem path is opened or emitted.
        shown = self.request("POST", "/api/show", {"model": tag, "verbose": False})
        model_definition, details = shown.get("modelfile"), shown.get("details")
        if (not isinstance(model_definition, str) or not 1 <= len(model_definition) <= 256 * 1024
                or not isinstance(details, dict) or details.get("format") != "gguf"
                or details.get("quantization_level") != quantization
                or shown.get("remote_model") not in (None, "") or shown.get("remote_host") not in (None, "")):
            raise gate.ValidationError("Kurulu aday yerel GGUF nicemleme profiliyle eşleşmedi.")
        directives = [line.strip() for line in model_definition.splitlines()
                      if line.strip() and not line.lstrip().startswith("#")]
        first = directives[0].split(maxsplit=1) if directives else []
        blob = STORE_BLOB.fullmatch(first[1].strip('"')) if len(first) == 2 and first[0] == "FROM" else None
        if (blob is None or not hmac.compare_digest(blob[1], expected)
                or any(line.split(maxsplit=1)[0].upper() in {"ADAPTER", "FROM"} for line in directives[1:])):
            raise gate.ValidationError("Ollama adayının model blob'u sabitlenen GGUF baytlarıyla eşleşmedi.")

    def reply(self, tag: str, prompt: str, options: dict) -> str:
        result = self.request("POST", "/api/chat", {
            "model": tag, "messages": [{"role": "user", "content": prompt}],
            "stream": False, "options": options,
        })
        message = result.get("message")
        if (
            result.get("model") != tag or result.get("done") is not True
            or result.get("done_reason") not in {None, "stop", "length"}
            or not isinstance(message, dict) or message.get("role") != "assistant"
            or not isinstance(message.get("content"), str)
        ):
            raise gate.ValidationError("Yerel Ollama geçerli ve tamamlanmış model yanıtı vermedi.")
        # An output curtailed by the generation limit is a failed case.
        return message["content"] if result.get("done_reason") != "length" else ""


def measure(values: list[float]) -> dict[str, float]:
    return {
        "median_ms": round(statistics.median(values), 1),
        "p95_ms": round(sorted(values)[math.ceil(len(values) * .95) - 1], 1),
    }


def bind_candidate_transfer(args):
    fields = (args.candidate_transfer, args.candidate_transfer_sha256, args.candidate_quantization)
    if all(value is None for value in fields):
        return None
    if any(value is None for value in fields) or not gate.exact(fields[1], gate.SHA):
        raise gate.ValidationError("Aday aktarım dizini, bağımsız manifest SHA-256 ve nicemleme birlikte gerekli.")
    directory, sha, quant = fields
    expected_tag = f"aura-local:{sha}-{quant.lower()}"
    if gate.exact(args.candidate_tag, RELEASE_TAG) and args.candidate_tag != expected_tag:
        raise gate.ValidationError("Sürüm etiketi aday aktarım kimliğiyle eşleşmedi.")
    manifest = checked_transfer(directory, sha, selected=quant)
    candidate = manifest["files"][f"aura-qwen3-4b-{quant}.gguf"]["sha256"]
    return {"candidate_transfer_sha256": sha, "candidate_gguf_sha256": candidate,
            "candidate_quantization": quant}


def publish_disagreements(fd: int, name: str, rows: list[dict]) -> str:
    """Publish a bounded review artifact only after all model pin checks."""
    digest = hashlib.sha256()
    with tempfile.NamedTemporaryFile(prefix=".evaluation-", dir=f"/proc/self/fd/{fd}", delete=False) as file:
        temporary = Path(file.name).name
        try:
            for row in rows:
                line = (json.dumps(row, ensure_ascii=True, sort_keys=True) + "\n").encode("ascii")
                digest.update(line)
                file.write(line)
            file.flush()
            os.fsync(file.fileno())
            os.link(temporary, name, src_dir_fd=fd, dst_dir_fd=fd, follow_symlinks=False)
        finally:
            os.unlink(temporary, dir_fd=fd)
    os.fsync(fd)
    return digest.hexdigest()


def run(args, disagreements=None) -> dict:
    tags = (args.baseline_tag, args.candidate_tag)
    digests = (args.baseline_digest, args.candidate_digest)
    if len(set(tags)) != 2 or len(set(digests)) != 2:
        raise gate.ValidationError("Temel ve aday için farklı etiket ve özet kullan.")
    if (not all(gate.exact(tag, TAG) or gate.exact(tag, RELEASE_TAG) for tag in tags)
            or not all(gate.exact(d, gate.SHA) for d in digests)):
        raise gate.ValidationError("Yerel ad:etiket ve tam SHA-256 değerleri gerekli.")
    cases = load_cases(args.cases, args.cases_sha256)
    if args.max_output_tokens >= args.context:
        raise gate.ValidationError("Yanıt token sınırı bağlamdan küçük olmalı.")
    options = {"seed": args.seed, "num_ctx": args.context, "num_predict": args.max_output_tokens, "temperature": 0}
    transfer = bind_candidate_transfer(args)
    api = Ollama(args.port, args.timeout)
    pins = dict(zip(tags, digests))

    def confirm_candidate():
        if transfer is not None:
            api.confirm_candidate_blob(tags[1], transfer["candidate_gguf_sha256"], transfer["candidate_quantization"])
            api.pin(pins)

    api.pin(pins)
    confirm_candidate()
    verdicts = [{}, {}]
    times = [[], []]
    evaluation_order = args.evaluation_order
    if evaluation_order == "model-major":
        # Keep each model resident for its whole block on an Ollama host
        # that can only load one model at a time. Never load/pull or unload
        # a model explicitly, and re-check both immutable pins per case.
        batches = (((case_id, j),) for j in (0, 1) for case_id in cases)
    else:
        # Alternate who runs first when behavioral/latency balance matters.
        batches = (((case_id, i % 2), (case_id, 1 - i % 2))
                   for i, case_id in enumerate(cases))
    private_replies = {} if disagreements is not None else None
    for requests in batches:
        api.pin(pins)
        for case_id, j in requests:
            _, prompt, accepted = cases[case_id]
            start = time.monotonic()
            reply = api.reply(tags[j], prompt, options)
            times[j].append(1000 * (time.monotonic() - start))
            verdicts[j][case_id] = normal(reply) in accepted
            if private_replies is not None:
                private_replies[case_id, j] = {
                    "passed": verdicts[j][case_id], "reply": reply[:2048],
                    "review_text_truncated": len(reply) > 2048,
                }
        api.pin(pins)
    confirm_candidate()
    if private_replies is not None:
        disagreements.extend({
            "id": case_id, "critical": critical,
            "baseline": private_replies[case_id, 0],
            "candidate": private_replies[case_id, 1],
        } for case_id, (critical, _, _) in cases.items()
          if not all(v[case_id] for v in verdicts))
    result = review.compare({key: value[0] for key, value in cases.items()}, *verdicts)
    if result["candidate_passed"] * 100 < len(cases) * args.min_candidate_pass_percent:
        result["status"] = "review_required"
    result.update({
        "minimum_candidate_pass_percent": args.min_candidate_pass_percent,
        "scope": "installed_loopback_models_known_answer_cases_only",
        "cases_sha256": args.cases_sha256, "baseline_digest": digests[0], "candidate_digest": digests[1],
        "options": options, "evaluation_order": evaluation_order,
        "baseline_full_request": measure(times[0]), "candidate_full_request": measure(times[1]),
    })
    if transfer is not None:
        result.update(transfer, scope="installed_loopback_models_transfer_bound_known_answer_cases_only")
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description="Kurulu iki yerel Ollama modelini aynı onaylı Türkçe vakalarda çalıştır.")
    parser.add_argument("--cases", required=True, type=Path)
    parser.add_argument("--cases-sha256", required=True)
    for name in ("baseline", "candidate"):
        parser.add_argument(f"--{name}-tag", required=True)
        parser.add_argument(f"--{name}-digest", required=True)
    parser.add_argument("--candidate-transfer", type=Path)
    parser.add_argument("--candidate-transfer-sha256")
    parser.add_argument("--candidate-quantization", choices=produce.QUANTS)
    parser.add_argument("--port", type=int, default=11434)
    parser.add_argument("--timeout", type=int, default=45)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--context", type=int, choices=(512, 1024, 2048, 4096), default=2048)
    parser.add_argument("--max-output-tokens", type=int, default=128)
    parser.add_argument("--min-candidate-pass-percent", type=int, default=90)
    parser.add_argument("--evaluation-order", choices=("paired", "model-major"), default="paired",
                        help="Tek model sığan yerel Ollama için önce temeli, sonra adayı bütün vakalarda çalıştır.")
    parser.add_argument("--private-review-output", type=Path,
                        help="Otomatik kontrolde kalan kayıtların yanıtlarını yeni bir özel NDJSON dosyasına yaz.")
    args = parser.parse_args()
    if not (1 <= args.port <= 65535 and 1 <= args.timeout <= 120 and 0 <= args.seed < 2**31
            and 1 <= args.max_output_tokens <= 512 and 1 <= args.min_candidate_pass_percent <= 100):
        parser.error("Port, bekleme süresi, seed veya yanıt token sınırı geçersiz.")
    fd = None
    try:
        output = args.private_review_output
        if output is None:
            report = run(args)
        else:
            if sys.platform != "linux" or output.suffix != ".ndjson":
                raise gate.ValidationError("Özel inceleme için Linux ve yeni bir .ndjson dosyası gerekli.")
            fd = private_dir(output.parent)
            try:
                os.stat(output.name, dir_fd=fd, follow_symlinks=False)
            except FileNotFoundError:
                pass
            else:
                raise gate.ValidationError("Var olan inceleme dosyasının üzerine yazılmaz.")
            rows = []
            report = run(args, rows)
            report["private_review"] = {
                "nonpassing_cases": len(rows),
                "sha256": publish_disagreements(fd, output.name, rows),
            }
    except gate.ValidationError as exc:
        print(exc, file=sys.stderr)
        return 2
    except (OSError, ValueError, RecursionError, http.client.HTTPException, TypeError):
        print("Yerel Ollama veya değerlendirme girdisi doğrulanamadı.", file=sys.stderr)
        return 2
    finally:
        if fd is not None:
            os.close(fd)
    print(json.dumps(report, sort_keys=True))
    return 3 if report["status"] == "review_required" else 0


if __name__ == "__main__":
    sys.exit(main())
