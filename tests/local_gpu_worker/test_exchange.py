from contextlib import closing
import fcntl
import hashlib
import http.client
import json
import os
from pathlib import Path
import selectors
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import unittest

from test_worker import ANSWER, DIGEST, TAG, endpoint

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
SCRIPT = SCRIPTS / "local_gpu_exchange.py"
HANDOFF = SCRIPTS / "local_gpu_handoff.py"
MESSAGE = '{"message":"Bu sabit Türkçe GPU aktarım testi."}'
TOKEN = "aura-gpu-" + "x" * 43
COMPLETED_CALLS = ["/api/tags", "/api/ps", "/api/tags", "/api/ps", "/api/chat", "/api/tags", "/api/ps"]
DROP = """
import importlib.util
import sys
filename, drop = sys.argv[1:3]
spec = importlib.util.spec_from_file_location("exchange", filename)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
if drop == "before":
    module.Exchange.do_POST = lambda handler: None
elif drop == "hold_post":
    import pathlib
    import time
    handle_post = module.Exchange.do_POST
    signals = pathlib.Path(sys.argv[sys.argv.index("--directory") + 1]).parent
    def held_post(handler):
        (signals / "receiving").touch()
        until = time.monotonic() + 4
        while not (signals / "deliver").exists() and time.monotonic() < until:
            time.sleep(.02)
        handle_post(handler)
    module.Exchange.do_POST = held_post
elif drop == "staged":
    import os
    import signal
    module.run = lambda *a, **k: os.kill(os.getpid(), signal.SIGKILL)
elif drop == "claimed":
    import os
    import signal
    respond = module.Exchange.respond
    def stop_after_claim(handler, code, *args):
        if handler.command == "GET" and code == 200:
            os.kill(os.getpid(), signal.SIGKILL)
        return respond(handler, code, *args)
    module.Exchange.respond = stop_after_claim
else:
    respond = module.Exchange.respond
    def drop_after(handler, code, *args):
        if handler.command != "POST" or code != 200:
            return respond(handler, code, *args)
        handler.close_connection = True
    module.Exchange.respond = drop_after
sys.argv = [filename, *sys.argv[3:]]
sys.exit(module.main())
"""


