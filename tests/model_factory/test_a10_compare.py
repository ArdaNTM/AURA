import copy
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"scripts"/"model_factory"))

from a10_compare import MIXED_PROBE_SHA, REFERENCE, REV, compare, load


def receipt(profile, tokens, cuda, wall):
    return dict(comparison_receipt_version=2, status='bounded_512_reproducibility_passed',
                workload='paired-192-320', context=512, profile=profile,
                effective_examples_per_optimizer_update=4, complete_epoch_count=2,
                steps_per_path=6, non_padding_tokens=18432, dataset_sha256=MIXED_PROBE_SHA,
                revision=REV, factory_sha256='1'*64, trainer_sha256='2'*64,
                environment_sha256='3'*64, adapter_sha256='4'*64, run_identity_sha256='5'*64,
                gpu_uuid='GPU-12345678-9abc-def0-1234-56789abcdef0',
                gpu_host_identity=dict(gpu_uuid='GPU-12345678-9abc-def0-1234-56789abcdef0',
                                       driver_version='570.124.01',pci_bus_id='00000000:00:04.0'),
                steady_state=dict(measured_segments=3,measured_optimizer_steps=10,
                    non_padding_tokens=tokens,cuda_step_window_seconds=cuda,
                    non_padding_tokens_per_second=tokens/cuda),
                torch_peak_reserved_bytes=20*2**30,
                elapsed_seconds_including_setup_and_evidence=wall,
                suite_wall_non_padding_tokens_per_second=18432/wall)


class A10CompareTests(unittest.TestCase):
    def setUp(self):
        self.ref = receipt(REFERENCE, 10368, 40, 100)
        self.pack = receipt('nf4-fp16-fa2-pack', 10240, 20, 75)

    def test_asymmetric_steady_windows_rates(self):
        result = compare(self.ref,self.pack)
        self.assertAlmostEqual(result['steady_speedup'], 512/259.2)
        self.assertAlmostEqual(result['wall_speedup'], 100/75)
        self.assertIsNone(result['billed_cost_usd'])
        self.assertFalse(result['quality_acceptance'])

    def test_mismatch_and_old_receipts(self):
        for key,value in dict(gpu_uuid='GPU-22345678-9abc-def0-1234-56789abcdef0',
                              revision='obsolete', environment_sha256='e'*64,
                              profile=REFERENCE, comparison_receipt_version=0,
                              dataset_sha256='e'*64, steady_state=None).items():
            with self.subTest(key=key),self.assertRaises(ValueError):
                compare(self.ref,{**self.pack,key:value})

    def test_bad_metrics(self):
        for key,value in dict(cuda_step_window_seconds=float('nan'),
                              non_padding_tokens_per_second=1, non_padding_tokens=True,
                              measured_segments=2).items():
            with self.subTest(key=key),self.assertRaises(ValueError):
                changed = copy.deepcopy(self.pack)
                changed['steady_state'][key] = value
                compare(self.ref,changed)

    def test_exact_hash_and_no_symlink(self):
        with tempfile.TemporaryDirectory() as folder:
            original = Path(folder)/'receipt.json'
            data = json.dumps(self.ref).encode()
            original.write_bytes(data)
            digest = hashlib.sha256(data).hexdigest()
            self.assertEqual(self.ref,load(original,digest))
            alias = Path(folder)/'alias.json'
            alias.symlink_to(original)
            with self.assertRaises(OSError):
                load(alias,digest)
            original.write_bytes(data+b'\n')
            with self.assertRaises(ValueError):
                load(original,digest)


if __name__ == '__main__':
    unittest.main()
