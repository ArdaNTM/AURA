import importlib.util
import os
from pathlib import Path
import tempfile
import unittest

import liger_ce as ce


class WheelTests(unittest.TestCase):
    def test_wrong_bytes_fail_before_zip_or_import(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d, ce.LIGER_WHEEL)
            p.write_bytes(b"unexpected wheel")
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                ce.verify_liger_wheel(p)

    @unittest.skipUnless(os.environ.get("AURA_PINNED_LIGER_TEST_WHEEL"), "optional public wheel")
    def test_actual_release_wheel_metadata(self):
        report = ce.verify_liger_wheel(os.environ["AURA_PINNED_LIGER_TEST_WHEEL"])
        self.assertEqual(report["scope"], "cross-entropy-only")
        self.assertEqual(report["tag"], "py3-none-any")
        self.assertEqual(report["version"], "0.6.4")


@unittest.skipUnless(importlib.util.find_spec("torch"), "optional CPU Torch")
class CausalLossTests(unittest.TestCase):
    def test_shared_denominator_matches_unpacked_sum_and_gradient(self):
        import torch
        import torch.nn.functional as F

        def fn(x, y):
            return F.cross_entropy(x, y, ignore_index=-100, reduction="sum")

        first = torch.arange(20, dtype=torch.float32).reshape(1, 5, 4)
        second = torch.arange(16, 0, -1, dtype=torch.float32).reshape(1, 4, 4)
        # 2 targets in the first pack, 1 in the second: count-weighted GA.
        # The first label is shifted out, while the pack's interior boundary
        # and a prompt token remain masked.
        y1 = torch.tensor([[2, 1, -100, -100, 2]])
        y2 = torch.tensor([[-100, -100, 0, -100]])
        x1, x2 = first.clone().requires_grad_(), second.clone().requires_grad_()
        got = (ce.causal_token_loss(x1, y1, num_items_in_batch=3, cross_entropy_sum=fn)
               + ce.causal_token_loss(x2, y2, num_items_in_batch=torch.tensor(3), cross_entropy_sum=fn))
        got.backward()

        a, b = first.clone().requires_grad_(), second.clone().requires_grad_()
        e = F.cross_entropy(torch.stack((a[0, 0], a[0, 3], b[0, 1])), torch.tensor([1, 2, 0]))
        e.backward()
        torch.testing.assert_close(got, e)
        torch.testing.assert_close(x1.grad, a.grad)
        torch.testing.assert_close(x2.grad, b.grad)

    def test_kernel_buffer_is_independent_and_invalid_targets_fail_closed(self):
        import torch

        x = torch.zeros((1, 3, 4), dtype=torch.float32)
        y = torch.tensor([[-100, 1, -100]])

        def overwrite(buffer, labels):
            self.assertEqual(labels.tolist(), [1, -100])
            buffer.fill_(5)
            return buffer.sum()

        self.assertEqual(ce.causal_token_loss(x, y, num_items_in_batch=1,
                                              cross_entropy_sum=overwrite).item(), 40)
        self.assertEqual(x.sum().item(), 0)
        for count, labels in ((0, y), (None, y), (True, y), (1.0, y),
                              (1, torch.tensor([[-100, 1, 2]])),
                              (1, torch.tensor([[-100, 5, -100]])),
                              (1, torch.tensor([[-100, -2, -100]])),
                              (1, torch.tensor([[-100, -100, -100]]))):
            with self.subTest(count=count, labels=labels.tolist()), self.assertRaises(ValueError):
                ce.causal_token_loss(x, labels, num_items_in_batch=count, cross_entropy_sum=overwrite)
