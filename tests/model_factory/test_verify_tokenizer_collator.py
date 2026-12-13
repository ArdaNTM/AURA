import copy
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from test_prepare_dataset import SCRIPTS
from test_verify_tokenizer import FIXTURE_REVISION, HAS_TOKENIZER, TEMPLATE, create_byte_tokenizer
import verify_collator as collator

I = collator.IGNORE


class CollatorContractTests(unittest.TestCase):
    def setUp(self):
        self.examples = [([9, 2, 1, 7], [I, I, 1, I]),
                         ([9, 8, 6, 5, 4], [I, I, 6, 5, I])]
        self.batch = {
            "input_ids": [[9, 2, 1, 7, 0, 0, 0, 0], [9, 8, 6, 5, 4, 0, 0, 0]],
            "attention_mask": [[1, 1, 1, 1, 0, 0, 0, 0], [1, 1, 1, 1, 1, 0, 0, 0]],
            "labels": [[I, I, 1, I, I, I, I, I], [I, I, 6, 5, I, I, I, I]],
        }

    def test_exact_input_floatfree_mask_and_labels(self):
        unmodified = copy.deepcopy(self.examples)
        actual = collator.collate(self.examples, pad_id=0, max_sequence_tokens=8, align=8)
        collator.assert_candidate_parity(self.batch, actual)
        self.assertEqual(self.examples, unmodified)

    def test_external_candidate_parity_rejects_small_but_consequential_drift(self):
        for key, row, col, value in (("labels", 0, 4, 0), ("labels", 0, 1, 2),
                                     ("attention_mask", 0, 4, 1), ("input_ids", 0, 0, 8),
                                     ("attention_mask", 0, 0, True)):
            with self.subTest(key=key, col=col, value=value):
                changed = copy.deepcopy(self.batch)
                changed[key][row][col] = value
                with self.assertRaisesRegex(collator.gate.ValidationError, key):
                    collator.assert_candidate_parity(self.batch, changed)
        with self.assertRaisesRegex(collator.gate.ValidationError, "alanlar"):
            collator.assert_candidate_parity(self.batch, self.batch | {"extra": []})

    def test_missing_targets_or_overflow_is_never_truncated_or_dropped(self):
        for example in (([3, 4], [I, I]), ([3], [3]), ([3, 4], [I, 2]), ([3, 0], [I, 0]),
                        ([], []), ([3, 4], [I]), ([3, 4, 5], [I, 4, 5]), 7):
            with self.subTest(example=example):
                with self.assertRaises(collator.gate.ValidationError):
                    collator.collate([example], pad_id=0, max_sequence_tokens=2, align=1)
        with self.assertRaisesRegex(collator.gate.ValidationError, "hizalaması"):
            collator.collate(self.examples, pad_id=0, max_sequence_tokens=7, align=8)
        for batch in ([], self.examples * 5):
            with self.subTest(batch_size=len(batch)), self.assertRaises(collator.gate.ValidationError):
                collator.collate(batch, pad_id=0, max_sequence_tokens=8, align=8)


@unittest.skipUnless(HAS_TOKENIZER, "isolated tokenizer/Jinja dependencies unavailable")
class CollatorOperatorCliTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.tokenizer = self.root / "fixture-tokenizer.json"
        self.config = self.root / "fixture-config.json"
        create_byte_tokenizer(self.tokenizer, pad="special")
        self.config.write_text(json.dumps({"bos_token": None, "eos_token": collator.smoke.END,
                                           "pad_token": collator.PAD_TOKEN, "chat_template": TEMPLATE}),
                               encoding="utf-8")

    def options(self):
        return {"tokenizer": self.tokenizer, "tokenizer_sha256": self.digest(self.tokenizer),
                "tokenizer_config": self.config, "config_sha256": self.digest(self.config),
                "model_revision": FIXTURE_REVISION, "max_sequence_tokens": 256, "pad_alignment": 8}

    @staticmethod
    def digest(path):
        return hashlib.sha256(path.read_bytes()).hexdigest()

    def cli(self, **overrides):
        command = [sys.executable, "-B", str(SCRIPTS / "verify_collator.py")]
        for key, value in (self.options() | overrides).items():
            command.extend(("--" + key.replace("_", "-"), str(value)))
        return subprocess.run(command, capture_output=True, text=True, encoding="utf-8",
                              check=False, timeout=20)

    def test_fixture_batch_is_deterministic_private_and_has_real_padding(self):
        before = self.options()
        result = self.cli()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, self.cli().stdout)
        report = json.loads(result.stdout)
        self.assertEqual(report["status"], "synthetic_collator_contract_verified")
        self.assertEqual(report["fixture_order"], list(collator.smoke.CASES))
        self.assertEqual(report["padded_width"] % 8, 0)
        self.assertGreater(sum(case["padding_tokens"] for case in report["cases"].values()), 0)
        for name, stats in report["cases"].items():
            self.assertEqual(stats["non_padding_tokens"] + stats["padding_tokens"], report["padded_width"])
            expected = sum(len(text.encode("utf-8")) for role, text in collator.smoke.CASES[name]
                           if role == "assistant")
            self.assertEqual(stats["causal_assistant_targets"], expected)
        self.assertRegex(report["synthetic_batch_sha256"], r"^[0-9a-f]{64}$")
        alternative = self.cli(pad_alignment=32)
        self.assertEqual(alternative.returncode, 0, alternative.stderr)
        self.assertNotEqual(report["synthetic_batch_sha256"],
                            json.loads(alternative.stdout)["synthetic_batch_sha256"])
        self.assertNotIn("İzmir", result.stdout)
        self.assertNotIn("input_ids", result.stdout)
        self.assertNotIn(str(self.root), result.stdout)
        self.assertEqual(before, self.options())
        self.assertEqual(set(self.root.iterdir()), {self.tokenizer, self.config})

    def test_wrong_digest_or_non_special_pad_blocks_without_output(self):
        bad_digest = self.cli(tokenizer_sha256="0" * 64)
        self.assertEqual(bad_digest.returncode, 2, bad_digest)
        self.assertIn("SHA-256", bad_digest.stderr)
        self.assertEqual(bad_digest.stdout, "")
        create_byte_tokenizer(self.tokenizer, pad="ordinary")
        bad_pad = self.cli()
        self.assertEqual(bad_pad.returncode, 2, bad_pad)
        self.assertIn("ayrı ve tek bir özel token", bad_pad.stderr)
        self.assertEqual(bad_pad.stdout, "")
