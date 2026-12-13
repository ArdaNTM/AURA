"""Cross-check one selected local release without selecting or deploying it."""
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "scripts/model_factory"), str(ROOT / "core/deployment/oci")]
import check_installed_aura as check
import oci_a1_launch_pair as launch

MODEL_SHA = "1" * 64
APP_SHA = "2" * 64
PIN = "3" * 64
COMMIT = "4" * 40
SELECTION = f"{MODEL_SHA}:Q4_K_M"
TAG = f"aura-local:{MODEL_SHA}-q4_k_m"
PORT = 16091


def fixture_args():
    return SimpleNamespace(
        registry="/not/public/registry", store_root="/not/public/models", expect_model=SELECTION,
        ollama_binary="/not/public/ollama", ollama_sha256="5" * 64,
        prefix="/not/public/app", commit=COMMIT, index_sha256=APP_SHA, expect_app="6" * 64,
        cert="cert.crt", tls_key="cert.key", devices="sessions.json", trust_ca=None,
        accept_device_key_file="device-key", port=16090, core_port=16089,
        ollama_port=PORT, timeout=5,
    )


def runtime():
    return {"status": "selected_model_serving", "endpoint": f"http://127.0.0.1:{PORT}",
            "ollama_tag": TAG, "ollama_manifest_sha256": PIN}


def rows():
    return [
        {"status": "ready", "scope": "same_host_https", "commit": COMMIT,
         "url": "https://127.0.0.1:16090/cihaz",
         "model_acceptance": {"first_text_ms": 400, "total_ms": 440, "turkish_short_answer": "passed"}},
        {"status": "local_model_check_passed_selection_unchanged",
         "scope": "private_local_application_release_only", "commit": COMMIT, "index_sha256": APP_SHA},
    ]


class InstalledAuraCheck(unittest.TestCase):
    def test_scoped_launcher_accepts_only_canonical_staged_tags_with_pin(self):
        opts = SimpleNamespace(model=TAG, port=16090, core_port=16089, ollama_port=PORT,
                               local_chat_preload_sha256=PIN, device_microphone=False)
        launch.check_profile(opts)
        for tag, pin in [(TAG, None), (TAG, "X"*64), (TAG+"-cloud", PIN), (TAG.replace(":","/"), PIN),
                         (TAG.replace("aura-local", "foreign"), PIN)]:
            with self.subTest(tag=tag, pin=pin), self.assertRaises(launch.LaunchBlocked):
                launch.check_profile(SimpleNamespace(**{**vars(opts), "model": tag, "local_chat_preload_sha256": pin}))
        launch.check_profile(SimpleNamespace(**{**vars(opts), "model": "qwen3:4b-instruct", "local_chat_preload_sha256": None}))

    def test_runtime_requires_owned_port_pin_and_exact_selected_model(self):
        self.assertEqual(check._runtime_proof(runtime(), SELECTION, PORT), (TAG, PIN))
        for key, changed in (("endpoint", f"http://127.0.0.2:{PORT}"), ("ollama_tag", "different:tag"),
                             ("ollama_manifest_sha256", "bad"), ("status", "running")):
            with self.subTest(field=key), self.assertRaises(check.Blocked):
                check._runtime_proof({**runtime(), key: changed}, SELECTION, PORT)

    def test_cannot_treat_unverified_sse_probe_or_changed_app_as_success(self):
        self.assertEqual(check._check_proof(rows(), fixture_args())["total_ms"], 440)
        for pos, key, value in [(0, "scope", "opt_in_private_ipv4_https"),
                                (0, "model_acceptance", {"first_text_ms": 123}),
                                (0, "url", "https://127.0.0.2:16090/cihaz"),
                                (1, "index_sha256", MODEL_SHA), (1, "status", "selected")]:
            proof = rows()
            proof[pos][key] = value
            with self.subTest(field=key, pos=pos), self.assertRaises(check.Blocked):
                check._check_proof(proof, fixture_args())

    def test_actual_child_readiness_and_acceptance_names_and_cleanup(self):
        with tempfile.TemporaryDirectory() as name:
            path = Path(name)
            worker, installer = path / "worker.py", path / "installer.py"
            worker.write_text(
                "import json,os,signal,sys,time\n"
                "assert 'OLLAMA_HOST' not in os.environ and 'HTTPS_PROXY' not in os.environ\n"
                "assert sys.argv[1]=='serve-selected' and '--expect-active' in sys.argv\n"
                "signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))\n"
                "print(" + repr(json.dumps(runtime())) + ",flush=True)\n"
                "while True: time.sleep(0.1)\n",
            )
            installer.write_text(
                "import sys\n"
                "args=sys.argv\n"
                "assert args[1]=='check-release' and '--require-turkish-answer' in args\n"
                f"assert args[args.index('--model')+1]=={TAG!r}\n"
                f"assert args[args.index('--local-chat-preload-sha256')+1]=={PIN!r}\n"
                "print(" + repr("\n".join(map(json.dumps, rows()))) + ")\n",
            )
            with patch.object(check, "REGISTRY", worker), patch.object(check, "INSTALLER", installer), \
                    patch.dict(check.os.environ, {"OLLAMA_HOST": "http://alias:99", "HTTPS_PROXY": "http://proxy:99"}):
                result = check.run(fixture_args())
            self.assertEqual(result["status"], "local_staged_model_and_app_check_passed")
            self.assertIs(result["selections_changed"], False)

    def test_foreground_needs_exact_selected_app_and_no_device_key_argument(self):
        args = fixture_args()
        args.serve = True
        with patch.object(check, "_child", side_effect=AssertionError("unexpected child")):
            with self.assertRaises(check.Blocked):
                check.run(args)
            args.expect_app = args.index_sha256
            with self.assertRaises(check.Blocked):
                check.run(args)

    def test_foreground_rejects_changed_ready_identity_and_accepts_only_local_installed_app(self):
        args = fixture_args()
        ready = {**rows()[0], "model_acceptance": "not_run"}
        self.assertEqual(check._serve_proof(ready, args), "https://127.0.0.1:16090/cihaz")
        for field in ("commit", "scope", "url", "status", "model_acceptance"):
            with self.subTest(field=field), self.assertRaises(check.Blocked):
                check._serve_proof({**ready, field: "unexpected"}, args)

    def test_wrong_port_rejects_before_child_creation(self):
        args = fixture_args()
        args.core_port = args.ollama_port
        with patch.object(check, "_child", side_effect=AssertionError("unexpected child")), self.assertRaises(check.Blocked):
            check.run(args)


if __name__ == "__main__":
    unittest.main()
