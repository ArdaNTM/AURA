"""Exercise the actual local operator command with tiny GGUF metadata fixtures."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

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

    def test_selected_model_is_inspected_without_hashing_it_twice(self):
        directory, pin = self.transfer("single-pass")
        q4 = directory / "aura-qwen3-4b-Q4_K_M.gguf"
        q5 = directory / "aura-qwen3-4b-Q5_K_M.gguf"
        with patch.object(produce, "file_summary", wraps=produce.file_summary) as hashed, \
                patch.object(produce.inspect_gguf, "inspect", wraps=produce.inspect_gguf.inspect) as inspected:
            registry.checked_transfer(directory, pin, selected="Q4_K_M")
        inspected.assert_called_once()
        self.assertEqual(inspected.call_args.args[0], q4)
        self.assertNotIn(q4, [call.args[0] for call in hashed.call_args_list])
        self.assertIn(q5, [call.args[0] for call in hashed.call_args_list])
        # Inactive variant is still digest checked; same-size corruption denies selection.
        data = q5.read_bytes()
        q5.write_bytes(data[:-1] + bytes([data[-1] ^ 1]))
        with self.assertRaises(produce.Invalid):
            registry.checked_transfer(directory, pin, selected="Q4_K_M")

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

    @staticmethod
    def create_store(root, choice, _binary, _digest):
        import shutil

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

    def test_prepared_manifest_and_blob_pins_enforced_on_select_and_rollback(self):
        from unittest.mock import patch
        from types import SimpleNamespace

        a, b = self.transfer("first"), self.transfer("second")
        self.register(a)
        self.register(b)
        stores = self.root / "private-stores"
        stores.mkdir(mode=0o700)

        with patch.object(staged, "stage", side_effect=self.create_store) as child:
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

    def test_selected_model_runs_only_one_confirmed_gpu_job_and_fails_closed(self):
        import fcntl
        from http.server import BaseHTTPRequestHandler, HTTPServer
        from threading import Thread
        from types import SimpleNamespace

        source = self.transfer("approved")
        self.register(source)
        store = self.root / "private-stores"
        store.mkdir(mode=0o700)
        gpu = self.root / "shared-gpu-lease"
        gpu.mkdir(mode=0o700)
        active = source[1] + ":Q4_K_M"
        with patch.object(staged, "stage", side_effect=self.create_store):
            receipt = registry.run(SimpleNamespace(operation="stage-ollama",
                registry=self.registry, manifest_sha256=source[1], quantization="Q4_K_M",
                store_root=store, ollama_binary=Path(sys.executable), ollama_sha256="1"*64))["runtime"]
        self.call("select-staged", "--store-root", store, "--manifest-sha256", source[1],
                  "--quantization", "Q4_K_M", "--expect-active", "none")
        tag, pin = receipt["ollama_tag"], receipt["ollama_manifest_sha256"]
        self.assertGreater(len(tag.split(":")[1]), 63)
        baseline = (self.registry / "selection.json").read_bytes()
        settings = {"context_length": 2048, "size_vram": 1024**3, "digest": pin}
        posts = []
        probed = []

        class Runtime(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def answer(self, data, status=200):
                content = json.dumps(data).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(content)))
                self.end_headers()
                self.wfile.write(content)

            def do_GET(self):
                probed.append(self.path)
                row = {"name": tag, "digest": settings["digest"], "details": {"format": "gguf"}}
                if self.path == "/api/tags":
                    self.answer({"models": [row]})
                elif self.path == "/api/ps":
                    self.answer({"models": [{**row, "size_vram": settings["size_vram"],
                                             "context_length": settings["context_length"]}]})
                else:
                    self.answer({}, 404)

            def do_POST(self):
                posts.append((self.path, json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
                self.answer({"model": tag, "done": True, "done_reason": "stop",
                             "message": {"role": "assistant", "content": "Ankara"}})

        message = b'{"message":"Turkiye baskenti?"}\n'
        request_sha = hashlib.sha256(message).hexdigest()
        with HTTPServer(("127.0.0.1", 0), Runtime) as server:
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                def run(suffix, *, expected=2, selection=active, approval=request_sha):
                    path = self.root / suffix
                    if not path.exists():
                        path.mkdir(mode=0o700)
                        request = path / "request.json"
                        request.write_bytes(message)
                        request.chmod(0o600)
                    report = self.call("infer-selected-gpu", "--expect-active", selection,
                        "--store-root", store, "--job-directory", path, "--request-sha256", approval,
                        "--gpu-lease-dir", gpu, "--max-vram-mib", "2048",
                        "--port", server.server_port, "--max-tokens", "24", expected=expected)
                    self.assertEqual((self.registry / "selection.json").read_bytes(), baseline)
                    if expected and suffix != "approved-job":
                        self.assertFalse((path / "result.json").exists())
                    return path, report

                no_file = self.root / "no-request-bytes"
                no_file.mkdir(mode=0o700)
                with patch.dict(settings, {"size_vram": 0}):
                    result = self.invoke("infer-selected-gpu", "--expect-active", active,
                        "--store-root", store, "--job-directory", no_file, "--request-sha256", request_sha,
                        "--gpu-lease-dir", gpu, "--max-vram-mib", "2048", "--port", server.server_port)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertIn("Yeterli GPU belleği bildirilmedi", result.stderr)
                self.assertEqual(probed, ["/api/tags", "/api/ps"])
                self.assertEqual(list(no_file.iterdir()), [])
                run("bad-approval", approval="2"*64)
                run("stale-selection", selection=source[1]+":Q5_K_M")
                settings["digest"] = "2"*64
                run("wrong-runtime")
                settings["digest"] = pin
                for field, rejected in (("size_vram", 0), ("size_vram", 3*1024**3),
                                        ("context_length", 4096)):
                    with patch.dict(settings, {field: rejected}):
                        run(field+str(rejected))
                fd = registry.private_dir(gpu)
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    run("busy-gpu")
                finally:
                    import os
                    os.close(fd)
                self.assertEqual(posts, [])

                job, report = run("approved-job", expected=0)
                self.assertEqual(report["status"], "local_result_ready")
                self.assertEqual(report["active_release"], active)
                self.assertEqual(report["ollama_tag"], tag)
                self.assertEqual(report["ollama_manifest_sha256"], pin)
                self.assertEqual(report["context"], 2048)
                result = (job / "result.json").read_bytes()
                self.assertEqual(hashlib.sha256(result).hexdigest(), report["result_sha256"])
                self.assertEqual(json.loads(result)["reply"]["text"], "Ankara")
                run("approved-job")
                self.assertEqual(posts, [("/api/chat", {
                    "model": tag, "stream": False, "keep_alive": "2m",
                    "options": {"num_ctx": 2048, "num_predict": 24, "temperature": 0.0},
                    "messages": [{"role": "user", "content": "Turkiye baskenti?"}],
                })])
            finally:
                server.shutdown()
                thread.join(2)

    def test_one_shot_cuda_daemon_is_bounded_and_private(self):
        import fcntl
        import os
        import socket
        from types import SimpleNamespace

        source = self.transfer("cuda")
        self.register(source)
        stores = self.root / "stages"
        stores.mkdir(mode=0o700)
        lease = self.root / "shared-gpu"
        lease.mkdir(mode=0o700)
        active = source[1] + ":Q4_K_M"
        with patch.object(staged, "stage", side_effect=self.create_store):
            receipt = registry.run(SimpleNamespace(operation="stage-ollama",
                registry=self.registry, manifest_sha256=source[1], quantization="Q4_K_M",
                store_root=stores, ollama_binary=Path(sys.executable), ollama_sha256="1"*64))["runtime"]
        self.call("select-staged", "--store-root", stores, "--manifest-sha256", source[1],
                  "--quantization", "Q4_K_M", "--expect-active", "none")
        original = (self.registry / "selection.json").read_bytes()
        traces = self.root / "test-trace"
        uuid = "GPU-12345678-0000-0000-0000-000000000001"
        binary = self.root / "fixture-ollama"
        fixture = r'''#!/usr/bin/python3
from pathlib import Path
from http.server import BaseHTTPRequestHandler, HTTPServer
import os, json, sys
assert sys.argv[1:] == ["serve"]
assert set(os.environ) - {"LC_CTYPE"} == {"HOME", "PATH", "TMPDIR", "OLLAMA_HOST", "OLLAMA_MODELS",
  "OLLAMA_NO_CLOUD", "OLLAMA_NOPRUNE", "OLLAMA_NUM_PARALLEL", "OLLAMA_MAX_LOADED_MODELS",
  "CUDA_VISIBLE_DEVICES", "ROCR_VISIBLE_DEVICES", "OLLAMA_CONTEXT_LENGTH"}
assert os.environ["CUDA_VISIBLE_DEVICES"] == UUID and os.environ["ROCR_VISIBLE_DEVICES"] == "-1"
assert os.environ["OLLAMA_HOST"] == "127.0.0.1:0" and os.environ["OLLAMA_CONTEXT_LENGTH"] == "2048"
row = {"name": TAG, "digest": PIN, "details":{"format":"gguf"}, "context_length":2048, "size_vram":VRAM}
trace = Path(TRACE)
def log(key):
    with trace.open("a") as out:
        out.write(str(key) + chr(10))
class Handler(BaseHTTPRequestHandler):
    def send(self,value):
        payload=json.dumps(value).encode()
        self.send_response(200); self.send_header("Content-Type","application/json")
        self.send_header("Content-Length",str(len(payload))); self.end_headers(); self.wfile.write(payload)
    def do_GET(self):
        assert self.path in {"/api/tags","/api/ps"}
        self.send({"models":[row]})
    def do_POST(self):
        body=json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        assert self.path == "/api/chat" and body["model"] == TAG and body["options"]["num_ctx"] == 2048
        if body["messages"] == []:
            log("preload")
            self.send({"done":True,"model":TAG,"done_reason":"load"})
        else:
            assert body["messages"] == [{"role":"user","content":"Ankara?"}]
            log("private")
            self.send({"model":TAG,"done":True,"done_reason":"stop",
                "message":{"role":"assistant","content":"Ankara"}})
with HTTPServer(("127.0.0.1",0),Handler) as server:
    port = server.server_address[1]
    log(port)
    print(f"Listening on 127.0.0.1:{port} (version 0.40.21)",flush=True)
    server.serve_forever()
'''
        def setup(vram):
            header = "".join(f"{key} = {value!r}\n" for key, value in {
                "TAG":receipt["ollama_tag"], "PIN":receipt["ollama_manifest_sha256"],
                "UUID":uuid, "VRAM":vram, "TRACE":str(traces)}.items())
            binary.write_text(fixture.replace("from pathlib import Path", header + "from pathlib import Path"))
            binary.chmod(0o700)
            traces.unlink(missing_ok=True)

        def args(job, approved):
            return ("--store-root", stores, "--expect-active", active, "--ollama-binary", binary,
                    "--ollama-sha256", hashlib.sha256(binary.read_bytes()).hexdigest(),
                    "--gpu-uuid", uuid, "--gpu-lease-dir", lease, "--max-vram-mib", 4096,
                    "--job-directory", job, "--request-sha256", approved)

        def closed():
            rows = traces.read_text().splitlines()
            with socket.socket() as sock:
                sock.settimeout(1)
                self.assertNotEqual(sock.connect_ex(("127.0.0.1", int(rows[0]))), 0)
            self.assertFalse(list(stores.glob(".aura-serving-*")))
            return rows[1:]

        job = self.root / "prompt"
        job.mkdir(mode=0o700)
        data = b'{"message":"Ankara?"}'
        approval = hashlib.sha256(data).hexdigest()
        setup(1536 * (1024**2))
        self.call("run-selected-cuda-job", *args(job, approval), expected=2)
        self.assertFalse(traces.exists(), "No startup without operator preload permission")
        fd = os.open(lease, os.O_RDONLY)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.call("run-selected-cuda-job", *args(job, approval), "--allow-empty-preload", expected=2)
            self.assertFalse(traces.exists(), "No startup while GPU lease is held")
        finally:
            os.close(fd)

        # CPU-only runtime declines before even opening the missing input.
        setup(0)
        denied = self.invoke("run-selected-cuda-job", *args(job, approval), "--allow-empty-preload")
        self.assertEqual(denied.returncode, 2, denied.stderr)
        self.assertIn("Yeterli GPU belleği", denied.stderr)
        self.assertEqual(closed(), ["preload"])
        self.assertFalse((job / "result.json").exists())
        setup(4608 * (1024**2))
        denied = self.invoke("run-selected-cuda-job", *args(job, approval), "--allow-empty-preload")
        self.assertEqual(denied.returncode, 2, denied.stderr)
        self.assertIn("GPU bellek üst sınırı", denied.stderr)
        self.assertEqual(closed(), ["preload"])
        self.assertFalse((job / "result.json").exists())
        (job / "request.json").write_bytes(data)
        (job / "request.json").chmod(0o600)
        setup(1536 * (1024**2))
        self.call("run-selected-cuda-job", *args(job, "b" * 64), "--allow-empty-preload", expected=2)
        self.assertEqual(closed(), ["preload"])
        setup(1536 * (1024**2))
        result = self.call("run-selected-cuda-job", *args(job, approval), "--allow-empty-preload")
        self.assertEqual(closed(), ["preload", "private"])
        self.assertEqual(result["status"], "local_result_ready")
        result_bytes = (job / "result.json").read_bytes()
        self.assertEqual(hashlib.sha256(result_bytes).hexdigest(), result["result_sha256"])
        self.assertEqual(json.loads(result_bytes)["reply"]["text"], "Ankara")
        self.assertEqual((self.registry / "selection.json").read_bytes(), original)
        self.assertEqual(staged.inspect(stores, self.call("show")["active"]), receipt)

    def test_serve_selected_no_mutation_stale_or_unstaged_and_busy_port(self):
        import os
        import selectors
        import signal
        import socket
        from types import SimpleNamespace
        from unittest.mock import patch

        a, b = self.transfer("first"), self.transfer("second")
        self.register(a)
        self.register(b)
        stores = self.root / "private-stores"
        stores.mkdir(mode=0o700)
        prepare = lambda item, quant: SimpleNamespace(
            operation="stage-ollama", registry=self.registry, manifest_sha256=item[1], quantization=quant,
            store_root=stores, ollama_binary=Path(sys.executable), ollama_sha256="1"*64,
        )
        with patch.object(staged, "stage", side_effect=self.create_store):
            original = registry.run(prepare(a, "Q4_K_M"))["runtime"]
            newer = registry.run(prepare(b, "Q5_K_M"))["runtime"]
        first, second = a[1] + ":Q4_K_M", b[1] + ":Q5_K_M"
        self.call("select-staged", "--store-root", stores, "--manifest-sha256", a[1],
                  "--quantization", "Q4_K_M", "--expect-active", "none")
        blob = "sha256-" + original["gguf_sha256"]
        first_gguf = Path(original["model_store"]) / "blobs" / blob
        old_bytes = first_gguf.read_bytes()
        binary = self.root / "fixture-ollama"
        # This child also deletes content from its own disposable store after
        # readiness, exercising isolation rather than simply asserting paths.
        program = """#!/usr/bin/python3
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
import hashlib, json, os, sys
assert sys.argv[1:] == ["serve"]
assert set(os.environ) - {"LC_CTYPE"} == {"HOME", "PATH", "TMPDIR", "OLLAMA_HOST", "OLLAMA_MODELS", "OLLAMA_NO_CLOUD",
    "OLLAMA_NOPRUNE", "OLLAMA_NUM_PARALLEL", "OLLAMA_MAX_LOADED_MODELS", "CUDA_VISIBLE_DEVICES", "ROCR_VISIBLE_DEVICES"}
