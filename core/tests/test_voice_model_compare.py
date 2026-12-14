import unittest
from unittest.mock import patch

from aura_core.acceptance import voice_model_compare as bench
from aura_core.application.device_conversation import _ResponseTruncated


class VoiceModelCompareTests(unittest.IsolatedAsyncioTestCase):
    async def test_protocol_and_report_redaction(self):
        baseline = bench.Model("qwen3:4b-q4_K_M", "1" * 64)
        candidate = bench.Model("qwen2.5:0.5b", "2" * 64)
        turns = []
        checks = []

        async def verify(client, base, tag, digest):
            checks.append((base, tag, digest))

        async def stream(base, tag, tokens, prompt, timeout, *, voice_short, voice_digest):
            turns.append((tag, prompt))
            self.assertEqual((base, tokens, timeout, voice_short), ("http://127.0.0.1:1234", 48, 30, True))
            self.assertEqual(voice_digest, baseline.digest if tag == baseline.tag else candidate.digest)
            if prompt == bench.WARMUP:
                yield {"delta": "Merhaba."}
            elif tag == baseline.tag:
                case = next(case for case in bench.CASES if case.question == prompt)
                yield {"delta": case.accepted[0] + "."}
            elif prompt == bench.CASES[0].question:
                yield {"delta": "Ankara."}
                raise _ResponseTruncated()
            else:
                yield {"delta": "Özel çıktı."}

        with patch.object(bench, "_verify_voice_digest", verify), patch.object(bench, "_stream_infer", stream):
            report = await bench.compare("http://localhost:1234", baseline, candidate, 2)
        self.assertEqual(len(checks), 4)
        self.assertEqual(turns[2:6], [(baseline.tag, bench.CASES[0].question),
                                     (candidate.tag, bench.CASES[0].question),
                                     (candidate.tag, bench.CASES[1].question),
                                     (baseline.tag, bench.CASES[1].question)])
        self.assertEqual(report["baseline"]["passed_known_answer_and_shape"], 10)
        self.assertEqual(report["candidate"]["completed"], 8)
        self.assertFalse(report["candidate_known_answer_gate_pass"])
        self.assertIsNone(report["candidate"]["passing_median_first_visible_ms"])
        self.assertNotIn("Özel çıktı", str(report))
        self.assertFalse(report["automatic_selection"])

    async def test_rejects_nonloopback_cloud_alias_and_bad_rounds(self):
        a = bench.Model("a:b", "a" * 64)
        b = bench.Model("c:d", "b" * 64)
        for endpoint, model, rounds in [
            ("https://127.0.0.1:1234", b, 1),
            ("http://example.test:1234", b, 1),
            ("http://127.0.0.1:1234", bench.Model("c:Cloud", b.digest), 1),
            ("http://127.0.0.1:1234", a, 1),
            ("http://127.0.0.1:1234", b, True),
        ]:
            with self.subTest(endpoint=endpoint, model=model, rounds=rounds):
                with self.assertRaises(ValueError):
                    await bench.compare(endpoint, a, model, rounds)

    async def test_pin_failure_stops_before_warmup(self):
        async def reject(*args):
            raise ValueError("identity mismatch")

        with patch.object(bench, "_verify_voice_digest", reject), patch.object(bench, "_sample") as sample:
            with self.assertRaises(ValueError):
                await bench.compare("http://127.0.0.1:1234",
                                    bench.Model("a:b", "a" * 64), bench.Model("c:d", "b" * 64), 1)
        sample.assert_not_called()

    def test_turkish_normalization_and_spoken_shape(self):
        self.assertEqual(bench._normal("  TÜRKİYE’NİN   BAŞKENTİ ANKARA! "), "türkiye'nin başkenti ankara")
        self.assertTrue(bench._spoken_shape("Bir yılda dört mevsim vardır."))
        for value in ("Ankara. İstanbul da.", "**Ankara**", "Ankara\nBursa", ""):
            with self.subTest(value=value):
                self.assertFalse(bench._spoken_shape(value))
