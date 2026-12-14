"""Read-only comparison of trusted, exact-SHA #1096 paired benchmark receipts."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import re
import sys

from gpu_guard import valid_host_identity
from a10_repro import MIXED_PROBE_SHA, REFERENCE, REV, read

HEX = re.compile('[0-9a-f]{64}')
GPU = re.compile('GPU-[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}')
KEYS = ('factory_sha256', 'trainer_sha256', 'environment_sha256')
LIMIT = 2 ** 20


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def load(path, expected):
    require(HEX.fullmatch(expected), 'Geçersiz SHA-256.')
    raw = read(path, LIMIT)
    require(hashlib.sha256(raw).hexdigest() == expected, 'Makbuz SHA-256 eşleşmedi.')
    return json.loads(raw)


def positive(value):
    return type(value) in (float, int) and 0 < value <= 1e15 and math.isfinite(value)


def measure(receipt, profile):
    require(type(receipt) is dict, 'Makbuz bir JSON nesnesi olmalı.')
    expected = dict(comparison_receipt_version=2, status='bounded_512_reproducibility_passed',
                    workload='paired-192-320', context=512, profile=profile,
                    effective_examples_per_optimizer_update=4, complete_epoch_count=2,
                    steps_per_path=6, non_padding_tokens=18432, dataset_sha256=MIXED_PROBE_SHA,
                    revision=REV)
    require(all(type(receipt.get(k)) is type(v) and receipt[k] == v for k,v in expected.items()),
            'Sürüm, profil veya eşleştirilmiş iş yükü geçersiz.')
    for key in (*KEYS, 'adapter_sha256', 'run_identity_sha256'):
        value = receipt.get(key)
        require(isinstance(value, str) and HEX.fullmatch(value), 'Makbuz kimliği geçersiz: '+key)
    require(isinstance(receipt.get('gpu_uuid'), str) and GPU.fullmatch(receipt['gpu_uuid']),
            'Fiziksel GPU kimliği eksik.')
    require(valid_host_identity(receipt.get("gpu_host_identity"), receipt["gpu_uuid"]),
            "Sürücü ve PCI kimliği eksik veya geçersiz.")
    steady = receipt.get('steady_state')
    require(type(steady) is dict and steady.get('measured_optimizer_steps') == 10
            and steady.get('measured_segments') == 3, 'Beklenen ölçüm pencereleri eksik.')
    tokens, seconds = steady.get('non_padding_tokens'), steady.get('cuda_step_window_seconds')
    elapsed = receipt.get('elapsed_seconds_including_setup_and_evidence')
    vram = receipt.get('torch_peak_reserved_bytes')
    require(type(tokens) is int and 0 < tokens <= 18432 and positive(seconds)
            and positive(elapsed) and seconds <= elapsed and type(vram) is int and positive(vram),
            'Token, süre veya VRAM ölçümü geçersiz.')
    if profile != REFERENCE:
        require(tokens == 10240, 'Paketlenmiş pencerenin token sayısı geçersiz.')
    wall_rate, steady_rate = 18432/elapsed, tokens/seconds
    for recorded, computed in ((receipt.get('suite_wall_non_padding_tokens_per_second'), wall_rate),
                               (steady.get('non_padding_tokens_per_second'), steady_rate)):
        require(positive(recorded) and math.isclose(recorded, computed, rel_tol=1e-8),
                'Ölçüm oranı sayaçlarla eşleşmiyor.')
    return dict(steady_tokens=tokens, steady_tokens_per_second=steady_rate,
                wall_tokens_per_second=wall_rate, peak_reserved_bytes=vram)


def compare(reference, packed):
    r = measure(reference, REFERENCE)
    p = measure(packed, 'nf4-fp16-fa2-pack')
    require(all(reference[k] == packed[k] for k in (*KEYS,'gpu_uuid','gpu_host_identity')),
            'Makbuzlar aynı fiziksel GPU veya sabitlenmiş ortamdan gelmiyor.')
    return dict(reference=r, packed=p, steady_speedup=p['steady_tokens_per_second']/r['steady_tokens_per_second'],
                wall_speedup=p['wall_tokens_per_second']/r['wall_tokens_per_second'],
                evidence_scope='operator supplied receipts; no provider attestation',
                billed_cost_usd=None, quality_acceptance=False, production_acceptance=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for side in ('reference', 'packed'):
        parser.add_argument('--'+side, type=Path, required=True)
        parser.add_argument('--'+side+'-sha256', required=True)
    args = parser.parse_args()
    try:
        result = compare(load(args.reference, args.reference_sha256), load(args.packed, args.packed_sha256))
        print(json.dumps(result, allow_nan=False, sort_keys=True))
    except (ValueError, OSError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