assert os.environ["OLLAMA_NO_CLOUD"] == "1"
root = Path(os.environ["OLLAMA_MODELS"])
assert root.name == "models" and root.parent.name.startswith(".aura-serving-")
model = next(root.glob("manifests/*/library/aura-local/*"), None)
model = model or next(root.glob("manifests-v2/*/library/aura-local/*"))
class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/api/tags":
            payload = json.dumps({"models": [{"name": "aura-local:" + model.name,
                "digest": hashlib.sha256(model.read_bytes()).hexdigest()}]}).encode()
        elif self.path == "/test-disposable-mutation":
            model.unlink()
            payload = b'{"ok": true}'
        else:
            payload = b'{"unexpected": true}'
        self.send_response(200)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)
host, port = os.environ["OLLAMA_HOST"].split(":")
with HTTPServer((host, int(port)), Handler) as server:
    print("Listening on " + host + ":" + port + " (version 0.40.21)", flush=True)
    server.serve_forever()
"""
        binary.write_text(program)
        binary.chmod(0o700)
        restore = self.registry / "selection.json"
        expected_config = restore.read_bytes()
        identity = hashlib.sha256(binary.read_bytes()).hexdigest()

        def args(port, active=first, pin=identity):
            return ("--store-root", stores, "--expect-active", active, "--ollama-binary", binary,
                    "--ollama-sha256", pin, "--port", str(port), "--ready-timeout", "4")

        with socket.socket() as held:
            held.bind(("127.0.0.1", 0))
            held.listen()
            port = held.getsockname()[1]
            self.call("serve-selected", *args(port, active=second), expected=2)
            self.call("serve-selected", *args(port, pin="0" * 64), expected=2)
            self.call("serve-selected", *args(port), expected=2)
        # A listener can bind successfully and still claim the wrong model.
        binary.write_text(program.replace('hashlib.sha256(model.read_bytes()).hexdigest()', '"a" * 64'))
        self.call("serve-selected", *args(port, pin=hashlib.sha256(binary.read_bytes()).hexdigest()), expected=2)
        binary.write_text(program)
        self.assertEqual(len(list(stores.iterdir())), 2)
        self.assertEqual(restore.read_bytes(), expected_config)

        def live(active, expected):
            proc = subprocess.Popen(
                [sys.executable, "-B", str(SCRIPTS / "release_registry.py"), "serve-selected",
                 "--registry", str(self.registry), *map(str, args(port, active))],
                env={**os.environ, "HTTP_PROXY": "http://example.test", "OLLAMA_API_KEY": "not-a-real-key",
                     "OLLAMA_HOST": "0.0.0.0:11434", "LD_PRELOAD": ""},
                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            )
            try:
                with selectors.DefaultSelector() as selector:
                    selector.register(proc.stdout, selectors.EVENT_READ)
                    self.assertTrue(selector.select(timeout=6), "ready JSON never written")
                readiness = json.loads(proc.stdout.readline())
                self.assertEqual(readiness, {"status": "selected_model_serving",
                    "endpoint": f"http://127.0.0.1:{port}", "ollama_tag": expected["ollama_tag"],
                    "ollama_manifest_sha256": expected["ollama_manifest_sha256"]})
                self.call("rollback-staged", "--store-root", stores, "--expect-active", active, expected=2)
                self.assertEqual(staged.request(port, "GET", "/test-disposable-mutation"), {"ok": True})
            finally:
                proc.terminate()
                out, err = proc.communicate(timeout=10)
                self.assertEqual(proc.returncode, 128 + signal.SIGTERM, (out, err))
            self.assertEqual(len(list(stores.iterdir())), 2)
            with socket.socket() as sock:
                sock.settimeout(1)
                self.assertNotEqual(sock.connect_ex(("127.0.0.1", port)), 0)

        live(first, original)
        self.assertEqual(restore.read_bytes(), expected_config)
        self.assertEqual(first_gguf.read_bytes(), old_bytes)
        self.assertEqual(staged.inspect(stores, self.call("show")["active"]), original)
        self.call("select-staged", "--store-root", stores, "--manifest-sha256", b[1],
                  "--quantization", "Q5_K_M", "--expect-active", first)
        live(second, newer)
        rolled = self.call("rollback-staged", "--store-root", stores, "--expect-active", second)
        self.assertEqual(rolled["runtime"], original)
        self.assertNotEqual(newer["ollama_tag"], original["ollama_tag"])
        live(first, original)