@unittest.skipUnless(sys.platform == "linux" and shutil.which("openssl"), "Needs Linux and OpenSSL")
class LocalHttpsWorker(unittest.TestCase):
    def profile(self, root, *, drop=None, message=MESSAGE, resource_limits=(), token=TOKEN, model_tag=TAG):
        for name in ("controller", "worker", "reject", "lease"):
            (root / name).mkdir(mode=0o700)
        key = root / "channel-key"
        key.write_text(token + "\n", encoding="ascii")
        key.chmod(0o600)
        wrong_key = root / "other-key"
        wrong_key.write_text("aura-gpu-" + "y" * 43 + "\n", encoding="ascii")
        wrong_key.chmod(0o600)
        cert, tls_key = root / "tls.crt", root / "tls.key"
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
                        "-subj", "/CN=fixture", "-addext", "subjectAltName=IP:127.0.0.1",
                        "-out", cert, "-keyout", tls_key], check=True, capture_output=True)
        tls_key.chmod(0o600)
        cert_sha = hashlib.sha256(ssl.PEM_cert_to_DER_cert(cert.read_text())).hexdigest()
        prep = subprocess.run([sys.executable, "-B", HANDOFF, "prepare", "--directory", root / "controller"],
                              input=message, text=True, capture_output=True, check=True, timeout=5)
        request_sha = json.loads(prep.stdout)["request_sha256"]
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        args = ["--model", model_tag, "--model-sha256", DIGEST, "--request-sha256", request_sha,
                "--channel-port", str(port), *resource_limits]
        daemon = self.offer(root, key, cert, args, drop=drop)
        return key, wrong_key, cert, cert_sha, request_sha, args, daemon

    def batch_fixture(self, root, port, jobs, *, ceiling=1048576):
        workers = root / "batch"
        workers.mkdir(mode=0o700)
        lease = root / "batch-lease"
        lease.mkdir(mode=0o700)
        rows = []
        peers = []
        for index, drop in jobs:
            server = root / index
            server.mkdir(mode=0o700)
            used = f"aura-gpu-{index * 43}"
            key, _, cert, cert_sha, request_sha, values, peer = self.profile(
                server, message=json.dumps({"message": f"Türkçe güvenli ürün özeti {index}."}),
                token=used, drop=drop, resource_limits=("--max-vram-mib", str(ceiling)),
            )
            (workers / f"worker-{index}").mkdir(mode=0o700)
            shutil.copyfile(key, workers / f"token-{index}")
            (workers / f"token-{index}").chmod(0o600)
            shutil.copyfile(cert, workers / f"ca-{index}.crt")
            channel = int(values[values.index("--channel-port") + 1])
            rows.append(dict(directory=f"worker-{index}", channel_key=f"token-{index}",
                             trust_ca=f"ca-{index}.crt", channel_port=channel, offer_host_port=channel,
                             request_sha256=request_sha, server_cert_sha256=cert_sha))
            peers.append((server, peer))
        plan = workers / "approved.json"
        value = {"version":1, "model":TAG,"model_sha256":DIGEST, "budget": {
            "context": 2048, "max_tokens": 256, "min_vram_mib": 256, "max_vram_mib": ceiling,
        }, "jobs": rows}
        raw = json.dumps(value).encode()
        plan.write_bytes(raw)
        plan.chmod(0o600)
        prefix = [sys.executable, "-IB", SCRIPT]
        args = ["--plan", plan, "--plan-sha256", hashlib.sha256(raw).hexdigest()]
        run = [*prefix, "pull-batch", *args, "--gpu-lease-dir", lease, "--port", str(port),
               "--batch-seconds", "30", "--timeout", "8"]
        inspect = [*prefix, "inspect-batch", *args]

        return workers, lease, rows, peers, run, inspect

    def test_batch_secondary_profiles_preserve_resource_mapping_and_real_tls_results(self):
        for distinct in (False, True):
            with (self.subTest(distinct=distinct), tempfile.TemporaryDirectory() as name,
                  endpoint("warm" if distinct else "cpu") as (primary, primary_calls),
                  endpoint("warm") as (secondary, secondary_calls)):
                root = Path(name)
                workers, lease, rows, peers, run, _ = self.batch_fixture(
                    root, primary, (("a", None), ("b", None)), ceiling=1600,
                )
                for _, peer in peers:
                    self.addCleanup(self.close_server, peer)
                second_lease = root / "second-lease"
                second_lease.mkdir(mode=0o700)

                def invoke(*options):
                    return subprocess.run([*run, *options], capture_output=True, text=True, timeout=16)

                alt = ["--alternate-worker", str(secondary)]
                flag = "--confirm-independent-alternate-gpu"
                for rejected in ([*alt, second_lease], [*alt, lease, flag],
                                 ["--alternate-worker", str(rows[0]["channel_port"]), lease]):
                    self.assertEqual(invoke(*rejected).returncode, 2)
                self.assertEqual(primary_calls + secondary_calls, [])
                for server, _ in peers:
                    self.assertFalse((server / "controller/claim.json").exists())
                opt = [*alt, second_lease, flag] if distinct else [*alt, lease]
                held = os.open(lease, os.O_RDONLY | os.O_DIRECTORY)
                try:
                    fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    result = invoke(*opt)
                    if not distinct:
                        self.assertEqual(result.returncode, 3, result.stderr)
                        self.assertEqual([row["status"] for row in json.loads(result.stdout)["jobs"]],
                                         ["waiting_for_gpu"] * 2)
                        self.assertEqual(primary_calls + secondary_calls, [])
                        self.assertTrue(all(not (server / "controller/claim.json").exists()
                                            for server, _ in peers))
                finally:
                    os.close(held)
                if not distinct:
                    result = invoke(*opt)
                self.assertEqual(result.returncode, 0, result.stderr)
                report = json.loads(result.stdout)
                self.assertEqual([row.get("local_worker_profile") for row in report["jobs"]],
                                 ["alternate", "alternate"])
                self.assertEqual(sum(route == "/api/chat" for route, _ in primary_calls), 0)
                self.assertEqual(sum(route == "/api/chat" for route, _ in secondary_calls), 2)
                for i, (server, peer) in zip("ab", peers, strict=True):
                    _, err = peer.communicate(timeout=5)
                    self.assertEqual(peer.returncode, 0, err)
                    self.assertEqual((server / "controller/result.json").read_bytes(),
                                     (workers / f"worker-{i}/result.json").read_bytes())

    def test_batch_secondary_does_not_retry_after_disclosure(self):
        with (tempfile.TemporaryDirectory() as name, endpoint("tools") as (primary, primary_calls),
              endpoint("warm") as (secondary, secondary_calls)):
            workers, lease, _, peers, run, _ = self.batch_fixture(
                Path(name), primary, (("a", None),), ceiling=1600,
            )
            server, peer = peers[0]
            self.addCleanup(self.close_server, peer)
            for _ in range(2):
                result = subprocess.run([*run, "--alternate-worker", str(secondary), lease],
                                        capture_output=True, text=True, timeout=16)
                self.assertEqual(result.returncode, 3, result.stderr)
                self.assertEqual(json.loads(result.stdout)["jobs"][0]["status"], "attempted_no_result")
                self.assertEqual(sum(route == "/api/chat" for route, _ in primary_calls), 1)
                self.assertEqual(secondary_calls, [])
            self.assertTrue((server / "controller/claim.json").exists())
            self.assertTrue((workers / "worker-a/request.json").exists())
            self.assertFalse((workers / "worker-a/result.json").exists())

    def test_preflight_observes_only_fixed_inventory_without_credentials_or_offers(self):
        def probe(root, port, *, pin_offset=0, lease_path=None, expected_code=0, **limits):
            budget = {"context": 2048, "max_tokens": 64, "min_vram_mib": 256, "max_vram_mib": 1600}
            plan = root / "approved.json"
            raw = json.dumps({"version": 1, "model": TAG, "model_sha256": DIGEST,
                              "budget": {**budget, **limits}, "jobs": [
                {"directory": "task", "channel_key": "missing-channel-key",
                 "channel_port": 43205, "offer_host_port": 43206, "trust_ca": "missing-ca",
                 "server_cert_sha256": "1" * 64, "request_sha256": "a" * 64},
            ]}).encode()
            plan.write_bytes(raw)
            plan.chmod(0o600)
            before = {name: (root / name).read_bytes() for name in ("approved.json", "task/request.json")}
            approved = "b" * 64 if pin_offset else hashlib.sha256(raw).hexdigest()
            result = subprocess.run([sys.executable, "-IB", SCRIPT, "preflight-batch-worker",
                                     "--plan", plan, "--plan-sha256", approved,
                                     "--gpu-lease-dir", lease_path or root / "lease", "--port", str(port)],
                                    capture_output=True, text=True, timeout=15)
            self.assertEqual(result.returncode, expected_code, result.stderr)
            self.assertNotIn("DO NOT READ THIS REQUEST", result.stdout + result.stderr)
            self.assertNotIn("missing-channel-key", result.stdout + result.stderr)
            self.assertEqual({name: (root / name).read_bytes() for name in before}, before)
            self.assertEqual({path.name for path in (root / "task").iterdir()}, {"request.json"})
            return json.loads(result.stdout) if result.stdout else None

        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            (root / "lease").mkdir(mode=0o700)
            (root / "task").mkdir(mode=0o700)
            request = root / "task" / "request.json"
            request.write_bytes(b"DO NOT READ THIS REQUEST")
            request.chmod(0o600)
            statuses = [
                ("warm", {}, "ready_snapshot", 0),
                ("cold", {}, "vram_below_floor", 3),
                ("cpu", {}, "vram_below_floor", 3),
                ("warm", {"vram_mib": 1700}, "vram_above_ceiling", 3),
                ("warm", {"context_length": 4096}, "resident_context_mismatch", 3),
                ("warm", {"context_length": None}, "resident_context_mismatch", 3),
                ("remote", {}, "local_model_unverified", 3),
                ("redirect", {}, "local_model_unverified", 3),
            ]
            for mode, opts, status, code in statuses:
                with self.subTest(mode=mode, opts=opts), endpoint(mode, **opts) as (port, calls):
                    report = probe(root, port, expected_code=code)
                    self.assertEqual(report["status"], status)
                    self.assertFalse(report["job_claimed"])
                    self.assertFalse(report["model_invoked"])
                    self.assertEqual(report["approved_job_count"], 1)
                    self.assertEqual(report["schema"], "aura.local-gpu-worker-preflight.v1")
                    self.assertEqual(report["model_sha256"], DIGEST)
                    expected = [("/api/tags", None)]
                    if status != "local_model_unverified":
                        expected.append(("/api/ps", None))
                    self.assertEqual(calls, expected)
                    if status == "ready_snapshot":
                        self.assertEqual(report["ollama_reported_vram_bytes"], 1536 * (1024 ** 2))
                        self.assertEqual(report["ollama_reported_context"], 2048)

            with endpoint("warm") as (port, calls):
                probe(root, port, pin_offset=1, expected_code=2)
                probe(root, 43205, expected_code=2)
                probe(root, 43206, expected_code=2)
                probe(root, port, lease_path=root / "task", expected_code=2)
                lease_fd = os.open(root / "lease", os.O_RDONLY)
                try:
                    fcntl.flock(lease_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    self.assertEqual(probe(root, port, expected_code=3)["status"], "gpu_lease_busy")
                finally:
                    os.close(lease_fd)
                self.assertEqual(calls, [])

    def test_prepare_private_jobs_then_run_generated_plan_through_tls(self):
        def run(*argv, code=0):
            proc = subprocess.run([sys.executable, "-IB", SCRIPT, *argv],
                                  capture_output=True, text=True, timeout=30)
            self.assertEqual(proc.returncode, code, proc.stderr)
            return proc

        with tempfile.TemporaryDirectory() as name, endpoint("warm") as (model_port, requests):
            root = Path(name)
            lease = root / "lease"
            lease.mkdir(mode=0o700)
            source, out = root / "reviewed.json", root / "batch"
            cert, key = root / "tls.crt", root / "tls.key"
            subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
                            "-subj", "/CN=fixture", "-addext", "subjectAltName=IP:127.0.0.1",
                            "-out", cert, "-keyout", key], check=True, capture_output=True)
            key.chmod(0o600)
            cert_sha = hashlib.sha256(ssl.PEM_cert_to_DER_cert(cert.read_text())).hexdigest()
            with socket.socket() as first, socket.socket() as second:
                first.bind(("127.0.0.1", 0))
                second.bind(("127.0.0.1", 0))
                ports = [sock.getsockname()[1] for sock in (first, second)]
            items = [dict(directory=f"task-{i}", channel_key=f"key-{i}", trust_ca="peer.crt",
                          channel_port=port, offer_host_port=port, server_cert_sha256=cert_sha,
                          message=f"  Kısa Türkçe özeti hazırla {i}.  ") for i, port in enumerate(ports)]
            budget = {"context": 2048, "max_tokens": 256, "min_vram_mib": 256, "max_vram_mib": 1600}
            spec = dict(version=1, model=TAG, model_sha256=DIGEST, budget=budget, jobs=items)
            encoded = json.dumps(spec, ensure_ascii=False).encode()
            source.write_bytes(encoded)
            source.chmod(0o600)
            prep = ["prepare-batch", "--spec", source, "--output", out, "--spec-sha256"]
            run(*prep, "d" * 64, code=2)
            self.assertFalse(out.exists())
            # No tool, URL, path, or command extra fields; nothing is written on validation failure.
            invalid = json.dumps({**spec, "jobs": [{**items[0], "command": "ignored"}]}).encode()
            source.write_bytes(invalid)
            run(*prep, hashlib.sha256(invalid).hexdigest(), code=2)
            self.assertFalse(out.exists())
            source.write_bytes(encoded)
            source_pin = hashlib.sha256(encoded).hexdigest()
            prepared = run(*prep, source_pin)
            self.assertNotIn("Kısa Türkçe", prepared.stdout + prepared.stderr)
            data = json.loads(prepared.stdout)
            self.assertEqual(data["status"], "private_batch_prepared_not_started")
            self.assertEqual(requests, [])
            worker, controller = out / "worker", out / "controller"
            plan = worker / "approved.json"
            self.assertEqual(plan.read_bytes(), (controller / plan.name).read_bytes())
            self.assertNotIn("Kısa Türkçe".encode(), plan.read_bytes())
            self.assertEqual(hashlib.sha256(plan.read_bytes()).hexdigest(), data["plan_sha256"])
            self.assertEqual(plan.stat().st_mode & 0o777, 0o600)
            run(*prep, source_pin, code=2)  # Existing reviewed outputs are untouched.
            self.assertEqual(hashlib.sha256(plan.read_bytes()).hexdigest(), data["plan_sha256"])

            assignment = root / "assignment.json"
            shards = root / "assigned"
            caps = [{"name": f"worker-{i}", "capacity_vram_mib": 1600 + i, "max_jobs": 1,
                     "requests": [row["request_sha256"]]} for i, row in enumerate(data["jobs"])]

            def partition(workers, *, wrong_pin=False, code=0):
                raw = json.dumps({"version": 1, "plan_sha256": data["plan_sha256"],
                                  "workers": workers}).encode()
                assignment.write_bytes(raw)
                assignment.chmod(0o600)
                return run("partition-batch", "--plan", plan, "--plan-sha256", data["plan_sha256"],
                           "--assignment", assignment, "--assignment-sha256",
                           "d" * 64 if wrong_pin else hashlib.sha256(raw).hexdigest(),
                           "--output", shards, code=code)

            partition(caps, wrong_pin=True, code=2)
            partition([caps[0], {**caps[1], "requests": caps[0]["requests"]}], code=2)
            partition([caps[0], {**caps[1], "name": caps[0]["name"].upper()}], code=2)
            partition([caps[0], {**caps[1], "capacity_vram_mib": 1599}], code=2)
            (worker / "task-0" / "attempt-marker").touch()
            partition(caps, code=2)
            (worker / "task-0" / "attempt-marker").unlink()
            self.assertFalse(shards.exists())
            placed = json.loads(partition(caps).stdout)
            self.assertEqual(placed["status"], "private_partition_prepared_not_started")
            self.assertEqual(requests, [], "Partitions must not start or contact Ollama")
            index = shards / "partition.json"
            self.assertEqual(placed["partition_sha256"], hashlib.sha256(index.read_bytes()).hexdigest())
            self.assertEqual(index.stat().st_mode & 0o777, 0o600)
            partition(caps, code=2)
            self.assertEqual(placed["partition_sha256"], hashlib.sha256(index.read_bytes()).hexdigest())

            reports = root / "observations"
            reports.mkdir(mode=0o700)
            inventory = ["inventory-partition", "--controller-plan", controller / plan.name,
                         "--plan-sha256", data["plan_sha256"], "--partition", index,
                         "--partition-sha256", placed["partition_sha256"], "--observations", reports]
            pins = []
            for name, mode, exit_code in (("worker-0", "warm", 0), ("worker-1", "cpu", 3)):
                shard = shards / name / plan.name
                shard_sha = hashlib.sha256(shard.read_bytes()).hexdigest()
                with endpoint(mode) as (port, calls):
                    report = run("preflight-batch-worker", "--plan", shard, "--plan-sha256", shard_sha,
                                 "--gpu-lease-dir", lease, "--port", str(port), "--timestamp", code=exit_code)
                    self.assertEqual(calls, [("/api/tags", None), ("/api/ps", None)])
                raw = report.stdout.encode()
                record = reports / (name + ".readiness.json")
                record.write_bytes(raw)
                record.chmod(0o600)
                pins += ["--observation", name + ":" + hashlib.sha256(raw).hexdigest()]
            view = json.loads(run(*inventory, *pins).stdout)
            self.assertEqual([(row["status"], row["eligible_for_review"]) for row in view["workers"]],
                             [("ready_snapshot", True), ("vram_below_floor", False)])
            self.assertEqual(json.loads(run(*inventory, *pins[:2]).stdout)["workers"][1]["status"], "not_observed")
            ready_file = reports / "worker-0.readiness.json"
            ready_bytes = ready_file.read_bytes()
            stale = json.loads(ready_bytes)
            stale["observed_at_unix"] -= 601
            raw = json.dumps(stale).encode()
            ready_file.write_bytes(raw)
            run(*inventory, *pins, code=2)  # Independent SHA must still match.
            refreshed = "worker-0:" + hashlib.sha256(raw).hexdigest()
            stale_view = json.loads(run(*inventory, "--observation", refreshed, *pins[2:]).stdout)
            self.assertEqual(stale_view["workers"][0]["status"], "stale_observation")
            self.assertFalse(stale_view["workers"][0]["eligible_for_review"])
            run(*inventory, *pins[2:], *pins[2:], code=2)

            proposal = root / "proposed.json"
            planner = ["plan-inventoried-placement", *inventory[1:], "--worker-plan", plan,
                       "--worker-slots", "worker-1:1", "--worker-slots", "worker-0:1", "--output", proposal]
            run(*planner, "--observation", refreshed, *pins[2:], code=2)
            ready_file.write_bytes(ready_bytes)
            run(*planner, *pins, code=2)  # worker-1 presently has no resident VRAM.
            self.assertFalse(proposal.exists())
            shard = shards / "worker-1" / plan.name
            with endpoint("warm") as (port, calls):
                live = run("preflight-batch-worker", "--plan", shard, "--plan-sha256",
                           hashlib.sha256(shard.read_bytes()).hexdigest(),
                           "--gpu-lease-dir", lease, "--port", str(port), "--timestamp")
                self.assertEqual(calls, [("/api/tags", None), ("/api/ps", None)])
            raw = live.stdout.encode()
            (reports / "worker-1.readiness.json").write_bytes(raw)
            healthy = [*pins[:2], "--observation", "worker-1:" + hashlib.sha256(raw).hexdigest()]
            marker = controller / "task-1" / "claim.json"
            marker.touch()
            run(*planner, *healthy, code=2)
            marker.unlink()
            self.assertFalse(proposal.exists())
            receipt = json.loads(run(*planner, *healthy).stdout)
            stable = proposal.read_bytes()
            run(*planner, *healthy, code=2)
            self.assertEqual(proposal.read_bytes(), stable)
            self.assertEqual(receipt["assignment_sha256"], hashlib.sha256(stable).hexdigest())
            self.assertEqual([row["name"] for row in json.loads(stable)["workers"]], ["worker-0", "worker-1"])
            reconsidered = root / "reconsidered"
            run("partition-batch", "--plan", plan, "--plan-sha256", data["plan_sha256"],
                "--assignment", proposal, "--assignment-sha256", "d" * 64, "--output", reconsidered, code=2)
            self.assertFalse(reconsidered.exists())
            result = json.loads(run("partition-batch", "--plan", plan, "--plan-sha256", data["plan_sha256"],
                                    "--assignment", proposal, "--assignment-sha256", receipt["assignment_sha256"],
                                    "--output", reconsidered).stdout)
            self.assertEqual(result["status"], "private_partition_prepared_not_started")
            self.assertEqual(requests, [], "Placement and staging must not run inference")
            # Retire the unused fixture tree before executing the independently
            # approved new plan through the rest of the real TLS integration.
            shutil.rmtree(shards)
            shards, placed = reconsidered, result
            index = shards / "partition.json"

            def reconcile(*, pin=None, code=0, queue=False, completed=False, flags=()):
                result = run("reconcile-partition", "--controller-plan", controller / plan.name,
                             "--plan-sha256", data["plan_sha256"], "--partition", index,
                             "--partition-sha256", pin or placed["partition_sha256"],
                             *(["--review-queue"] if queue else []),
                             *(["--completed-results"] if completed else []), *flags, code=code)
                for private in (ANSWER, "Kısa Türkçe", "aura-gpu-", str(root), "peer.crt"):
                    self.assertNotIn(private, result.stdout + result.stderr)
                return json.loads(result.stdout) if code == 0 else None

            reconcile(pin="e" * 64, code=2)
            reconcile(completed=True, code=2)
            self.assertEqual(reconcile()["counts"], {"not_started": 2})
            wave = reconcile(flags=("--wave-review",))
            self.assertEqual(wave["authorization"], "none")
            self.assertEqual(wave["controller_plan_sha256"], data["plan_sha256"])
            self.assertEqual([x["plan_sha256"] for x in wave["workers"]],
                             [x["plan_sha256"] for x in placed["workers"]])
            capped = reconcile(flags=("--wave-review", "--wave-limit", "1"))
            self.assertEqual(capped["controller_requests"], wave["controller_requests"][:1])
            reconcile(flags=("--wave-limit", "1"), code=2)
            reconcile(flags=("--wave-review", "--wave-per-worker", "0"), code=2)
            first = shards / "worker-0"
            first.rename(root / "removed-worker")
            self.assertEqual(reconcile()["counts"], {"incomplete_evidence": 1, "not_started": 1})
            partial_wave = reconcile(flags=("--wave-review",))
            self.assertEqual([x["worker"] for x in partial_wave["workers"]], ["worker-1"])
            self.assertEqual(partial_wave["held_workers"],
                             [{"worker": "worker-0", "states": ["incomplete_evidence"]}])
            (root / "removed-worker").rename(first)
            first_plan = first / plan.name
            saved_plan = first_plan.read_bytes()
            first_plan.write_bytes(saved_plan + b" ")
            self.assertEqual(reconcile()["counts"], {"conflict": 1, "not_started": 1})
            first_plan.write_bytes(saved_plan)
            self.assertEqual(requests, [], "Reconciliation must never run inference")

            relocation_destination = root / "replacement"
            relocation_destination.mkdir(mode=0o700)
            new_index = relocation_destination / "partition.json"
            new_index.write_bytes(index.read_bytes())
            new_index.chmod(0o600)
            def relocate(label, *, capacity=1600, code=0):
                return run("relocate-untouched-shard", "--controller-plan", controller / plan.name,
                           "--plan-sha256", data["plan_sha256"], "--partition", index,
                           "--partition-sha256", placed["partition_sha256"], "--destination",
                           relocation_destination, "--worker", label, "--replacement-capacity-vram-mib",
                           str(capacity), code=code)
            moved_markers = {}
            def maintenance(path, mode):
                shard_pin = hashlib.sha256(path.read_bytes()).hexdigest()
                result = run("batch-maintenance", "--plan", path, "--plan-sha256", shard_pin,
                             "--mode", mode)
                return json.loads(result.stdout)
            relocate("worker-0", code=2)  # No durable pause yet.
            marker_state = maintenance(first_plan, "pause")
            self.assertTrue(marker_state["paused"])
            relocate("worker-0", capacity=1599, code=2)
            busy_dir = os.open(first / "task-0", os.O_RDONLY | os.O_DIRECTORY)
            try:
                fcntl.flock(busy_dir, fcntl.LOCK_EX | fcntl.LOCK_NB)
                relocate("worker-0", code=2)
            finally:
                os.close(busy_dir)
            credential = first / "key-0"
            credential.write_text("not copied")
            credential.chmod(0o600)
            relocate("worker-0", code=2)
            credential.unlink()
            claimed = controller / "task-0" / "claim.json"
            claimed.touch()
            relocate("worker-0", code=2)
            claimed.unlink()
            (relocation_destination / "worker-0").mkdir(mode=0o700)
            relocate("worker-0", code=2)
            (relocation_destination / "worker-0").rmdir()
            inode = first.stat().st_ino
            for i in range(2):
                label = f"worker-{i}"
                old_path = shards / label / "approved.json"
                if i == 1:
                    maintenance(old_path, "pause")
                approved_before = old_path.read_bytes()
                report = json.loads(relocate(label).stdout)
                self.assertEqual(report["status"], "untouched_shard_relocated_paused")
                self.assertEqual(report["plan_sha256"], hashlib.sha256(approved_before).hexdigest())
                self.assertFalse(old_path.exists(), "Relocation must remove the old usable path")
                new_path = relocation_destination / label / "approved.json"
                self.assertEqual(new_path.read_bytes(), approved_before)
                self.assertTrue(maintenance(new_path, "status")["paused"])
                self.assertFalse(maintenance(new_path, "resume")["paused"])
                moved_markers[label] = "aura-maintenance-" + report["plan_sha256"] + ".json"
            self.assertEqual((relocation_destination / "worker-0").stat().st_ino, inode)
            self.assertEqual(requests, [], "Relocation, status and resume do not run jobs")
            # Execute only through the newly located root and unchanged pins.
            shards, index = relocation_destination, new_index
            first = shards / "worker-0"
            self.assertEqual(reconcile()["counts"], {"not_started": 2})

            collect = ["collect-batch", "--plan", controller / plan.name, "--plan-sha256", data["plan_sha256"]]
            waiting = controller / "waiting.json"
            run(*collect, "--output", waiting)
            self.assertEqual([x["status"] for x in json.loads(waiting.read_bytes())["jobs"]],
                             ["not_claimed", "not_claimed"])

            daemons = []
            for i, (row, port) in enumerate(zip(data["jobs"], ports, strict=True)):
                job_name = row["directory"]
                stored = controller / job_name / "request.json"
                self.assertEqual(stored.stat().st_mode & 0o777, 0o600)
                self.assertEqual(hashlib.sha256(stored.read_bytes()).hexdigest(), row["request_sha256"])
                self.assertEqual(json.loads(stored.read_bytes())["message"], items[i]["message"].strip())
                self.assertEqual(list((worker / job_name).iterdir()), [])
                self.assertFalse((controller / f"key-{i}").exists())
                assigned = shards / f"worker-{i}"
                self.assertEqual(set(x.name for x in assigned.iterdir()),
                                 {"approved.json", job_name, moved_markers[f"worker-{i}"]})
                self.assertFalse(list((assigned / job_name).iterdir()))
                self.assertEqual([x["request_sha256"] for x in json.loads(
                    (assigned / "approved.json").read_bytes())["jobs"]], [row["request_sha256"]])
                for side in (controller, assigned):
                    credential = side / f"key-{i}"
                    credential.write_text("aura-gpu-" + str(i) * 43 + "\n")
                    credential.chmod(0o600)
                args = ["offer", "--directory", controller / job_name, "--channel-key-file", controller / f"key-{i}",
                        "--cert", cert, "--tls-key", key, "--channel-port", str(port),
                        "--request-sha256", row["request_sha256"], "--model", TAG, "--model-sha256", DIGEST,
                        "--max-vram-mib", "1600"]
                daemon = subprocess.Popen([sys.executable, "-IB", SCRIPT, *args], stdout=subprocess.PIPE,
                                          stderr=subprocess.PIPE, text=True)
                self.addCleanup(self.close_server, daemon)
                with selectors.DefaultSelector() as selector:
                    selector.register(daemon.stdout, selectors.EVENT_READ)
                    self.assertTrue(selector.select(timeout=5))
                self.assertEqual(json.loads(daemon.stdout.readline())["status"], "local_https_offer_ready")
                daemons.append(daemon)
            self.assertEqual(reconcile()["counts"], {"busy": 2})
            busy_wave = reconcile(flags=("--wave-review",))
            self.assertEqual(busy_wave["controller_requests"], [])
            self.assertEqual([x["states"] for x in busy_wave["held_workers"]], [["busy"], ["busy"]])
            for i, shard in enumerate(placed["workers"]):
                assigned = shards / shard["worker"]
                shutil.copyfile(cert, assigned / "peer.crt")
                assigned_lease = root / f"lease-{i}"
                assigned_lease.mkdir(mode=0o700)
                pull = run("pull-batch", "--plan", assigned / "approved.json", "--plan-sha256", shard["plan_sha256"],
                           "--gpu-lease-dir", assigned_lease, "--port", str(model_port), "--timeout", "8",
                           "--include-request", wave["workers"][i]["requests"][0])
                self.assertEqual([x["status"] for x in json.loads(pull.stdout)["jobs"]], ["delivered"])
            for i, daemon in enumerate(daemons):
                _, err = daemon.communicate(timeout=5)
                self.assertEqual(daemon.returncode, 0, err)
                self.assertEqual((controller / f"task-{i}" / "result.json").read_bytes(),
                                 (shards / f"worker-{i}" / f"task-{i}" / "result.json").read_bytes())
            settled = reconcile()
            self.assertEqual(settled["counts"], {"matching_result": 2})
            self.assertEqual(reconcile(flags=("--wave-review",))["controller_requests"], [])
            for row in settled["jobs"]:
                self.assertEqual(row["worker_result_sha256"], row["controller_result_sha256"])
                self.assertEqual(row["operator_review"], "review_result_digest")
            completed = reconcile(completed=True)
            self.assertEqual(completed["authorization"], "none")
            self.assertEqual([x["result_sha256"] for x in completed["results"]],
                             [x["worker_result_sha256"] for x in settled["jobs"]])
            self.assertEqual(completed, reconcile(completed=True))
            first_job = first / "task-0"
            first_result = first_job / "result.json"
            original = first_result.read_bytes()
            receipt = first_job / "batch-receipt.json"
            saved_receipt = receipt.read_bytes()
            # Simulate collected evidence before worker's delivery acknowledgement.
            receipt.unlink()
            cresult = controller / "task-0" / "result.json"
            cresult.unlink()
            self.assertEqual(reconcile()["counts"], {"worker_result_only": 1, "matching_result": 1})
            reconcile(completed=True, code=2)
            pending = reconcile(queue=True)
            self.assertEqual(pending["authorization"], "none")
            self.assertEqual([group["operator_review"] for group in pending["review"]],
                             ["review_result_only_recovery", "review_result_digest"])
            recovered = pending["review"][0]["jobs"][0]
            self.assertEqual(recovered["status"], "worker_result_only")
            self.assertEqual(len(recovered["worker_result_sha256"]), 64)
            cresult.write_bytes(original)
            cresult.chmod(0o600)
            receipt.write_bytes(saved_receipt)
            receipt.chmod(0o600)
            first_result.write_bytes(original + b" ")
            self.assertEqual(reconcile()["counts"], {"conflict": 1, "matching_result": 1})
            first_result.write_bytes(original)
            self.assertEqual(reconcile(), settled)
            self.assertEqual([url for url, _ in requests].count("/api/chat"), 2)
            approvals = []
            for row in data["jobs"]:
                raw = (controller / row["directory"] / "result.json").read_bytes()
                approvals.append(f'{row["request_sha256"]}:{hashlib.sha256(raw).hexdigest()}')
            report = controller / "report.json"
            rejected = approvals[1].split(":")[0] + ":" + "f" * 64
            run(*collect, "--output", report, "--include-result", approvals[0], "--include-result", rejected, code=2)
            self.assertFalse(report.exists())
            strict = controller / "reviewed-delivery.json"
            strict_cmd = [*collect, "--output", strict, "--require-all-selected"]
            run(*strict_cmd, code=2)
            strict_pins = [part for pair in approvals for part in ("--include-result", pair)]
            # Controller delivery can lag behind a matched worker result.
            cresult.unlink()
            run(*strict_cmd, *strict_pins, code=2)
            self.assertFalse(strict.exists())
            cresult.write_bytes(original)
            cresult.chmod(0o600)
            cresult.write_bytes(original.replace(b'"finish_reason":"stop"', b'"finish_reason":"length"'))
            truncated_pin = approvals[0].split(":")[0] + ":" + hashlib.sha256(cresult.read_bytes()).hexdigest()
            run(*strict_cmd, "--include-result", truncated_pin, "--include-result", approvals[1], code=2)
            self.assertFalse(strict.exists())
            cresult.write_bytes(original)
            fd = os.open(cresult.parent, os.O_RDONLY | os.O_DIRECTORY)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                run(*strict_cmd, *strict_pins, code=2)
                self.assertFalse(strict.exists())
            finally:
                os.close(fd)
            verdict = run(*strict_cmd, *strict_pins)
            self.assertNotIn(ANSWER, verdict.stdout + verdict.stderr)
            report_bytes = strict.read_bytes()
            self.assertEqual(strict.stat().st_mode & 0o777, 0o600)
            self.assertEqual(json.loads(verdict.stdout)["report_sha256"], hashlib.sha256(report_bytes).hexdigest())
            self.assertEqual([entry["status"] for entry in json.loads(report_bytes)["jobs"]], ["collected"] * 2)
            run(*strict_cmd, *strict_pins, code=2)
            self.assertEqual(strict.read_bytes(), report_bytes)
            one = controller / "reviewed-single-delivery.json"
            ignored = controller / "task-0" / "request.json"
            moved = ignored.with_suffix(".offline")
            ignored.rename(moved)
            try:
                run(*collect, "--output", one, "--require-all-selected", "--include-result", approvals[1])
            finally:
                moved.rename(ignored)
            self.assertEqual([entry["request_sha256"] for entry in json.loads(one.read_bytes())["jobs"]],
                             [data["jobs"][1]["request_sha256"]])
            result = run(*collect, "--output", report, "--include-result", approvals[0])
            self.assertNotIn(ANSWER, result.stdout + result.stderr)
            self.assertNotIn("Kısa Türkçe", result.stdout + result.stderr)
            summary = json.loads(result.stdout)
            self.assertEqual(summary["counts"], {"collected": 1, "result_not_selected": 1})
            raw = report.read_bytes()
            self.assertEqual(report.stat().st_mode & 0o777, 0o600)
            self.assertEqual(summary["report_sha256"], hashlib.sha256(raw).hexdigest())
            entries = json.loads(raw)["jobs"]
            self.assertEqual(entries[0]["reply"], json.loads((shards / "worker-0" / "task-0" / "result.json").read_bytes())["reply"])
            self.assertEqual(set(entries[1]), {"request_sha256", "status"})
            run(*collect, "--output", report, "--include-result", approvals[1], code=2)
            self.assertEqual(report.read_bytes(), raw)
            self.assertEqual([path for path, _ in requests].count("/api/chat"), 2)

            # Follow-up is a separate, provenance-pinned private request, not
            # a hidden second model call or implicit disclosure.
            output = controller / "comparison"
            follow = ["prepare-follow-up", "--plan", controller / plan.name,
                      "--plan-sha256", data["plan_sha256"], "--output", output,
                      "--operation", "compare-tr", "--include-result", approvals[1]]
            run(*follow, code=2)  # Comparison requires >=2 distinct complete sources.
            run(*follow, "--include-result", approvals[1], code=2)
            run(*follow, "--include-result", approvals[0].split(":")[0] + ":" + "f" * 64, code=2)
            self.assertFalse(output.exists())
            truncated = controller / "task-0" / "result.json"
            original = truncated.read_bytes()
            short = original.replace(b'"finish_reason":"stop"', b'"finish_reason":"length"')
            self.assertNotEqual(original, short)
            truncated.write_bytes(short)
            run(*follow, "--include-result", approvals[0].split(":")[0] + ":" +
                hashlib.sha256(short).hexdigest(), code=2)
            self.assertFalse(output.exists())
            truncated.write_bytes(original)

            fixture = run(*follow, "--include-result", approvals[0])
            self.assertNotIn(ANSWER, fixture.stdout + fixture.stderr)
            prepared_follow = json.loads(fixture.stdout)
            self.assertEqual(prepared_follow["status"], "private_follow_up_prepared_not_started")
            self.assertEqual(prepared_follow["source_count"], 2)
            request_new = output / "request.json"
            review = output / "follow-up.json"
            self.assertEqual(output.stat().st_mode & 0o777, 0o700)
            self.assertEqual(request_new.stat().st_mode & 0o777, 0o600)
            self.assertEqual(review.stat().st_mode & 0o777, 0o600)
            self.assertEqual(hashlib.sha256(request_new.read_bytes()).hexdigest(), prepared_follow["request_sha256"])
            self.assertEqual(hashlib.sha256(review.read_bytes()).hexdigest(), prepared_follow["review_sha256"])
            self.assertEqual([entry["result_sha256"] for entry in json.loads(review.read_bytes())["sources"]],
                             [entry.split(":")[1] for entry in reversed(approvals)])
            message_new = json.loads(request_new.read_bytes())["message"]
            self.assertEqual(json.loads(message_new.split("\n", 1)[1]), [ANSWER, ANSWER])
            self.assertNotIn("Kısa Türkçe özeti hazırla", message_new)
            run(*follow, "--include-result", approvals[0], code=2)
            self.assertEqual([path for path, _ in requests].count("/api/chat"), 2)
            self.assertEqual(set(x.name for x in output.iterdir()), {"request.json", "follow-up.json"})

            partition_output = controller / "partition-comparison"
            strict = ["prepare-partition-follow-up", "--controller-plan", controller / plan.name,
                      "--plan-sha256", data["plan_sha256"], "--partition", index,
                      "--partition-sha256", placed["partition_sha256"], "--operation", "compare-tr",
                      "--output", partition_output, "--include-result", approvals[1]]
            run(*strict, code=2)
            run(*strict, "--include-result", approvals[1], code=2)
            run(*strict, "--include-result", rejected.replace(approvals[1].split(":")[0],
                                                             approvals[0].split(":")[0]), code=2)
            first_result.write_bytes(original + b" ")
            run(*strict, "--include-result", approvals[0], code=2)
            first_result.write_bytes(original)
            receipt.unlink()  # A local result without acknowledged delivery is not eligible.
            run(*strict, "--include-result", approvals[0], code=2)
            receipt.write_bytes(saved_receipt)
            receipt.chmod(0o600)
            self.assertFalse(partition_output.exists())

            combined = run(*strict, "--include-result", approvals[0])
            self.assertNotIn(ANSWER, combined.stdout + combined.stderr)
            prepared_follow = json.loads(combined.stdout)
            self.assertEqual(prepared_follow["status"], "private_follow_up_prepared_not_started")
            self.assertEqual(prepared_follow["source_count"], 2)
            review_bytes = (partition_output / "follow-up.json").read_bytes()
            prepared_request = (partition_output / "request.json").read_bytes()
            self.assertEqual(prepared_follow["review_sha256"], hashlib.sha256(review_bytes).hexdigest())
            self.assertEqual(prepared_follow["request_sha256"], hashlib.sha256(prepared_request).hexdigest())
            self.assertEqual(prepared_request, request_new.read_bytes())
            proof = json.loads(review_bytes)
            self.assertEqual(proof["schema"], "aura.local-gpu-partition-follow-up.v1")
            self.assertEqual(proof["partition_sha256"], placed["partition_sha256"])
            self.assertEqual([x["worker"] for x in proof["sources"]], ["worker-1", "worker-0"])
            self.assertEqual([x["worker_plan_sha256"] for x in proof["sources"]],
                             [x["plan_sha256"] for x in reversed(placed["workers"])])
            self.assertEqual([x["result_sha256"] for x in proof["sources"]],
                             [x.split(":")[1] for x in reversed(approvals)])
            self.assertEqual({x.name for x in partition_output.iterdir()}, {"follow-up.json", "request.json"})
            run(*strict, "--include-result", approvals[0], code=2)
            self.assertEqual((partition_output / "follow-up.json").read_bytes(), review_bytes)
            self.assertEqual([path for path, _ in requests].count("/api/chat"), 2)
            linked_output = controller / "receipt-comparison"
            linked = [*strict[:-4], "--output", linked_output,
                      "--include-request", approvals[1].split(":")[0],
                      "--include-request", approvals[0].split(":")[0]]
            run(*linked, code=2)
            run(*linked, "--completion-receipt-sha256", "0" * 64, code=2)
            self.assertFalse(linked_output.exists())
            run(*linked, "--completion-receipt-sha256", completed["receipt_sha256"])
            self.assertEqual((linked_output / "request.json").read_bytes(), prepared_request)
            linked_review = json.loads((linked_output / "follow-up.json").read_bytes())
            self.assertEqual(linked_review["completion_receipt_sha256"], completed["receipt_sha256"])
            self.assertEqual([path for path, _ in requests].count("/api/chat"), 2)
            delivery = controller / "selected-worker-results.json"
            collect_partition = ["collect-partition-results", "--controller-plan", controller / plan.name,
                                 "--plan-sha256", data["plan_sha256"], "--partition", index,
                                 "--partition-sha256", placed["partition_sha256"],
                                 "--output", delivery, "--include-result", approvals[1]]
            run(*collect_partition, "--include-result", approvals[1], code=2)
            wrong_pin = approvals[0].split(":")[0] + ":" + "f" * 64
            run(*collect_partition, "--include-result", wrong_pin, code=2)
            misdirected = collect_partition.copy()
            misdirected[misdirected.index(delivery)] = root / delivery.name
            run(*misdirected, code=2)
            self.assertFalse((root / delivery.name).exists())
            receipt.unlink()
            run(*collect_partition, "--include-result", approvals[0], code=2)
            receipt.write_bytes(saved_receipt)
            receipt.chmod(0o600)
            moved = controller / "task-0"
            fd = os.open(moved, os.O_RDONLY | os.O_DIRECTORY)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                run(*collect_partition, "--include-result", approvals[0], code=2)
            finally:
                os.close(fd)
            self.assertFalse(delivery.exists())

            partial = controller / "only-selected-worker.json"
            subset = collect_partition.copy()
            subset[subset.index(delivery)] = partial
            run(*subset)
            self.assertEqual(len(json.loads(partial.read_bytes())["results"]), 1)

            collection = run(*collect_partition, "--include-result", approvals[0])
            self.assertNotIn(ANSWER, collection.stdout + collection.stderr)
            manifest = json.loads(collection.stdout)
            self.assertEqual(manifest["authorization"], "none")
            self.assertEqual(manifest["result_count"], 2)
            self.assertEqual(delivery.stat().st_mode & 0o777, 0o600)
            value = delivery.read_bytes()
            self.assertEqual(hashlib.sha256(value).hexdigest(), manifest["report_sha256"])
            records = json.loads(value)["results"]
            self.assertEqual([x["worker"] for x in records], ["worker-1", "worker-0"])
            self.assertEqual([x["reply"]["text"] for x in records], [ANSWER, ANSWER])
            self.assertEqual([x["result_sha256"] for x in records],
                             [x.split(":")[1] for x in reversed(approvals)])
            run(*collect_partition, "--include-result", approvals[0], code=2)
            self.assertEqual(delivery.read_bytes(), value)
            self.assertEqual([path for path, _ in requests].count("/api/chat"), 2)
            output = partition_output  # The separately authorized TLS follow-up uses this exact request.

            # Only a new explicit offer and pull with the NEW request digest
            # may send this text to the worker. Use a distinct test credential.
            fresh_key = root / "follow-up.key"
            fresh_key.write_text("aura-gpu-" + "z" * 43 + "\n")
            fresh_key.chmod(0o600)
            fresh_dir = root / "follow-up-worker"
            fresh_dir.mkdir(mode=0o700)
            with socket.socket() as sock:
                sock.bind(("127.0.0.1", 0))
                fresh_port = str(sock.getsockname()[1])
            scoped = ["--model", TAG, "--model-sha256", DIGEST, "--channel-port", fresh_port,
                      "--channel-key-file", fresh_key, "--request-sha256", prepared_follow["request_sha256"]]
            daemon = subprocess.Popen([sys.executable, "-IB", SCRIPT, "offer", "--directory", output,
                                       "--cert", cert, "--tls-key", key, *scoped],
                                      stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            self.addCleanup(self.close_server, daemon)
            with selectors.DefaultSelector() as selector:
                selector.register(daemon.stdout, selectors.EVENT_READ)
                self.assertTrue(selector.select(timeout=5))
            self.assertEqual(json.loads(daemon.stdout.readline())["status"], "local_https_offer_ready")
            run("pull", "--directory", fresh_dir, "--trust-ca", cert, "--server-cert-sha256", cert_sha,
                "--gpu-lease-dir", lease, "--port", str(model_port), "--timeout", "8", *scoped)
            _, err = daemon.communicate(timeout=5)
            self.assertEqual(daemon.returncode, 0, err)
            conversations = [data for path, data in requests if path == "/api/chat"]
            self.assertEqual(len(conversations), 3)
            self.assertEqual(conversations[-1]["messages"], [{"role": "user", "content": message_new}])
            self.assertEqual((output / "result.json").read_bytes(), (fresh_dir / "result.json").read_bytes())

    def test_batch_maintenance_persists_and_requires_new_pull_even_after_early_resume(self):
        release = threading.Event()
        with tempfile.TemporaryDirectory() as name, endpoint("warm", first_chat_release=release) as (port, calls):
            workers, _, rows, peers, run, _inspect = self.batch_fixture(
                Path(name), port, (("a", None), ("b", None)),
            )
            plan = workers / "approved.json"
            plan_pin = hashlib.sha256(plan.read_bytes()).hexdigest()

            def change(mode, code=0, sha=plan_pin):
                result = subprocess.run([sys.executable, "-IB", SCRIPT, "batch-maintenance",
                                         "--plan", plan, "--plan-sha256", sha, "--mode", mode],
                                        capture_output=True, text=True, timeout=8)
                self.assertEqual(result.returncode, code, result.stderr)
                return json.loads(result.stdout) if result.stdout else None

            def get_margin():
                return subprocess.run(run, capture_output=True, text=True, timeout=25)

            change("pause", code=2, sha="f" * 64)
            self.assertEqual((change("status")["revision"], change("status")["paused"]), (0, False))
            first = subprocess.Popen(run, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            self.addCleanup(self.close_server, first)
            try:
                until = time.monotonic() + 8
                while not any(path == "/api/chat" for path, _ in calls) and time.monotonic() < until:
                    time.sleep(.025)
                self.assertTrue(any(path == "/api/chat" for path, _ in calls), "First TLS job did not start")
                paused = change("pause")
                self.assertTrue(paused["paused"])
                self.assertEqual(paused["revision"], 1)
                self.assertEqual(change("pause"), paused)
                durable = workers / ("aura-maintenance-" + plan_pin + ".json")
                self.assertEqual(durable.stat().st_mode & 0o777, 0o600)
                self.assertEqual(json.loads(durable.read_bytes()), paused)
                observed_calls = tuple(calls)
                blocked = get_margin()
                self.assertEqual(blocked.returncode, 3, blocked.stderr)
                self.assertEqual(json.loads(blocked.stdout)["maintenance"], "paused")
                self.assertEqual(tuple(calls), observed_calls)
                self.assertFalse((workers / rows[1]["directory"] / "batch-attempt.json").exists())
                self.assertFalse((peers[1][0] / "controller/claim.json").exists())
                self.assertEqual(change("resume")["revision"], 2)
                self.assertFalse(change("status")["paused"])
                self.assertEqual(tuple(calls), observed_calls)
            finally:
                release.set()
            stdout, stderr = first.communicate(timeout=18)
            self.assertEqual(first.returncode, 3, stderr)
            first_report = json.loads(stdout)
            self.assertEqual(first_report["maintenance"], "interrupted_new_pull_required")
            self.assertEqual([row["status"] for row in first_report["jobs"]], ["delivered", "ready"])
            self.assertFalse((peers[1][0] / "controller/claim.json").exists())
            self.assertEqual([path for path, _ in calls].count("/api/chat"), 1)

            # A corrupted durable state fails closed before touching either peer.
            state = durable.read_bytes()
            durable.write_bytes(state + b" ")
            observed_calls = tuple(calls)
            self.assertEqual(get_margin().returncode, 2)
            self.assertEqual(tuple(calls), observed_calls)
            self.assertFalse((peers[1][0] / "controller/claim.json").exists())
            durable.write_bytes(state)
            resumed = get_margin()
            self.assertEqual(resumed.returncode, 0, resumed.stderr)
            self.assertEqual([row["status"] for row in json.loads(resumed.stdout)["jobs"]],
                             ["delivered", "delivered"])
            self.assertEqual([path for path, _ in calls].count("/api/chat"), 2)
            for _, peer in peers:
                _, err = peer.communicate(timeout=8)
                self.assertEqual(peer.returncode, 0, err)

    def batch_coordinator_fixture(self, root, ollama_port):
        cert, tls_key = root / "tls.crt", root / "tls.key"
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
                        "-subj", "/CN=fixture", "-addext", "subjectAltName=IP:127.0.0.1",
                        "-out", cert, "-keyout", tls_key], check=True, capture_output=True)
        tls_key.chmod(0o600)
        cert_sha = hashlib.sha256(ssl.PEM_cert_to_DER_cert(cert.read_text())).hexdigest()
        sockets = [socket.socket() for _ in range(2)]
        try:
            for sock in sockets:
                sock.bind(("127.0.0.1", 0))
            ports = [sock.getsockname()[1] for sock in sockets]
        finally:
            for sock in sockets:
                sock.close()
        candidates = {"version": 1, "model": TAG, "model_sha256": DIGEST, "budget": {
            "context": 2048, "max_tokens": 256, "min_vram_mib": 256, "max_vram_mib": 1600,
        }, "jobs": [
            {"directory": f"job-{i}", "channel_key": f"token-{i}", "trust_ca": "ca.crt",
             "channel_port": port, "offer_host_port": port, "server_cert_sha256": cert_sha,
             "message": f"Türkçe güvenli ürün özeti {i}."} for i, port in enumerate(ports)
        ]}
        spec = root / "spec.json"
        raw = json.dumps(candidates).encode()
        spec.write_bytes(raw)
        spec.chmod(0o600)
        package = root / "package"
        prefix = [sys.executable, "-IB", SCRIPT]
        prepared = subprocess.run([*prefix, "prepare-batch", "--spec", spec, "--spec-sha256",
                                   hashlib.sha256(raw).hexdigest(), "--output", package],
                                  capture_output=True, text=True, timeout=5, check=True)
        prepared = json.loads(prepared.stdout)
        controller, worker = package / "controller", package / "worker"
        lease = root / "lease"
        lease.mkdir(mode=0o700)
        for side in (controller, worker):
            for i, letter in enumerate("xy"):
                key = side / f"token-{i}"
                key.write_text(f"aura-gpu-{letter * 43}\n")
                key.chmod(0o600)
        shutil.copyfile(cert, worker / "ca.crt")
        c_plan = ["--plan", controller / "approved.json", "--plan-sha256", prepared["plan_sha256"]]
        w_plan = ["--plan", worker / "approved.json", "--plan-sha256", prepared["plan_sha256"]]
        offer = [*prefix, "offer-batch", *c_plan, "--cert", cert, "--tls-key", tls_key, "--offer-seconds", "10"]
        pull = [*prefix, "pull-batch", *w_plan, "--port", str(ollama_port), "--gpu-lease-dir", lease,
                "--batch-seconds", "12", "--timeout", "6"]
        maintenance = [*prefix, "batch-maintenance", *c_plan, "--mode"]
        return prepared, ports, controller, worker, offer, pull, maintenance

    def start_coordinator_batch(self, command, ports, plan_sha):
        daemon = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.addCleanup(self.close_server, daemon)
        with selectors.DefaultSelector() as selector:
            selector.register(daemon.stdout, selectors.EVENT_READ)
            self.assertTrue(selector.select(timeout=5))
        self.assertEqual(json.loads(daemon.stdout.readline()), {
            "status": "local_https_batch_offer_ready", "ports": ports, "plan_sha256": plan_sha,
        })
        return daemon

    def test_batch_coordinator_single_launch_delivers_two_pinned_results_once(self):
        with tempfile.TemporaryDirectory() as name, endpoint("warm") as (port, calls):
            prepared, ports, controller, worker, offer, pull, _ = self.batch_coordinator_fixture(Path(name), port)
            daemon = self.start_coordinator_batch(offer, ports, prepared["plan_sha256"])
            worker_run = subprocess.run(pull, text=True, capture_output=True, timeout=15, check=True)
            out, err = daemon.communicate(timeout=5)
            self.assertEqual(daemon.returncode, 0, err)
            report = json.loads(out)
            worker_jobs = json.loads(worker_run.stdout)["jobs"]
            self.assertEqual([job["status"] for job in report["jobs"]], ["result"] * 2)
            self.assertEqual([job["result_sha256"] for job in report["jobs"]],
                             [job["result_sha256"] for job in worker_jobs])
            for i in range(2):
                self.assertEqual((controller / f"job-{i}" / "result.json").read_bytes(),
                                 (worker / f"job-{i}" / "result.json").read_bytes())
            self.assertNotIn(ANSWER, out)
            self.assertNotIn("aura-gpu-", out + err)
            repeated = subprocess.run(offer, capture_output=True, text=True, timeout=5, check=True)
            status = json.loads(repeated.stdout)
            self.assertEqual(status["status"], "local_https_batch_no_new_offers")
            self.assertEqual(status["jobs"], report["jobs"])
            subprocess.run(pull, capture_output=True, timeout=5, check=True)
            self.assertEqual([route for route, _ in calls].count("/api/chat"), 2)
            # All completed listeners are closed and can be re-bound.
            for channel in ports:
                with socket.socket() as sock:
                    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                    sock.bind(("127.0.0.1", channel))

    def test_selected_batches_dispatch_two_independent_waves_without_disclosing_other_jobs(self):
        with tempfile.TemporaryDirectory() as name, endpoint("warm") as (port, calls):
            prepared, ports, controller, worker, offer, pull, _ = self.batch_coordinator_fixture(Path(name), port)
            pins = [row["request_sha256"] for row in prepared["jobs"]]
            for command in (offer, pull):
                for invalid in (["--include-request", "f" * 64],
                                ["--include-request", pins[0], "--include-request", pins[0]]):
                    rejected = subprocess.run([*command, *invalid], capture_output=True, timeout=5)
                    self.assertEqual(rejected.returncode, 2, rejected.stderr)
                    self.assertEqual(rejected.stdout, b"")
            self.assertEqual(calls, [])
            for i in (1, 0):
                selection = ["--include-request", pins[i]]
                daemon = self.start_coordinator_batch([*offer, *selection], [ports[i]], prepared["plan_sha256"])
                if i == 1:
                    with self.assertRaises(ConnectionRefusedError):
                        socket.create_connection(("127.0.0.1", ports[0]), timeout=2).close()
                run = subprocess.run([*pull, *selection], text=True, capture_output=True, timeout=15, check=True)
                out, err = daemon.communicate(timeout=5)
                self.assertEqual(daemon.returncode, 0, err)
                got = json.loads(out)["jobs"]
                taken = json.loads(run.stdout)["jobs"]
                self.assertEqual([row["request_sha256"] for row in got], [pins[i]])
                self.assertEqual([row["request_sha256"] for row in taken], [pins[i]])
                self.assertEqual(got[0]["result_sha256"], taken[0]["result_sha256"])
                self.assertEqual((controller / f"job-{i}" / "result.json").read_bytes(),
                                 (worker / f"job-{i}" / "result.json").read_bytes())
                if i == 1:
                    self.assertEqual({p.name for p in (controller / "job-0").iterdir()}, {"request.json"})
                    self.assertFalse(any((worker / "job-0").iterdir()))
                    self.assertEqual([route for route, _ in calls].count("/api/chat"), 1)
            self.assertEqual([route for route, _ in calls].count("/api/chat"), 2)
            subprocess.run([*offer, "--include-request", pins[1]], capture_output=True, timeout=5, check=True)
            self.assertEqual([route for route, _ in calls].count("/api/chat"), 2)

    def test_coordinator_drain_closes_unused_port_while_real_tls_result_still_returns(self):
        release = threading.Event()
        self.addCleanup(release.set)
        with tempfile.TemporaryDirectory() as name, endpoint("warm", first_chat_release=release) as (port, calls):
            prepared, ports, controller, _, offer, pull, maintenance = self.batch_coordinator_fixture(Path(name), port)
            daemon = self.start_coordinator_batch(offer, ports, prepared["plan_sha256"])
            worker = subprocess.Popen(pull, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            self.addCleanup(self.close_server, worker)
            try:
                until = time.monotonic() + 4
                while "/api/chat" not in [route for route, _ in calls] and time.monotonic() < until:
                    time.sleep(.02)
                self.assertIn("/api/chat", [route for route, _ in calls])
                subprocess.run([*maintenance, "pause"], check=True, capture_output=True, timeout=5)
                drain = [*maintenance, "status", "--check-coordinator-drain"]
                waiting = subprocess.run(drain, capture_output=True, timeout=5)
                self.assertEqual(waiting.returncode, 3)
                observed = json.loads(waiting.stdout)
                self.assertFalse(observed["coordinator_channels_drained"])
                self.assertIn("busy", [row["status"] for row in observed["jobs"]])

                until = time.monotonic() + 2
                while True:
                    with socket.socket() as sock:
                        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                        try:
                            sock.bind(("127.0.0.1", ports[1]))
                            break
                        except OSError:
                            if time.monotonic() >= until:
                                self.fail("Unused channel did not drain before the claimed job completed")
                    time.sleep(.025)
                self.assertIsNone(daemon.poll())
                self.assertFalse((controller / "job-0" / "result.json").exists())
                subprocess.run([*maintenance, "resume"], check=True, capture_output=True, timeout=5)
                self.assertEqual(subprocess.run(drain, capture_output=True, timeout=5).returncode, 2)
                with socket.socket() as sock:
                    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                    sock.bind(("127.0.0.1", ports[1]))
                subprocess.run([*maintenance, "pause"], check=True, capture_output=True, timeout=5)

            finally:
                release.set()
            worker.communicate(timeout=10)
            out, err = daemon.communicate(timeout=3)
            self.assertEqual(daemon.returncode, 3, err)
            report = json.loads(out)
            self.assertEqual(report["status"], "local_https_batch_drained")
            self.assertEqual([x["status"] for x in report["jobs"]], ["result", "not_claimed"])
            complete = subprocess.run(drain, check=True, capture_output=True, timeout=5)
            proof = json.loads(complete.stdout)
            self.assertTrue(proof["coordinator_channels_drained"])
            self.assertFalse(proof["result_recovery_required"])
            self.assertEqual([x["status"] for x in proof["jobs"]], ["result", "not_claimed"])
            self.assertNotIn(ANSWER.encode(), complete.stdout)
            completed_result = controller / "job-0" / "result.json"
            saved_result = completed_result.with_name("test-saved-result")
            completed_result.rename(saved_result)
            interrupted = subprocess.run(drain, check=True, capture_output=True, timeout=5)
            recovery = json.loads(interrupted.stdout)
            self.assertTrue(recovery["coordinator_channels_drained"])
            self.assertTrue(recovery["result_recovery_required"])
            self.assertEqual(recovery["jobs"][0]["status"], "claimed")
            saved_result.rename(completed_result)

            subprocess.run([*maintenance, "resume"], check=True, capture_output=True, timeout=5)
            self.assertEqual(subprocess.run(drain, capture_output=True, timeout=5).returncode, 2)

            self.assertEqual([route for route, _ in calls].count("/api/chat"), 1)

    def test_batch_coordinator_precheck_and_maintenance_fail_closed(self):
        with tempfile.TemporaryDirectory() as name, endpoint("warm") as (port, calls):
            prepared, ports, controller, worker, offer, pull, maintenance = self.batch_coordinator_fixture(Path(name), port)
            def run(command):
                return subprocess.run(command, capture_output=True, text=True, timeout=15)
            victim = controller / "job-1" / "request.json"
            original = victim.read_bytes()
            victim.write_bytes(b'{"message":"Onaysiz degisiklik."}\n')
            refusal = run(offer)
            self.assertEqual(refusal.returncode, 2)
            self.assertEqual(refusal.stdout, "")
            victim.write_bytes(original)
            with socket.socket() as conflict:
                conflict.bind(("127.0.0.1", ports[1]))
                conflict.listen()
                refusal = run(offer)
                self.assertEqual(refusal.returncode, 2)
                self.assertEqual(refusal.stdout, "")
                with socket.socket() as first:
                    first.bind(("127.0.0.1", ports[0]))
            self.assertEqual(run([*maintenance, "pause"]).returncode, 0)
            paused = run(offer)
            self.assertEqual(paused.returncode, 3)
            self.assertEqual(json.loads(paused.stdout)["status"], "local_https_batch_paused")
            self.assertEqual(run([*maintenance, "resume"]).returncode, 0)
            daemon = self.start_coordinator_batch(offer, ports, prepared["plan_sha256"])
            self.assertEqual(run([*maintenance, "pause"]).returncode, 0)
            self.assertEqual(run([*maintenance, "resume"]).returncode, 0)
            worker_run = run(pull)
            self.assertEqual(worker_run.returncode, 3)
            # After a changed epoch, no coordinator-side disclosure is allowed.
            self.assertFalse(any(controller.glob("*/claim.json")))
            self.assertFalse(any(worker.glob("*/batch-attempt.json")))
            self.assertNotIn("/api/chat", [route for route, _ in calls])
            out, err = daemon.communicate(timeout=12)
            self.assertEqual(daemon.returncode, 3, err)
            self.assertEqual([job["status"] for job in json.loads(out)["jobs"]], ["not_claimed"] * 2)

    def test_batch_runs_two_independent_tls_approvals_and_does_not_repeat(self):
        with tempfile.TemporaryDirectory() as name, endpoint("warm") as (port, calls):
            workers, lease, _, peers, run, inspect = self.batch_fixture(
                Path(name), port, (("a", None), ("b", None)),
            )

            def call(argv, code=0):
                result = subprocess.run(argv, capture_output=True, text=True, timeout=35)
                self.assertEqual(result.returncode, code, result.stderr)
                if code == 0:
                    self.assertNotIn(ANSWER, result.stdout)
                    for index in ("a", "b"):
                        self.assertNotIn(f"aura-gpu-{index * 43}", result.stdout + result.stderr)
                    return json.loads(result.stdout)

            call([*run, "--plan-sha256", "d" * 64], code=2)
            self.assertEqual(calls, [])
            self.assertFalse(any((server / "controller" / "claim.json").exists() for server, _ in peers))
            self.assertEqual([x["status"] for x in call(inspect)["jobs"]], ["ready", "ready"])
            held = os.open(lease, os.O_RDONLY | os.O_DIRECTORY)
            try:
                fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
                busy = subprocess.run(run, capture_output=True, text=True, timeout=5)
                self.assertEqual(busy.returncode, 3, busy.stderr)
                self.assertEqual([x["status"] for x in json.loads(busy.stdout)["jobs"]],
                                 ["waiting_for_gpu", "waiting_for_gpu"])
            finally:
                os.close(held)
            self.assertEqual(calls, [])
            self.assertEqual([x["status"] for x in call(inspect)["jobs"]], ["ready", "ready"])
            self.assertFalse(any((server / "controller" / "claim.json").exists() for server, _ in peers))
            self.assertFalse(any(workers.glob("*/batch-attempt.json")))
            with endpoint("cpu") as (cpu_port, cpu_calls):
                cpu_run = list(run)
                cpu_run[cpu_run.index("--port") + 1] = str(cpu_port)
                unavailable = subprocess.run(cpu_run, capture_output=True, text=True, timeout=5)
                self.assertEqual(unavailable.returncode, 3, unavailable.stderr)
                self.assertEqual([x["status"] for x in json.loads(unavailable.stdout)["jobs"]],
                                 ["preflight_not_ready", "preflight_not_ready"])
                self.assertNotIn("/api/chat", [route for route, _ in cpu_calls])
                self.assertFalse(any((server / "controller" / "claim.json").exists() for server, _ in peers))
                self.assertFalse(any(workers.glob("*/batch-attempt.json")))
            accepted = call(run)
            self.assertEqual([x["status"] for x in accepted["jobs"]], ["delivered", "delivered"])
            for index, (server, peer) in enumerate(peers):
                out, err = peer.communicate(timeout=5)
                self.assertEqual(peer.returncode, 0, err)
                self.assertEqual(accepted["jobs"][index]["result_sha256"], json.loads(out)["result_sha256"])
                self.assertTrue((server / "controller" / "claim.json").exists())
            self.assertEqual([route for route, _ in calls].count("/api/chat"), 2)
            self.assertEqual(call(inspect), accepted)
            (workers / "token-a").unlink()  # A fully reserved plan needs no credentials on repeat.
            self.assertEqual(call(run), accepted)
            self.assertEqual([route for route, _ in calls].count("/api/chat"), 2)

            # A local result without batch receipt is not evidence of delivery.
            (workers / "worker-a" / "batch-receipt.json").unlink()
            stale = subprocess.run(run, capture_output=True, text=True, timeout=5)
            self.assertEqual(stale.returncode, 3, stale.stderr)
            self.assertEqual(json.loads(stale.stdout)["jobs"][0]["status"], "local_result_not_confirmed")
            self.assertEqual([route for route, _ in calls].count("/api/chat"), 2)

    def test_batch_recovers_exact_result_after_lost_tls_ack_without_retrying_gpu(self):
        with tempfile.TemporaryDirectory() as name, endpoint("warm") as (port, calls):
            workers, lease, rows, peers, run, inspect = self.batch_fixture(Path(name), port, (("a", "after"),))
            server, original = peers[0]
            job_dir = workers / "worker-a"
            row = rows[0]

            def call(argv, code=0):
                result = subprocess.run(argv, capture_output=True, text=True, timeout=16)
                self.assertEqual(result.returncode, code, result.stderr)
                for private in (ANSWER, "Türkçe güvenli ürün özeti", "aura-gpu-", str(workers)):
                    self.assertNotIn(private, result.stdout + result.stderr)
                if code != 2:
                    return json.loads(result.stdout)

            failed = call(run, 3)["jobs"][0]
            self.assertEqual(failed["status"], "local_result_not_confirmed")
            result_sha = failed["result_sha256"]
            original.communicate(timeout=5)
            self.assertEqual(original.returncode, 0)
            controller_result = server / "controller" / "result.json"
            original_result = controller_result.read_bytes()
            self.assertEqual(hashlib.sha256(original_result).hexdigest(), result_sha)
            attempted = (job_dir / "batch-attempt.json").read_bytes()
            original_calls = list(calls)

            key = workers / "recovery-key"
            shutil.copyfile(workers / "token-a", key)
            key.chmod(0o600)
            recover = [*inspect[:2], SCRIPT, "recover-batch-result", *inspect[4:],
                       "--request-sha256", row["request_sha256"],
                       "--result-sha256", result_sha, "--recovery-key-name", key.name]
            call(recover, 2)  # a copied original token is not accepted
            shutil.copyfile(server / "other-key", key)
            call([*recover, "--result-sha256", "9" * 64], 2)
            call([*recover, "--request-sha256", "8" * 64], 2)
            call([*recover, "--recovery-key-name", "ca-a.crt"], 2)
            self.assertFalse((job_dir / "batch-receipt.json").exists())

            args = ["--model", TAG, "--model-sha256", DIGEST, "--request-sha256", row["request_sha256"],
                    "--channel-port", str(row["channel_port"])]
            peer = self.offer(server, server / "other-key", server / "tls.crt", args, recover=result_sha)
            job_lock = os.open(job_dir, os.O_RDONLY | os.O_DIRECTORY)
            gpu_lock = os.open(lease, os.O_RDONLY | os.O_DIRECTORY)
            try:
                fcntl.flock(job_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                call(recover, 2)
                self.assertFalse((job_dir / "batch-receipt.json").exists())
                fcntl.flock(job_lock, fcntl.LOCK_UN)
                fcntl.flock(gpu_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                recovered = call(recover)
            finally:
                os.close(job_lock)
                os.close(gpu_lock)
            out, err = peer.communicate(timeout=5)
            self.assertEqual(peer.returncode, 0, err)
            self.assertEqual(json.loads(out)["result_sha256"], result_sha)
            expected = {**failed, "status": "delivered"}
            self.assertEqual(recovered["job"], expected)
            self.assertEqual(call(inspect)["jobs"], [expected])
            self.assertEqual(call(run)["jobs"], [expected])
            key.unlink()
            self.assertEqual(call(recover), recovered)
            self.assertEqual(controller_result.read_bytes(), original_result)
            self.assertEqual((job_dir / "batch-attempt.json").read_bytes(), attempted)
            self.assertEqual((job_dir / "batch-receipt.json").stat().st_mode & 0o777, 0o600)
            self.assertEqual(calls, original_calls)

    def test_batch_cancel_and_lost_get_remain_distinct_after_restart(self):
        with tempfile.TemporaryDirectory() as name, endpoint("warm") as (port, calls):
            workers, lease, rows, peers, run, inspect = self.batch_fixture(
                Path(name), port, (("a", None), ("b", "claimed")),
            )

            def statuses(command, code):
                result = subprocess.run(command, capture_output=True, text=True, timeout=10)
                self.assertEqual(result.returncode, code, result.stderr)
                for text in (ANSWER, "Türkçe güvenli ürün özeti", "aura-gpu-", str(workers)):
                    self.assertNotIn(text, result.stdout + result.stderr)
                if code != 2:
                    return [row["status"] for row in json.loads(result.stdout)["jobs"]]

            cancel = [*inspect, "--cancel-request-sha256"]
            statuses([*cancel, "f" * 64], 2)
            cancelled = [*cancel, rows[0]["request_sha256"]]
            held = os.open(workers / "worker-a", os.O_RDONLY | os.O_DIRECTORY)
            try:
                fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
                statuses(cancelled, 2)
                self.assertFalse((workers / "worker-a" / "batch-cancel.json").exists())
            finally:
                os.close(held)
            self.assertEqual(statuses(cancelled, 0), ["cancelled", "ready"])
            self.assertEqual(statuses(cancelled, 0), ["cancelled", "ready"])
            marker = workers / "worker-a" / "batch-cancel.json"
            self.assertEqual(marker.stat().st_mode & 0o777, 0o600)
            row_a = rows[0]
            direct = self.command(workers / "worker-a", workers / "token-a", workers / "ca-a.crt",
                                  row_a["server_cert_sha256"], port,
                                  ["--model", TAG, "--model-sha256", DIGEST, "--request-sha256",
                                   row_a["request_sha256"], "--channel-port", str(row_a["channel_port"])],
                                  lease=lease)
            statuses(direct, 2)
            self.assertEqual(calls, [])
            (workers / "token-a").unlink()  # A cancelled row never needs any network credential.
            self.assertEqual(statuses(run, 3), ["cancelled", "attempted_no_result"])
            self.assertFalse((peers[0][0] / "controller" / "claim.json").exists())
            self.assertTrue((peers[1][0] / "controller" / "claim.json").exists())
            self.assertTrue((workers / "worker-b" / "batch-attempt.json").exists())
            self.assertFalse((workers / "worker-b" / "request.json").exists())
            self.assertNotIn("/api/chat", [route for route, _ in calls])
            calls.clear()
            statuses([*cancel, rows[1]["request_sha256"]], 2)
            self.assertEqual(statuses(inspect, 0), ["cancelled", "attempted_no_result"])
            self.assertEqual(statuses(run, 3), ["cancelled", "attempted_no_result"])
            self.assertEqual(calls, [])

    def offer_command(self, root, key, cert, args, *, drop=None, recover=None):
        prefix = [SCRIPT] if drop is None else ["-c", DROP, SCRIPT, drop]
        extra = ["--recover-result-sha256", recover] if recover else []
        return [sys.executable, "-IB", *prefix, "offer", "--directory", root / "controller",
                "--channel-key-file", key, "--cert", cert, "--tls-key", root / "tls.key",
                "--offer-seconds", "20", *args, *extra]

    def offer(self, root, key, cert, args, *, drop=None, recover=None):
        daemon = subprocess.Popen(self.offer_command(root, key, cert, args, drop=drop, recover=recover),
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.addCleanup(self.close_server, daemon)
        with selectors.DefaultSelector() as selector:
            selector.register(daemon.stdout, selectors.EVENT_READ)
            self.assertTrue(selector.select(timeout=5))
        status = "local_https_result_only_ready" if recover else "local_https_offer_ready"
        self.assertEqual(json.loads(daemon.stdout.readline()),
                         {"status": status, "port": int(args[args.index("--channel-port") + 1])})
        return daemon

    @staticmethod
    def close_server(daemon):
        if daemon.poll() is None:
            daemon.terminate()
        daemon.communicate(timeout=5)

    def command(self, directory, key, cert, cert_sha, ollama_port, args, *, lease=None):
        flags = [] if "--return-result-sha256" in args else ["--gpu-lease-dir", lease or directory.parent / "lease"]
        return [sys.executable, "-IB", SCRIPT, "pull", "--directory", directory,
                "--channel-key-file", key, "--trust-ca", cert, "--server-cert-sha256", cert_sha,
                "--port", str(ollama_port), "--timeout", "8", *flags, *args]

    def invoke(self, directory, key, cert, cert_sha, ollama_port, args, *, lease=None):
        return subprocess.run(self.command(directory, key, cert, cert_sha, ollama_port, args, lease=lease),
                              capture_output=True, text=True, timeout=12)

    def test_exact_tls_offer_real_worker_cli_and_authenticated_result_no_replay(self):
        with tempfile.TemporaryDirectory() as name, endpoint("warm") as (port, calls):
            p = Path(name)
            key, wrong_key, cert, cert_sha, _, args, daemon = self.profile(p)
            for credential, pin in ((key, "e" * 64), (wrong_key, cert_sha)):
                failed = self.invoke(p / "reject", credential, cert, pin, port, args)
                self.assertEqual(failed.returncode, 2, failed.stderr)
                self.assertEqual(list((p / "reject").iterdir()), [])
                self.assertEqual(calls, [])
            worker = self.invoke(p / "worker", key, cert, cert_sha, port, args)
            self.assertEqual(worker.returncode, 0, worker.stderr)
            server_out, server_err = daemon.communicate(timeout=5)
            self.assertEqual(daemon.returncode, 0, server_err)
            one = json.loads(worker.stdout)
            self.assertEqual(json.loads(server_out)["result_sha256"], one["result_sha256"])
            self.assertEqual(one["status"], "worker_result_delivered")
            self.assertEqual([path for path, _ in calls], COMPLETED_CALLS)
            controller = (p / "controller" / "result.json").read_bytes()
            self.assertEqual(controller, (p / "worker" / "result.json").read_bytes())
            self.assertEqual(hashlib.sha256(controller).hexdigest(), one["result_sha256"])
            self.assertEqual((p / "controller" / "result.json").stat().st_mode & 0o777, 0o600)
            self.assertEqual(json.loads(controller)["reply"]["text"], ANSWER)
            self.assertNotIn(TOKEN, worker.stdout + worker.stderr + server_out + server_err)
            self.assertNotIn(ANSWER, worker.stdout + worker.stderr + server_out + server_err)
            self.assertEqual(self.invoke(p / "worker", key, cert, cert_sha, port, args).returncode, 2)
            self.assertEqual(len(calls), len(COMPLETED_CALLS))

    def test_factory_alias_routes_approved_job_through_tls_and_rejects_long_lookalikes(self):
        tag = "aura-local:" + "f" * 64 + "-q5_k_m"
        with tempfile.TemporaryDirectory() as name, endpoint("warm", model_tag=tag) as (port, calls):
            root = Path(name)
            key, _, cert, cert_sha, _, args, daemon = self.profile(
                root, model_tag=tag, resource_limits=("--max-vram-mib", "1600"))
            self.addCleanup(self.close_server, daemon)
            for lookalike in ("aura-fake:" + "f"*64 + "-q5_k_m", tag.replace("q5_k_m", "q8_0")):
                altered = [lookalike if part == tag else part for part in args]
                refused = self.invoke(root / "reject", key, cert, cert_sha, port, altered)
                self.assertEqual(refused.returncode, 2, refused.stderr)
                self.assertEqual(calls, [])
            worker = self.invoke(root / "worker", key, cert, cert_sha, port, args)
            self.assertEqual(worker.returncode, 0, worker.stderr)
            server_out, server_err = daemon.communicate(timeout=5)
            self.assertEqual(daemon.returncode, 0, server_err)
            self.assertEqual(json.loads(server_out)["result_sha256"],
                             json.loads(worker.stdout)["result_sha256"])
            self.assertEqual([path for path, _ in calls], COMPLETED_CALLS)
            self.assertEqual(calls[4][1]["model"], tag)
            controller = (root / "controller" / "result.json").read_bytes()
            self.assertEqual(controller, (root / "worker" / "result.json").read_bytes())
            self.assertEqual(json.loads(controller)["reply"]["text"], ANSWER)

    def test_unapproved_digest_and_cpu_do_not_send_user_prompt(self):
        for mismatch in (True, False):
            with self.subTest(mismatch=mismatch), tempfile.TemporaryDirectory() as name, endpoint("cpu") as (port, calls):
                p = Path(name)
                key, _, cert, cert_sha, sha, args, daemon = self.profile(p)
                approved = list(args)
                if mismatch:
                    args = ["e" * 64 if item == sha else item for item in args]
                proc = self.invoke(p / "worker", key, cert, cert_sha, port, args)
                self.assertEqual(proc.returncode, 2, proc.stderr)
                self.assertEqual(proc.stdout, "")
                self.assertEqual([name for name, _ in calls], [] if mismatch else ["/api/tags", "/api/ps"])
                self.assertFalse((p / "controller" / "result.json").exists())
                self.assertFalse((p / "worker" / "result.json").exists())
                # Neither a mismatched request fingerprint nor rejected
                # VRAM admission allows user data to reach local inference.
                replay = self.invoke(p / "reject", key, cert, cert_sha, port, approved)
                self.assertEqual(replay.returncode, 2, replay.stderr)
                self.assertEqual(list((p / "reject").iterdir()), [])
                self.assertNotIn("/api/chat", [name for name, _ in calls])
                self.close_server(daemon)

    def test_local_alternate_only_after_primary_rejects_before_disclosure(self):
        for busy in (False, True):
            with (self.subTest(busy=busy), tempfile.TemporaryDirectory() as name,
                  endpoint("warm" if busy else "cpu") as (primary, primary_calls),
                  endpoint("warm") as (alternate, alternate_calls)):
                p = Path(name)
                key, wrong_key, cert, cert_sha, _, args, daemon = self.profile(p)
                alternate_lease = p / "alternate"
                alternate_lease.mkdir(mode=0o700)
                options = [*args, "--alternate-worker", str(alternate), str(alternate_lease)]
                denied = self.invoke(p / "reject", wrong_key, cert, cert_sha, primary, options)
                self.assertEqual(denied.returncode, 2, denied.stderr)
                self.assertEqual(primary_calls + alternate_calls, [])
                self.assertEqual(list((p / "reject").iterdir()), [])
                same_lease = self.invoke(p / "reject", key, cert, cert_sha, primary,
                                         [*args, "--alternate-worker", str(alternate), str(p / "lease")])
                self.assertEqual(same_lease.returncode, 2, same_lease.stderr)
                self.assertFalse((p / "controller" / "claim.json").exists())
                held = os.open(p / "lease", os.O_RDONLY | os.O_DIRECTORY)
                try:
                    if busy:
                        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    result = self.invoke(p / "worker", key, cert, cert_sha, primary, options)
                finally:
                    os.close(held)
                self.assertEqual(result.returncode, 0, result.stderr)
                report = json.loads(result.stdout)
                self.assertEqual(report["local_worker_profile"], "alternate")
                self.assertEqual([path for path, _ in primary_calls], [] if busy else ["/api/tags", "/api/ps"])
                self.assertEqual([path for path, _ in alternate_calls], COMPLETED_CALLS)
                server_out, err = daemon.communicate(timeout=5)
                self.assertEqual(daemon.returncode, 0, err)
                self.assertEqual(json.loads(server_out)["result_sha256"], report["result_sha256"])
                self.assertEqual((p / "controller" / "result.json").read_bytes(),
                                 (p / "worker" / "result.json").read_bytes())
                self.assertNotIn(TOKEN, result.stdout + result.stderr)
                self.assertNotIn(ANSWER, result.stdout + result.stderr)

    def test_no_eligible_profile_leaves_offer_available(self):
        with (tempfile.TemporaryDirectory() as name, endpoint("cpu") as (primary, primary_calls),
              endpoint("cpu") as (alternate, alternate_calls)):
            p = Path(name)
            key, _, cert, cert_sha, _, args, daemon = self.profile(p)
            alternate_lease = p / "alternate"
            alternate_lease.mkdir(mode=0o700)
            result = self.invoke(p / "reject", key, cert, cert_sha, primary,
                                 [*args, "--alternate-worker", str(alternate), str(alternate_lease)])
            self.assertEqual(result.returncode, 2, result.stderr)
            self.assertEqual(result.stdout, "")
            self.assertEqual(list((p / "reject").iterdir()), [])
            self.assertFalse((p / "controller" / "claim.json").exists())
            self.assertEqual([path for path, _ in primary_calls], ["/api/tags", "/api/ps"])
            self.assertEqual([path for path, _ in alternate_calls], ["/api/tags", "/api/ps"])
            with endpoint("warm") as (recovered, recovered_calls):
                accepted = self.invoke(p / "worker", key, cert, cert_sha, recovered,
                                       [*args, "--alternate-worker", str(alternate), str(alternate_lease)])
                self.assertEqual(accepted.returncode, 0, accepted.stderr)
                self.assertEqual(json.loads(accepted.stdout)["local_worker_profile"], "primary")
                self.assertEqual([path for path, _ in recovered_calls], COMPLETED_CALLS)
            self.assertEqual([path for path, _ in alternate_calls], ["/api/tags", "/api/ps"])
            _, err = daemon.communicate(timeout=5)
            self.assertEqual(daemon.returncode, 0, err)

    def test_no_alternate_after_durable_disclosure(self):
        with (tempfile.TemporaryDirectory() as name, endpoint("tools") as (primary, primary_calls),
              endpoint("warm") as (alternate, alternate_calls)):
            p = Path(name)
            key, _, cert, cert_sha, _, args, daemon = self.profile(p)
            alternate_lease = p / "alternate"
            alternate_lease.mkdir(mode=0o700)
            options = [*args, "--alternate-worker", str(alternate), str(alternate_lease)]
            result = self.invoke(p / "worker", key, cert, cert_sha, primary, options)
            self.assertEqual(result.returncode, 2, result.stderr)
            self.assertEqual(result.stdout, "")
            self.assertTrue((p / "controller" / "claim.json").exists())
            self.assertTrue((p / "worker" / "request.json").exists())
            self.assertFalse((p / "worker" / "result.json").exists())
            self.assertEqual(sum(route == "/api/chat" for route, _ in primary_calls), 1)
            self.assertEqual(alternate_calls, [])
            retry = self.invoke(p / "reject", key, cert, cert_sha, primary, options)
            self.assertEqual(retry.returncode, 2, retry.stderr)
            self.assertEqual(sum(route == "/api/chat" for route, _ in primary_calls), 1)
            self.assertEqual(alternate_calls, [])
            self.close_server(daemon)

    def test_slow_tls_delivery_does_not_keep_local_gpu_lease(self):
        with tempfile.TemporaryDirectory() as name, endpoint("warm") as (port, calls):
            p = Path(name)
            key, _, cert, cert_sha, _, args, daemon = self.profile(p, drop="hold_post")
            worker = subprocess.Popen(self.command(p / "worker", key, cert, cert_sha, port, args),
                                      stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            self.addCleanup(self.close_server, worker)
            try:
                until = time.monotonic() + 3
                while not (p / "receiving").exists():
                    self.assertLess(time.monotonic(), until, "TLS peer did not receive the POST")
                    time.sleep(.02)
                self.assertIsNone(worker.poll(), "HTTPS acknowledgement must still be pending")
                self.assertTrue((p / "worker" / "result.json").is_file())
                fd = os.open(p / "lease", os.O_RDONLY | os.O_DIRECTORY)
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                finally:
                    os.close(fd)
            finally:
                (p / "deliver").touch()
            out, err = worker.communicate(timeout=5)
            self.assertEqual(worker.returncode, 0, err)
            remote_out, remote_err = daemon.communicate(timeout=5)
            self.assertEqual(daemon.returncode, 0, remote_err)
            self.assertEqual(json.loads(out)["result_sha256"], json.loads(remote_out)["result_sha256"])
            self.assertEqual([path for path, _ in calls], COMPLETED_CALLS)

    def test_inspect_pins_exact_recovery_sha_after_lost_tls_ack(self):
        with tempfile.TemporaryDirectory() as name, endpoint("warm") as (port, calls):
            p = Path(name)
            key, recovery_key, cert, cert_sha, request_sha, args, offer = self.profile(p, drop="before")
            flags = args[:args.index("--channel-port")]
            def inspect(directory, *extra):
                return subprocess.run([sys.executable, "-IB", SCRIPT, "inspect", "--directory", directory,
                                       *flags, *extra], capture_output=True, text=True, timeout=5)

            staged = inspect(p / "controller")
            self.assertEqual(staged.returncode, 0, staged.stderr)
            self.assertEqual(json.loads(staged.stdout), {"request_sha256": request_sha,
                             "claim_record_present": False, "result_file_present": False})
            # The actual running controller owns this job lock.
            busy = inspect(p / "controller", "--diagnostics")
            self.assertEqual(busy.returncode, 0, busy.stderr)
            self.assertTrue(json.loads(busy.stdout)["local_job_lock_held"])
            self.assertNotIn("finish_reason", json.loads(busy.stdout))
            worker = self.invoke(p / "worker", key, cert, cert_sha, port, args)
            self.assertEqual(worker.returncode, 2, worker.stderr)
            self.close_server(offer)

            idle = inspect(p / "controller", "--diagnostics")
            self.assertEqual(idle.returncode, 0, idle.stderr)
            self.assertFalse(json.loads(idle.stdout)["local_job_lock_held"])
            controller_state = inspect(p / "controller")
            self.assertEqual(controller_state.returncode, 0, controller_state.stderr)
            self.assertEqual(json.loads(controller_state.stdout), {"request_sha256": request_sha,
                             "claim_record_present": True, "result_file_present": False})
            wrong = inspect(p / "controller", "--context", "768")
            self.assertEqual(wrong.returncode, 2)
            self.assertEqual(wrong.stdout, "")
            worker_state = inspect(p / "worker")
            self.assertEqual(worker_state.returncode, 0, worker_state.stderr)
            result_file = p / "worker" / "result.json"
            expected = hashlib.sha256(result_file.read_bytes()).hexdigest()
            self.assertEqual(json.loads(worker_state.stdout), {"request_sha256": request_sha,
                             "claim_record_present": False, "result_file_present": True,
                             "result_sha256": expected})
            diagnostic = inspect(p / "worker", "--diagnostics")
            self.assertEqual(diagnostic.returncode, 0, diagnostic.stderr)
            self.assertEqual(json.loads(diagnostic.stdout), {**json.loads(worker_state.stdout),
                             "local_job_lock_held": False, "finish_reason": "stop"})
            recovered = self.offer(p, recovery_key, cert, args, recover=expected)
            returned = self.invoke(p / "worker", recovery_key, cert, cert_sha, port,
                                   [*args, "--return-result-sha256", expected])
            self.assertEqual(returned.returncode, 0, returned.stderr)
            recovered.communicate(timeout=5)
            controller_state = inspect(p / "controller")
            self.assertEqual(controller_state.returncode, 0, controller_state.stderr)
            self.assertEqual(json.loads(controller_state.stdout), {"request_sha256": request_sha,
                             "claim_record_present": True, "result_file_present": True,
                             "result_sha256": expected})
            self.assertEqual([url for url, _ in calls], COMPLETED_CALLS)

    def test_resume_saved_request_locally_without_redisclosure(self):
        with tempfile.TemporaryDirectory() as name, endpoint("warm", context_length=512) as (port, calls):
            p = Path(name)
            key, recovery_key, cert, cert_sha, request_sha, args, offer = self.profile(
                p, resource_limits=("--context", "512", "--max-tokens", "24", "--max-vram-mib", "1600"))
            command = self.command(p / "worker", key, cert, cert_sha, port, args)
            staged = subprocess.run([*command[:2], "-c", DROP, SCRIPT, "staged", *command[3:]],
                                    capture_output=True, timeout=12)
            self.assertEqual(staged.returncode, -9, staged.stderr)
            request, result = [p / "worker" / f for f in ("request.json", "result.json")]
            self.assertEqual(hashlib.sha256(request.read_bytes()).hexdigest(), request_sha)
            self.assertFalse(result.exists())
            self.assertEqual([url for url, _ in calls], ["/api/tags", "/api/ps"])
            self.close_server(offer)

            replay = subprocess.run(self.offer_command(p, recovery_key, cert, args),
                                    capture_output=True, timeout=5)
            self.assertEqual(replay.returncode, 2, replay.stderr)
            self.assertIn("daha önce ayrıldı".encode(), replay.stderr)
            port_arg = args.index("--channel-port")
            local_flags = [*args[:port_arg], *args[port_arg + 2:]]
            resumed = subprocess.run([sys.executable, "-B", HANDOFF, "run",
                                      "--directory", p / "worker", "--gpu-lease-dir", p / "lease",
                                      "--port", str(port), "--timeout", "8", *local_flags],
                                     capture_output=True, text=True, timeout=12)
            self.assertEqual(resumed.returncode, 0, resumed.stderr)
            result_sha = json.loads(resumed.stdout)["result_sha256"]
            self.assertEqual(hashlib.sha256(result.read_bytes()).hexdigest(), result_sha)

            recovered = self.offer(p, recovery_key, cert, args, recover=result_sha)
            sent = self.invoke(p / "worker", recovery_key, cert, cert_sha, port,
                               [*args, "--return-result-sha256", result_sha])
            self.assertEqual(sent.returncode, 0, sent.stderr)
            recovered.communicate(timeout=5)
            self.assertEqual(recovered.returncode, 0)
            self.assertEqual((p / "controller" / "result.json").read_bytes(), result.read_bytes())
            self.assertEqual([url for url, _ in calls], COMPLETED_CALLS)
            chat, = [body for url, body in calls if url == "/api/chat"]
            self.assertEqual(chat["options"]["num_ctx"], 512)
            self.assertEqual(chat["options"]["num_predict"], 24)

    def test_return_existing_result_over_tls_without_repeating_inference(self):
        for drop in ("before", "after"):
            with self.subTest(drop=drop), tempfile.TemporaryDirectory() as name, endpoint("warm") as (port, calls):
                p = Path(name)
                key, recovery_key, cert, cert_sha, _, args, daemon = self.profile(p, drop=drop)
                worker = self.invoke(p / "worker", key, cert, cert_sha, port, args)
                self.assertEqual(worker.returncode, 2, worker.stderr)
                self.assertEqual(worker.stdout, "")
                self.close_server(daemon)
                result = p / "worker" / "result.json"
                marker = p / "controller" / "claim.json"
                self.assertEqual(marker.stat().st_mode & 0o777, 0o600)
                replay = subprocess.run(self.offer_command(p, recovery_key, cert, args),
                                        capture_output=True, timeout=5)
                self.assertEqual(replay.returncode, 2, replay.stderr)
                self.assertIn("daha önce ayrıldı".encode(), replay.stderr)
                self.assertEqual(replay.stdout, b"")
                if drop == "before":
                    # Simulate an older release's on-disk state; exercise the
                    # explicit original no-marker result recovery as well.
                    marker.unlink()
                    # Existing exact-SHA output from the previous release has
                    # only a lower VRAM sample and remains recoverable.
                    legacy = json.loads(result.read_text())
                    del legacy["reply"]["ollama_reported_gpu_peak_sample_mib"]
                    result.write_text(json.dumps(legacy, ensure_ascii=False, sort_keys=True,
                                                 separators=(",", ":")) + "\n")
                expected = hashlib.sha256(result.read_bytes()).hexdigest()
                controller = p / "controller" / "result.json"
                self.assertEqual(controller.exists(), drop == "after")
                prior = controller.stat().st_ino if controller.exists() else None
                if prior is not None:
                    refused = subprocess.run(
                        [sys.executable, "-IB", SCRIPT, "offer", "--directory", p / "controller",
                         "--channel-key-file", recovery_key, "--cert", cert, "--tls-key", p / "tls.key",
                         *args, "--recover-result-sha256", "e" * 64], capture_output=True, timeout=5,
                    )
                    self.assertEqual(refused.returncode, 2)
                    self.assertEqual(refused.stdout, b"")
                    self.assertEqual(controller.stat().st_ino, prior)
                if marker.exists():
                    different = subprocess.run(
                        self.offer_command(p, recovery_key, cert, [*args, "--context", "768"], recover=expected),
                        capture_output=True, timeout=5)
                    self.assertEqual(different.returncode, 2, different.stderr)
                    self.assertEqual(different.stdout, b"")
                    self.assertIn("kaynak sınırı".encode(), different.stderr)
                recovery = self.offer(p, recovery_key, cert, args, recover=expected)
                remote_port = int(args[args.index("--channel-port") + 1])
                with closing(http.client.HTTPSConnection("127.0.0.1", remote_port,
                        context=ssl.create_default_context(cafile=str(cert)), timeout=3)) as client:
                    client.request("GET", "/v1/job", headers={"Authorization": "Bearer " + recovery_key.read_text().strip()})
                    response = client.getresponse()
                    self.assertEqual(response.status, 404)
                    self.assertNotIn(MESSAGE.encode(), response.read())
                wrong = self.invoke(p / "worker", recovery_key, cert, cert_sha, port,
                                    [*args, "--return-result-sha256", "e" * 64])
                self.assertEqual(wrong.returncode, 2)
                recovered = self.invoke(p / "worker", recovery_key, cert, cert_sha, port,
                                        [*args, "--return-result-sha256", expected])
                self.assertEqual(recovered.returncode, 0, recovered.stderr)
                server_out, server_err = recovery.communicate(timeout=5)
                self.assertEqual(recovery.returncode, 0, server_err)
                self.assertEqual(json.loads(recovered.stdout)["result_sha256"], expected)
                self.assertEqual(json.loads(server_out)["result_sha256"], expected)
                self.assertEqual(controller.read_bytes(), result.read_bytes())
                if prior is not None:
                    self.assertEqual(controller.stat().st_ino, prior)
                self.assertEqual([path for path, _ in calls],
                                 COMPLETED_CALLS)

    def test_resource_mismatch_and_resident_ceiling_keep_offer_available(self):
        flags = ("--context", "1024", "--max-tokens", "72", "--min-vram-mib", "1024", "--max-vram-mib", "1792")
        with tempfile.TemporaryDirectory() as name, endpoint("warm", vram_mib=2048) as (port, large_calls), \
                endpoint("warm", vram_mib=1536, context_length=1024) as (fitting_port, fitting_calls):
            p = Path(name)
            key, _, cert, cert_sha, _, args, daemon = self.profile(p, resource_limits=flags)
            mismatch = [*args]
            mismatch[mismatch.index("--max-tokens") + 1] = "73"
            denied = self.invoke(p / "reject", key, cert, cert_sha, port, mismatch)
            self.assertEqual(denied.returncode, 2, denied.stderr)
            self.assertEqual(large_calls, [])
            self.assertEqual(list((p / "reject").iterdir()), [])
            warmup = self.invoke(p / "reject", key, cert, cert_sha, port, [*args, "--warmup"])
            self.assertEqual(warmup.returncode, 2, warmup.stderr)
            self.assertEqual(large_calls, [])
            denied = self.invoke(p / "reject", key, cert, cert_sha, port, args)
            self.assertEqual(denied.returncode, 2, denied.stderr)
            self.assertIn("üst sınırı", denied.stderr)
            self.assertEqual(list((p / "reject").iterdir()), [])
            self.assertEqual([url for url, _ in large_calls], ["/api/tags", "/api/ps"])
            allowed = self.invoke(p / "worker", key, cert, cert_sha, fitting_port, args)
            self.assertEqual(allowed.returncode, 0, allowed.stderr)
            self.assertEqual([url for url, _ in fitting_calls], COMPLETED_CALLS)
            self.assertEqual(next(body for url, body in fitting_calls if url == "/api/chat")["options"],
                             {"num_ctx": 1024, "num_predict": 72, "temperature": 0.0})
            server_out, server_err = daemon.communicate(timeout=5)
            self.assertEqual(daemon.returncode, 0, server_err)
            expected = {"context": 1024, "max_tokens": 72, "min_vram_mib": 1024, "max_vram_mib": 1792}
            self.assertEqual(json.loads(allowed.stdout)["resource_limits"], expected)
            self.assertEqual(json.loads(server_out)["resource_limits"], expected)
            result = json.loads((p / "controller" / "result.json").read_text())["reply"]
            self.assertEqual(result["ollama_reported_gpu_peak_sample_mib"], 1536)

    def test_finite_gpu_offer_requires_exact_resident_context_before_claim(self):
        profile = ("--context", "1024", "--max-vram-mib", "1792")
        with tempfile.TemporaryDirectory() as name, endpoint("warm", context_length=1024) as (port, calls):
            p = Path(name)
            key, _, cert, cert_sha, _, args, daemon = self.profile(p, resource_limits=profile)
            for observed in (None, 2048):
                with self.subTest(observed=observed), endpoint("warm", context_length=observed) as (mismatch, queried):
                    denied = self.invoke(p / "reject", key, cert, cert_sha, mismatch, args)
                    self.assertEqual(denied.returncode, 2, denied.stderr)
                    self.assertEqual(denied.stdout, "")
                    self.assertIn("yüklü bağlamı", denied.stderr)
                    self.assertEqual([url for url, _ in queried], ["/api/tags", "/api/ps"])
                    self.assertFalse((p / "controller" / "claim.json").exists())
                    self.assertEqual(list((p / "reject").iterdir()), [])
            accepted = self.invoke(p / "worker", key, cert, cert_sha, port, args)
            self.assertEqual(accepted.returncode, 0, accepted.stderr)
            daemon.communicate(timeout=5)
            self.assertEqual(daemon.returncode, 0)
            self.assertEqual([url for url, _ in calls], COMPLETED_CALLS)

    def test_one_shared_gpu_lease_keeps_second_tls_offer_unclaimed(self):
        with tempfile.TemporaryDirectory() as name, endpoint("timeout") as (port, calls):
            root = Path(name)
            a, b = root / "a", root / "b"
            a.mkdir(mode=0o700)
            b.mkdir(mode=0o700)
            a_key, _, a_cert, a_sha, _, a_args, a_offer = self.profile(a)
            b_key, _, b_cert, b_sha, _, b_args, b_offer = self.profile(b, message='{"message":"İkinci açık iş."}')
            with subprocess.Popen(self.command(a / "worker", a_key, a_cert, a_sha, port, a_args),
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as first:
                until = time.monotonic() + 5
                while not any(url == "/api/chat" for url, _ in calls) and time.monotonic() < until:
                    time.sleep(.025)
                self.assertIn("/api/chat", [url for url, _ in calls])
                before = list(calls)
                denied = self.invoke(b / "reject", b_key, b_cert, b_sha, port, b_args, lease=a / "lease")
                self.assertEqual(denied.returncode, 2, denied.stderr)
                self.assertIn("meşgul", denied.stderr)
                self.assertEqual(list((b / "reject").iterdir()), [])
                self.assertEqual(calls, before)
                _, failure = first.communicate(timeout=6)
                self.assertEqual(first.returncode, 0, failure)
            allowed = self.invoke(b / "worker", b_key, b_cert, b_sha, port, b_args, lease=a / "lease")
            self.assertEqual(allowed.returncode, 0, allowed.stderr)
            a_offer.communicate(timeout=5)
            b_offer.communicate(timeout=5)
            self.assertEqual(a_offer.returncode, 0)
            self.assertEqual(b_offer.returncode, 0)
            self.assertEqual([url for url, _ in calls], COMPLETED_CALLS * 2)

    def test_worker_keeps_gpu_lease_when_pull_parent_is_killed(self):
        release = threading.Event()
        with tempfile.TemporaryDirectory() as name, endpoint("warm", first_chat_release=release) as (port, calls):
            root = Path(name)
            a, b = root / "a", root / "b"
            a.mkdir(mode=0o700)
            b.mkdir(mode=0o700)
            a_key, _, a_cert, a_sha, _, a_args, a_offer = self.profile(a)
            b_key, _, b_cert, b_sha, _, b_args, b_offer = self.profile(b, message='{"message":"Sonraki planlı iş."}')
            with subprocess.Popen(self.command(a / "worker", a_key, a_cert, a_sha, port, a_args),
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as first:
                until = time.monotonic() + 5
                while not any(url == "/api/chat" for url, _ in calls) and time.monotonic() < until:
                    time.sleep(.025)
                self.assertIn("/api/chat", [url for url, _ in calls])
                first.kill()
                first.communicate(timeout=3)
                try:
                    denied = self.invoke(b / "reject", b_key, b_cert, b_sha, port, b_args, lease=a / "lease")
                    self.assertEqual(denied.returncode, 2, denied.stderr)
                    self.assertIn("meşgul", denied.stderr)
                    self.assertEqual(list((b / "reject").iterdir()), [])
                finally:
                    release.set()
            until = time.monotonic() + 5
            fd = os.open(a / "lease", os.O_RDONLY | os.O_DIRECTORY)
            try:
                while True:
                    try:
                        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        break
                    except BlockingIOError:
                        self.assertLess(time.monotonic(), until, "worker did not release inherited lease")
                        time.sleep(.025)
            finally:
                os.close(fd)
            allowed = self.invoke(b / "worker", b_key, b_cert, b_sha, port, b_args, lease=a / "lease")
            self.assertEqual(allowed.returncode, 0, allowed.stderr)
            self.close_server(a_offer)
            b_offer.communicate(timeout=5)
            self.assertEqual(b_offer.returncode, 0)
            self.assertEqual([url for url, _ in calls], COMPLETED_CALLS * 2)

    def test_bounded_foreground_wait_keeps_offer_available(self):
        with tempfile.TemporaryDirectory() as name, endpoint("warm") as (port, calls):
            p = Path(name)
            key, _, cert, cert_sha, _, args, daemon = self.profile(p)
            fd = os.open(p / "lease", os.O_RDONLY | os.O_DIRECTORY)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                started = time.monotonic()
                timeout = self.invoke(p / "reject", key, cert, cert_sha, port, [*args, "--gpu-wait-seconds", "1"])
                self.assertEqual(timeout.returncode, 2, timeout.stderr)
                self.assertIn("bekleme süresi doldu", timeout.stderr)
                self.assertGreaterEqual(time.monotonic() - started, .95)
                self.assertEqual(timeout.stdout, "")
                self.assertEqual(calls, [])
                self.assertEqual(list((p / "reject").iterdir()), [])
                with subprocess.Popen(
                        self.command(p / "worker", key, cert, cert_sha, port, [*args, "--gpu-wait-seconds", "5"]),
                        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as ready:
                    time.sleep(.45)
                    self.assertIsNone(ready.poll(), "worker did not wait for lease")
                    self.assertEqual(calls, [])
                    self.assertEqual(list((p / "worker").iterdir()), [])
                    fcntl.flock(fd, fcntl.LOCK_UN)
                    ready_out, ready_err = ready.communicate(timeout=10)
                    self.assertEqual(ready.returncode, 0, ready_err)
            finally:
                os.close(fd)
            server_out, server_err = daemon.communicate(timeout=5)
            self.assertEqual(daemon.returncode, 0, server_err)
            self.assertEqual(json.loads(ready_out)["result_sha256"], json.loads(server_out)["result_sha256"])
            self.assertEqual([url for url, _ in calls], COMPLETED_CALLS)

    def test_wait_refuses_wrong_offer_without_waiting_or_claiming(self):
        with tempfile.TemporaryDirectory() as name, endpoint("warm") as (port, calls):
            p = Path(name)
            key, wrong_key, cert, cert_sha, _, args, daemon = self.profile(p)
            fd = os.open(p / "lease", os.O_RDONLY | os.O_DIRECTORY)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                wrong = self.invoke(p / "reject", wrong_key, cert, cert_sha, port,
                                    [*args, "--gpu-wait-seconds", "6"])
                self.assertEqual(wrong.returncode, 2, wrong.stderr)
                self.assertIn("çekilmeye hazır değil", wrong.stderr)
                self.assertFalse((p / "controller" / "claim.json").exists())
                self.assertEqual(list((p / "reject").iterdir()), [])
                self.assertEqual(calls, [])
            finally:
                os.close(fd)
            allowed = self.invoke(p / "worker", key, cert, cert_sha, port, args)
            self.assertEqual(allowed.returncode, 0, allowed.stderr)
            daemon.communicate(timeout=5)
            self.assertEqual(daemon.returncode, 0)
            self.assertEqual([url for url, _ in calls], COMPLETED_CALLS)

    def test_wait_rejects_replaced_lease_inode(self):
        import importlib.util
        from unittest.mock import patch
        spec = importlib.util.spec_from_file_location("gpu_wait_contract", SCRIPT)
        exchange = importlib.util.module_from_spec(spec)
        with patch.object(sys, "path", list(sys.path)):
            spec.loader.exec_module(exchange)
        with tempfile.TemporaryDirectory() as scratch:
            p = Path(scratch)
            shared, worker = p / "lease", p / "job"
            shared.mkdir(mode=0o700)
            worker.mkdir(mode=0o700)
            held = os.open(shared, os.O_RDONLY | os.O_DIRECTORY)
            def change_inode(_seconds):
                shared.rename(p / "old-lease")
                shared.mkdir(mode=0o700)
                fcntl.flock(held, fcntl.LOCK_UN)
            try:
                fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
                with exchange.directory(worker) as job_fd, patch.object(exchange.time, "sleep", change_inode):
                    with self.assertRaisesRegex(exchange.WorkerError, "beklerken değişti"):
                        with exchange.worker_lease(shared, job_fd, wait_seconds=2):
                            self.fail("A detached lease inode must not authorize GPU admission")
            finally:
                os.close(held)
            self.assertEqual(list(worker.iterdir()), [])

    def test_controller_death_after_durable_claim_cannot_reissue_request(self):
        with tempfile.TemporaryDirectory() as name, endpoint("warm") as (port, calls):
            p = Path(name)
            key, new_key, cert, cert_sha, request_sha, args, daemon = self.profile(p, drop="claimed")
            # An authorized HEAD is nonclaiming; worker then actually
            # negotiates TLS GET, whose response is dropped by server death.
            failed = self.invoke(p / "worker", key, cert, cert_sha, port, args)
            self.assertEqual(failed.returncode, 2, failed.stderr)
            daemon.communicate(timeout=5)
            self.assertEqual(daemon.returncode, -9)
            marker_path = p / "controller" / "claim.json"
            marker = marker_path.read_bytes()
            self.assertEqual(marker_path.stat().st_mode & 0o777, 0o600)
            self.assertEqual(json.loads(marker), {
                "schema": "aura.local-gpu-claim.v1", "request_sha256": request_sha,
                "model": TAG, "model_sha256": DIGEST, "context": 2048,
                "max_tokens": 256, "min_vram_mib": 256, "max_vram_mib": 1024 * 1024,
            })
            self.assertNotIn(TOKEN.encode(), marker)
            self.assertNotIn(MESSAGE.encode(), marker)
            self.assertEqual(list((p / "worker").iterdir()), [])
            self.assertEqual([url for url, _ in calls], ["/api/tags", "/api/ps"])
            self.assertFalse((p / "controller" / "result.json").exists())
            replay = subprocess.run(self.offer_command(p, new_key, cert, args), capture_output=True, timeout=5)
            self.assertEqual(replay.returncode, 2, replay.stderr)
            self.assertEqual(replay.stdout, b"")
            self.assertIn("daha önce ayrıldı".encode(), replay.stderr)
            self.assertEqual(marker_path.read_bytes(), marker)

    def test_unclaimed_offer_can_be_restarted_with_fresh_channel_key(self):
        with tempfile.TemporaryDirectory() as name, endpoint("warm") as (port, calls):
            p = Path(name)
            _, new_key, cert, cert_sha, _, args, daemon = self.profile(p)
            self.close_server(daemon)
            self.assertFalse((p / "controller" / "claim.json").exists())
            restarted = self.offer(p, new_key, cert, args)
            completed = self.invoke(p / "worker", new_key, cert, cert_sha, port, args)
            self.assertEqual(completed.returncode, 0, completed.stderr)
            send, err = restarted.communicate(timeout=5)
            self.assertEqual(restarted.returncode, 0, err)
            self.assertEqual(json.loads(send)["result_sha256"], json.loads(completed.stdout)["result_sha256"])
            self.assertEqual([url for url, _ in calls], COMPLETED_CALLS)
