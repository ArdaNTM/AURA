"""Exercise the actual local operator command with tiny GGUF metadata fixtures."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from test_inspect_gguf import candidate

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts" / "model_factory"
sys.path.insert(0, str(SCRIPTS))
import produce_gguf as produce
import release_registry as registry
import stage_ollama as staged
sys.path.remove(str(SCRIPTS))


@unittest.skipUnless(sys.platform == "linux", "Release selection requires Linux private state")
class ReleaseRegistry(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.registry = self.root / "releases"
        self.call("init")

    def invoke(self, op, *args, registry=None):
        return subprocess.run(
            [sys.executable, "-B", str(SCRIPTS / "release_registry.py"), op,
             "--registry", str(registry if registry is not None else self.registry), *map(str, args)],
            capture_output=True, text=True, timeout=5)

    def call(self, op, *args, expected=0, registry=None):
        result = self.invoke(op, *args, registry=registry)
        self.assertEqual(result.returncode, expected, result.stderr)
        if expected:
            self.assertEqual(result.stdout, "")
            self.assertNotIn(str(self.root), result.stderr)
            return None
        return json.loads(result.stdout)

    def transfer(self, suffix, *, unsafe=False):
        directory = self.root / suffix
        directory.mkdir(mode=0o700)
        for label, code in (("Q4_K_M", 15), ("Q5_K_M", 17)):
            name = f"aura-qwen3-4b-{label}.gguf"
            (directory / name).write_bytes(candidate(quant=code))
            config = produce.modelfile(name, 2048)
            if unsafe:
                config = config.replace(f"./{name}", "remote:latest")
            (directory / f"Modelfile.{label}").write_text(config)
        (directory / produce.CHANGES).write_text("Local release " + suffix)
        (directory / "LICENSE").write_text("fixture license")
        manifest = directory / produce.MANIFEST
        produce.write_json(manifest, {"schema": 1, "model": produce.MODEL_ID, "revision": "a" * 40,
                                     "llama_commit": produce.LLAMA_COMMIT, "files": {
                                         name: produce.file_summary(directory / name) for name in produce.RELEASE_NAMES
                                     }})
        return directory, hashlib.sha256(manifest.read_bytes()).hexdigest()

    def register(self, transfer, **kwargs):
        path, digest = transfer
        return self.call("register", "--directory", path, "--manifest-sha256", digest, **kwargs)

    def select(self, digest, quant, active="none", **kwargs):
        return self.call("select", "--manifest-sha256", digest, "--quantization", quant,
                         "--expect-active", active, **kwargs)

    def test_select_and_rollback_do_not_touch_model_artifacts(self):
        a, b = self.transfer("first"), self.transfer("second")
        self.assertEqual(self.call("show"), {"status": "unselected"})
        self.register(a)
        self.register(b)
        self.register(a, expected=2)
        first = self.select(a[1], "Q4_K_M")
        self.assertEqual(first["active"]["ollama_tag"], f"aura-local:{a[1]}-q4_k_m")
        first_id = a[1] + ":Q4_K_M"
        self.select(b[1], "Q5_K_M", first_id)
        self.call("rollback", "--expect-active", first_id, expected=2)
        second_id = b[1] + ":Q5_K_M"
        self.assertEqual(self.call("rollback", "--expect-active", second_id)["active"], first["active"])
        self.assertEqual(self.call("show")["previous"]["manifest_sha256"], b[1])
        self.assertTrue(all(path.stat().st_mode & 0o777 == 0o600 for path in self.registry.iterdir()))
        self.assertTrue((a[0] / produce.MANIFEST).is_file())

    def test_candidate_rechecks_registered_model_without_changing_activation(self):
        a, b = self.transfer("first"), self.transfer("second")
        self.register(a)
        self.register(b)

        def lookup(transfer, *, expected=0):
            return self.call("candidate", "--manifest-sha256", transfer[1], "--quantization",
                             "Q5_K_M", expected=expected)

        inspected = lookup(b)
        self.assertEqual(inspected["status"], "registered_candidate_not_model_accepted")
        self.assertEqual(inspected["candidate"]["ollama_tag"], f"aura-local:{b[1]}-q5_k_m")
        self.assertEqual(inspected["candidate"]["modelfile"], str(b[0] / "Modelfile.Q5_K_M"))
        self.assertEqual(inspected["candidate"]["gguf_sha256"],
                         produce.file_summary(b[0] / "aura-qwen3-4b-Q5_K_M.gguf")["sha256"])
        state = self.registry / "selection.json"
        self.assertFalse(state.exists())
        self.select(a[1], "Q4_K_M")
        before = state.read_bytes()
        self.assertEqual(lookup(b), inspected)
        lookup((None, "0" * 64), expected=2)
        (b[0] / "aura-qwen3-4b-Q5_K_M.gguf").write_bytes(b"tampered")
        lookup(b, expected=2)
        self.assertEqual(state.read_bytes(), before)

    def test_failed_rollback_keeps_previous_selection(self):
        a, b = self.transfer("first"), self.transfer("second")
        self.register(a)
        self.register(b)
        self.select(a[1], "Q4_K_M")
        self.select(b[1], "Q5_K_M", a[1] + ":Q4_K_M")
        state = self.registry / "selection.json"
        before = state.read_bytes()
        (a[0] / "aura-qwen3-4b-Q4_K_M.gguf").write_bytes(b"tampered")
        self.call("rollback", "--expect-active", b[1] + ":Q5_K_M", expected=2)
        self.assertEqual(state.read_bytes(), before)

    def test_refuses_untrusted_modelfile_registry_symlink_or_unknown_hash(self):
        self.register(self.transfer("unknown-from", unsafe=True), expected=2)
        self.select("0" * 64, "Q4_K_M", expected=2)
        alias = self.root / "alias"
        alias.symlink_to(self.registry)
        self.call("show", expected=2, registry=alias)
        self.call("init", expected=2)

    def test_isolated_stage_wrong_binary_pin_and_stale_activation_do_not_replace_selection(self):
        previous, candidate = self.transfer("previous"), self.transfer("candidate")
        self.register(previous)
        self.register(candidate)
        self.select(previous[1], "Q4_K_M")
        snapshot = (self.registry / "selection.json").read_bytes()
        stores = self.root / "private-stores"
        stores.mkdir(mode=0o700)
        key = ("--manifest-sha256", candidate[1], "--quantization", "Q5_K_M")
        self.call("stage-ollama", "--store-root", stores, *key, "--ollama-binary",
                  Path(sys.executable).resolve(), "--ollama-sha256", "0"*64, expected=2)
        self.assertEqual(list(stores.iterdir()), [])
        self.call("select-staged", "--store-root", stores, *key, "--expect-active", "none", expected=2)
        self.call("select-staged", "--store-root", stores, *key, "--expect-active",
                  previous[1] + ":Q4_K_M", expected=2)
        self.assertEqual((self.registry / "selection.json").read_bytes(), snapshot)

    def test_prepared_manifest_and_blob_pins_enforced_on_select_and_rollback(self):
        from unittest.mock import patch
        from types import SimpleNamespace
        import shutil

        a, b = self.transfer("first"), self.transfer("second")
        self.register(a)
        self.register(b)
        stores = self.root / "private-stores"
        stores.mkdir(mode=0o700)

        def create_store(root, choice, _binary, _digest):
            prepared = staged.store_path(root, choice)
            prepared.mkdir(mode=0o700)
            models = prepared / "models"
            models.mkdir(mode=0o700)
            blobs = models / "blobs"
            blobs.mkdir()
            manifests = models / "manifests/registry.ollama.ai/library/aura-local"
            manifests.mkdir(parents=True)
            blob = Path(choice["modelfile"]).parent / f'aura-qwen3-4b-{choice["quantization"]}.gguf'
            shutil.copyfile(blob, blobs / ("sha256-" + choice["gguf_sha256"]))
            config = b"{}"
            config_sha = hashlib.sha256(config).hexdigest()
            (blobs / ("sha256-" + config_sha)).write_bytes(config)
            manifest = manifests / prepared.name
            produce.write_json(manifest, {"schemaVersion": 2, "config": {
                "digest": "sha256:" + config_sha, "size": len(config)}, "layers": [{
                "mediaType": "application/vnd.ollama.image.model", "size": blob.stat().st_size,
                "digest": "sha256:" + choice["gguf_sha256"],
            }]})
            if choice["quantization"] == "Q5_K_M":
                pin = produce.file_summary(manifest)["sha256"]
                native = models / "manifests-v2/ollama.com/library/aura-local" / prepared.name
                native.parent.mkdir(parents=True)
                manifest.rename(blobs / ("sha256-" + pin))
                shutil.rmtree(models / "manifests")
                native.symlink_to("../../../../blobs/sha256-" + pin)
                manifest = blobs / ("sha256-" + pin)
            receipt = {"schema": 1, **{k: choice[k] for k in (
                "manifest_sha256", "gguf_sha256", "quantization", "ollama_tag")},
                       "ollama_manifest_sha256": produce.file_summary(manifest)["sha256"]}
            produce.write_json(prepared / staged.RECEIPT, receipt)
            return staged.inspect(root, choice)

        with patch.object(staged, "stage", side_effect=create_store) as child:
            for source, quant in ((a, "Q4_K_M"), (b, "Q5_K_M")):
                args = SimpleNamespace(operation="stage-ollama", registry=self.registry,
                                       manifest_sha256=source[1], quantization=quant, store_root=stores,
                                       ollama_binary=Path(sys.executable), ollama_sha256="1"*64)
                self.assertEqual(registry.run(args)["status"], "ollama_staged_not_quality_accepted")
                self.assertEqual(registry.run(args)["status"], "ollama_staged_not_quality_accepted")
            self.assertEqual(child.call_count, 2)

        def select(item, quant, expected_active):
            return self.call("select-staged", "--store-root", stores, "--manifest-sha256",
                             item[1], "--quantization", quant, "--expect-active", expected_active)
        first = select(a, "Q4_K_M", "none")
        select(b, "Q5_K_M", a[1] + ":Q4_K_M")
        rolled = self.call("rollback-staged", "--store-root", stores, "--expect-active", b[1] + ":Q5_K_M")
        self.assertEqual(rolled["runtime"], first["runtime"])
        state = self.registry / "selection.json"
        snapshot = state.read_bytes()
        bad = stores / (b[1] + "-q5_k_m") / "models/manifests-v2/ollama.com/library/aura-local" / (b[1] + "-q5_k_m")
        bad.unlink()
        bad.symlink_to(self.root / "other-tenant")
        self.call("rollback-staged", "--store-root", stores, "--expect-active", a[1] + ":Q4_K_M", expected=2)
        self.assertEqual(state.read_bytes(), snapshot)
