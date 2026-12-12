import hashlib
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest

from test_prepare_dataset import SCRIPTS
import verify_tokenizer as smoke

FIXTURE_REVISION = "1234567890abcdef" * 2 + "12345678"
TEMPLATE = (
    "{% for item in messages %}"
    "{{ start + item.role + '\\n' + item.content + eos_token + '\\n' }}"
    "{% endfor %}"
).replace("start + ", "'<|im_start|>' + ")


class SpanMaskUnitTests(unittest.TestCase):
    def test_only_exact_assistant_content_span_has_labels(self):
        rendered = "Q\nçı!\nE"
        labels, counts = smoke.derive_labels(rendered, [1, 21, 22, 23, 8, 2],
                                             [(0, 1), (2, 3), (2, 4), (4, 5), (5, 6), (6, 7)],
                                             [(2, 5)], {1, 2})
        self.assertEqual(labels, [-100, 21, 22, 23, -100, -100])
        self.assertEqual(counts, [3])

    def test_no_training_on_mixed_role_or_incomplete_content(self):
        for offsets, special_ids in (([(0, 2), (2, 3)], set()),
                                     ([(1, 2), (2, 3)], {12}),
                                     ([(1, 2), (3, 5)], set())):
            with self.subTest(offsets=offsets):
                with self.assertRaises(smoke.gate.ValidationError):
                    smoke.derive_labels("QçaE", [11, 12], offsets, [(1, 3)], special_ids)


HAS_TOKENIZER = bool(importlib.util.find_spec("tokenizers") and importlib.util.find_spec("jinja2"))


def create_byte_tokenizer(path, *, boundaries_special=True, lowercase=False, pad=None):
    from tokenizers import Tokenizer
    from tokenizers.decoders import ByteLevel as ByteLevelDecoder
    from tokenizers.models import BPE
    from tokenizers.normalizers import Lowercase
    from tokenizers.pre_tokenizers import ByteLevel

    words = sorted(ByteLevel.alphabet())
    tokenizer = Tokenizer(BPE(vocab={word: i for i, word in enumerate(words)}, merges=[]))
    tokenizer.pre_tokenizer = ByteLevel(add_prefix_space=False)
    tokenizer.decoder = ByteLevelDecoder()
    if lowercase:
        tokenizer.normalizer = Lowercase()
    register = tokenizer.add_special_tokens if boundaries_special else tokenizer.add_tokens
    register([smoke.START, smoke.END])
    if pad:
        register_pad = tokenizer.add_special_tokens if pad == "special" else tokenizer.add_tokens
        register_pad(["<|endoftext|>"])
    # These asset defaults must not silently truncate or pad the verification.
    tokenizer.enable_truncation(4)
    tokenizer.enable_padding(length=250)
    tokenizer.save(str(path))


@unittest.skipUnless(HAS_TOKENIZER, "isolated tokenizer/Jinja dependencies unavailable")
class TokenizerCliTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.tokenizer = self.root / "fixture-tokenizer.json"
        self.config = self.root / "fixture-config.json"
        self.create_tokenizer()
        self.write_config(TEMPLATE)

    def create_tokenizer(self, *, boundaries_special=True, lowercase=False):
        create_byte_tokenizer(self.tokenizer, boundaries_special=boundaries_special, lowercase=lowercase)

    def write_config(self, template):
        self.config.write_text(json.dumps({"bos_token": None, "eos_token": smoke.END, "chat_template": template}),
                               encoding="utf-8")

    def options(self):
        return {"tokenizer": self.tokenizer, "tokenizer_sha256": self.digest(self.tokenizer),
                "tokenizer_config": self.config, "config_sha256": self.digest(self.config),
                "model_revision": FIXTURE_REVISION, "max_sequence_tokens": 256}

    def cli(self, **overrides):
        args = self.options() | overrides
        command = [sys.executable, "-B", str(SCRIPTS / "verify_tokenizer.py")]
        for key, value in args.items():
            command.extend(("--" + key.replace("_", "-"), str(value)))
        return subprocess.run(command, capture_output=True, text=True, encoding="utf-8", check=False, timeout=20)

    @staticmethod
    def digest(path):
        return hashlib.sha256(path.read_bytes()).hexdigest()

    def rejected(self, result, detail):
        self.assertEqual(result.returncode, 2, result)
        self.assertEqual(result.stdout, "")
        self.assertIn(detail, result.stderr)
        self.assertNotIn("İzmir", result.stderr)

    def test_real_byte_level_multiturn_tokenizer_and_cli_output(self):
        before = self.options()
        result = self.cli()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, self.cli().stdout)
        report = json.loads(result.stdout)
        self.assertEqual(report["status"], "synthetic_template_and_labels_verified")
        self.assertEqual(report["model_revision_label"], FIXTURE_REVISION)
        self.assertEqual(report["policy"], "assistant_content_only_no_eos_no_truncation")
        self.assertEqual(report["cases"]["system_multi_turn"]["assistant_turns"], 2)
        for name, case in smoke.CASES.items():
            expected_label_bytes = sum(len(text.encode("utf-8")) for role, text in case if role == "assistant")
            self.assertEqual(report["cases"][name]["assistant_label_tokens"], expected_label_bytes)
            stats = report["cases"][name]
            self.assertEqual(stats["tokens"], stats["assistant_label_tokens"] + stats["ignored_tokens"])
            self.assertGreater(stats["tokens"], 4)
            self.assertLess(stats["tokens"], 250)
        self.assertNotIn("İzmir", result.stdout)
        self.assertNotIn(str(self.root), result.stdout)
        self.assertEqual(self.options(), before)
        self.assertEqual(set(self.root.iterdir()), {self.tokenizer, self.config})

    def test_pinned_asset_mismatch_rejected_before_render(self):
        approved = self.options()
        self.config.write_bytes(b"not valid JSON")
        self.rejected(self.cli(config_sha256=approved["config_sha256"]), "SHA-256 özeti")

    def test_mutated_template_cannot_label_user_as_assistant(self):
        self.write_config(TEMPLATE.replace("item.role", "'assistant'"))
        self.rejected(self.cli(), "şablonu değişti")

    def test_template_cannot_include_other_local_files(self):
        self.write_config('{% include "/etc/passwd" %}')
        self.rejected(self.cli(), "güvenli biçimde işlenemedi")

    def test_markers_must_be_single_special_tokens(self):
        self.create_tokenizer(boundaries_special=False)
        self.rejected(self.cli(), "ayrı özel token değil")

    def test_normalization_cannot_silently_change_turkish_text(self):
        self.create_tokenizer(lowercase=True)
        self.rejected(self.cli(), "kayıpsız geri döndürmedi")

    def test_sequence_limit_is_checked_without_truncating(self):
        from jinja2.sandbox import ImmutableSandboxedEnvironment
        from tokenizers import Tokenizer

        args = SimpleNamespace(**(self.options() | {"max_sequence_tokens": 10}))
        with self.assertRaisesRegex(smoke.gate.ValidationError, "token sınırı"):
            smoke.inspect(args, Tokenizer.from_str, ImmutableSandboxedEnvironment)
