from pathlib import Path
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"scripts"/"model_factory"))
import gpu_guard as g
from test_a10_compare import receipt, compare, REFERENCE

UUID = 'GPU-12345678-9abc-def0-1234-56789abcdef0'
BASE = dict(gpu_uuid=UUID,driver_version='570.124.01',pci_bus_id='00000000:00:04.0')


class HostTests(unittest.TestCase):
    def test_exact_identity_query(self):
        inv = Mock(return_value=SimpleNamespace(stdout=f'{UUID}, NVIDIA A10, 570.124.01, 00000000:00:04.0\n'))
        self.assertEqual(g.read_host_identity(Path('/usr/bin/nvidia-smi'),UUID,invoke=inv),BASE)
        self.assertTrue(inv.call_args.kwargs['check'])
        for bad in ('A100', 'N/A'):
            inv.return_value.stdout = f'{UUID}, NVIDIA {bad}, N/A, 00000000:00:04.0\n'
            with self.assertRaises(ValueError):
                g.read_host_identity(Path('/usr/bin/nvidia-smi'),UUID,invoke=inv)

    def test_only_unchanged_driver_gets_success(self):
        work = Mock(return_value={'status':'pass'})
        self.assertEqual(g.run_with_unchanged_host(work,uuid=UUID,deadline=4,
                         observe=Mock(side_effect=[BASE,BASE]),clock=lambda:0)['gpu_host_identity'],BASE)
        with self.assertRaises(ValueError):
            g.run_with_unchanged_host(work,uuid=UUID,deadline=4,
                observe=Mock(side_effect=[BASE,{**BASE,'driver_version':'580.80.01'}]),clock=lambda:0)

    def test_budget_and_bad_preflight_protect_work(self):
        work = Mock()
        probe = Mock(return_value={})
        for deadline,err in ((0.4,TimeoutError),(4,ValueError)):
            with self.assertRaises(err):
                g.run_with_unchanged_host(work,uuid=UUID,deadline=deadline,observe=probe,clock=lambda:0)
        work.assert_not_called()

    def test_compare_rejects_driver_drift_between_runs(self):
        ref = receipt(REFERENCE,10368,40,100)
        pack = receipt('nf4-fp16-fa2-pack',10240,20,75)
        pack['gpu_host_identity']['driver_version'] = '580.80.01'
        with self.assertRaises(ValueError):
            compare(ref,pack)
