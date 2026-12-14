import copy
import importlib.util
import unittest

from test_prepare_dataset import SCRIPTS
import packed_collator as packed


class _Tensor:
    def __init__(self, value, dtype):
        self.value, self.dtype = value, dtype

    def clone(self):
        return _Tensor(copy.deepcopy(self.value), self.dtype)

    def tolist(self):
        return self.value


class _TensorContract:
    int32 = "int32"
    long = "int64"

    @staticmethod
    def tensor(data, dtype):
        return _Tensor(data, dtype)


class PackedCollatorContractTests(unittest.TestCase):
    def setUp(self):
        self.rows = [
            {"input_ids": [5, 6, 2, 8], "labels": [-100, 6, 2, -100]},
            {"input_ids": [4, 2, 8], "labels": [-100, 2, -100]},
        ]
        self.options = dict(context=512, vocab_size=10, eos_id=2, pad_id=0)

    def test_grouping_is_stable_and_flushes_incomplete_tail(self):
        lengths = [2, 510, 3, 300, 240, 2]
        expected = [packed.Group((0, 1), 512), packed.Group((2, 3), 303), packed.Group((4, 5), 242)]
        self.assertEqual(packed.ordered_groups(lengths, 512), expected)
        self.assertEqual(packed.ordered_groups(iter(lengths), 512), expected)
        self.assertEqual(packed.ordered_groups([], 512), [])
        self.assertEqual(packed.ordered_groups([512, 3, 512], 512),
                         [packed.Group((0,), 512), packed.Group((1,), 3), packed.Group((2,), 512)])

    def test_invalid_length_cannot_be_truncated_or_implicitly_expanded(self):
        for rows, limit in (([512, 513], 512), ([1], 512), ([True], 512), ([7], 4096), ([7], 512.0)):
            with self.subTest(rows=rows, limit=limit), self.assertRaises(ValueError):
                packed.ordered_groups(rows, limit)

    def check_model_contract(self, tensors):
        original = copy.deepcopy(self.rows)
        kwargs, counts = packed.collate_group(tensors, self.rows, **self.options)
        self.assertEqual(self.rows, original)
        self.assertEqual(set(kwargs), {"input_ids", "labels", "position_ids", "cu_seq_lens_q",
                                       "cu_seq_lens_k", "max_length_q", "max_length_k", "deterministic"})
        self.assertEqual(kwargs["input_ids"].tolist(), [[5, 6, 2, 8, 4, 2, 8]])
        self.assertEqual(kwargs["labels"].tolist(), [[-100, 6, 2, -100, -100, 2, -100]])
        self.assertEqual(kwargs["position_ids"].tolist(), [[0, 1, 2, 3, 0, 1, 2]])
        self.assertEqual(kwargs["cu_seq_lens_q"].tolist(), [0, 4, 7])
        self.assertEqual(kwargs["cu_seq_lens_k"].tolist(), [0, 4, 7])
        self.assertIsNot(kwargs["cu_seq_lens_q"], kwargs["cu_seq_lens_k"])
        self.assertEqual(kwargs["cu_seq_lens_q"].dtype, tensors.int32)
        self.assertEqual(kwargs["input_ids"].dtype, tensors.long)
        self.assertEqual(kwargs["max_length_q"], 4)
        self.assertEqual(kwargs["max_length_k"], 4)
        self.assertIs(kwargs["deterministic"], True)
        self.assertEqual(counts, {"non_padding_tokens": 7, "supervised_tokens": 3,
                                  "segment_boundaries": (0, 4, 7), "segment_count": 2})
        self.assertEqual(sum(x != -100 for x in kwargs["labels"].tolist()[0][1:]),
                         counts["supervised_tokens"])

    def test_exact_fake_tensor_contract_without_optional_dependencies(self):
        self.check_model_contract(_TensorContract)

    @unittest.skipUnless(importlib.util.find_spec("torch"), "optional CPU Torch")
    def test_real_torch_cpu_tensors_not_cuda_acceptance(self):
        import torch
        self.check_model_contract(torch)

    def test_rejects_bad_rows_and_backends_before_tensor_conversion(self):
        negative = [
            [], [{"input_ids": [5, 2], "labels": [5, 2]}],
            [{"input_ids": [5, 2], "labels": [-100, -100]}],
            [{"input_ids": [5, 2], "labels": [-100, 3]}],
            [{"input_ids": [True, 2], "labels": [-100, 2]}],
            [{"input_ids": [0, 2], "labels": [-100, 2]}],
            [{"input_ids": [5, 11, 2], "labels": [-100, -100, 2]}],
            [{"input_ids": [5, 2], "labels": [-100, 2], "attention_mask": [1, 1]}],
            self.rows * 100,
        ]
        for rows in negative:
            with self.subTest(rows=str(rows)[:50]), self.assertRaises(ValueError):
                packed.collate_group(_TensorContract, rows, **self.options)
        for option in (dict(backend="eager"), dict(backend="sdpa"), dict(context=256),
                       dict(context=4096), dict(pad_id=2)):
            with self.subTest(option=option), self.assertRaises(ValueError):
                packed.collate_group(_TensorContract, self.rows, **(self.options | option))

    @unittest.skipUnless(importlib.util.find_spec("torch") and importlib.util.find_spec("transformers"),
                         "optional CPU Torch and Transformers")
    def test_pinned_qwen_dispatch_consumes_boundaries_not_a_gpu_test(self):
        from unittest.mock import patch
        import torch
        import transformers
        from transformers import Qwen3Config, Qwen3ForCausalLM
        from transformers import modeling_flash_attention_utils as hf
        if transformers.__version__ != "4.57.1":
            self.skipTest("dispatch ABI acceptance is pinned to Transformers 4.57.1")
        conf = Qwen3Config(vocab_size=16, hidden_size=16, intermediate_size=24,
                           num_hidden_layers=1, num_attention_heads=2,
                           num_key_value_heads=1, head_dim=8)
        conf._attn_implementation = "eager"
        model = Qwen3ForCausalLM(conf).eval()
        model.config._attn_implementation = packed.BACKEND
        inputs, counts = packed.collate_group(torch, self.rows, **self.options)
        events = []

        def flat(*args, **kwargs):
            self.fail("unexpected ordinary non-varlen attention")

        def variable(q, k, v, **kwargs):
            events.append((kwargs["cu_seqlens_q"].tolist(), kwargs["cu_seqlens_k"].tolist(),
                           kwargs["max_seqlen_q"], kwargs["max_seqlen_k"], kwargs["deterministic"]))
            return q

        def process(**kwargs):
            return {"deterministic": kwargs["deterministic"], "causal": kwargs["is_causal"]}

        with patch.object(hf, "lazy_import_flash_attention",
                          return_value=((flat, variable, hf._pad_input, hf._unpad_input), process)), torch.no_grad():
            output = model(**inputs)
        self.assertEqual(events, [([0, 4, 7], [0, 4, 7], 4, 4, True)])
        self.assertEqual(output.logits.shape[1], counts["non_padding_tokens"])
        self.assertTrue(torch.isfinite(output.loss))
