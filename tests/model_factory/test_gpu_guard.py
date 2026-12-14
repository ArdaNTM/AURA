import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

FILE = Path(__file__).resolve().parents[2] / "scripts/model_factory/gpu_guard.py"
loader = importlib.util.spec_from_file_location("gpu_guard", FILE)
g = importlib.util.module_from_spec(loader)
loader.loader.exec_module(g)
GPU = "GPU-12345678-1234-1234-1234-123456789abc"
ROW = f"{GPU}, NVIDIA A10, 23028, 921, 22093, 17\n"

class Proc:
    pid=4321
    def __init__(self,status):self.status=status
    def poll(self):return self.status
    def wait(self,timeout): self.waited=True;return -9

class TestGpuGuard(unittest.TestCase):
    def test_native_csv_invocation_through_safe_fake_binary(self):
        with tempfile.TemporaryDirectory() as w:
            exe=Path(w)/"nvidia-smi"
            exe.write_text("#!/bin/sh\n"+'''[ "$1" = "-i" ] && [ "$2" = "'''+GPU+'''" ] || exit 3
[ "$4" = "--format=csv,noheader,nounits" ] || exit 4
printf '%s\\n' "'''+ROW.strip()+'''"\n''')
            exe.chmod(0o700)
            self.assertEqual((23028,921,22093,17),g.take_sample(exe,GPU))
    def test_malformed_and_wrong_gpu_closed(self):
        for row in (ROW+ROW, ROW.replace("A10","A40"), ROW.replace("921","N/A"), ROW.replace("921","99999"), ROW.replace(GPU,"OTHER")):
            with self.assertRaises(ValueError):g.parse_sample(row,GPU)
    def test_low_memory_before_start_never_spawns(self):
        with patch.object(g,"stop_group") as stop:
            r=g.guard([],smi=None,uuid=GPU,seconds=10,sampler=lambda *_:(23028,511,22000,0),spawn=lambda *a,**k:self.fail("spawned"))
            self.assertEqual(("blocked_before_fit",511),(r["status"],r["min_free_mib"]));stop.assert_not_called()
    def test_gpu_falls_below_floor_after_spawn(self):
        data=iter([(23028,921,21000,3),(23028,511,22517,20)])
        proc=Proc(None)
        with patch.object(g.os,"killpg") as kill:
            r=g.guard(["fixed"],smi=None,uuid=GPU,seconds=10,sampler=lambda *_:next(data),spawn=lambda *a,**k:proc,delay=lambda *_:None)
            kill.assert_called_once_with(proc.pid,g.signal.SIGKILL)
        self.assertEqual("interrupted_fit",r["status"])
    def test_monitor_lost_after_spawn(self):
        proc=Proc(None)
        def sample(*_):
            if getattr(sample,"once",False): raise subprocess.TimeoutExpired("probe",.5)
            sample.once=True
            return 23028,921,21000,3
        with patch.object(g.os,"killpg") as kill:
            r=g.guard(["fixed"],smi=None,uuid=GPU,seconds=10,sampler=sample,spawn=lambda *a,**k:proc,delay=lambda *_:None)
            kill.assert_called_once()
        self.assertEqual("interrupted_fit",r["status"])
    def test_success_reports_not_billing(self):
        proc=Proc(0)
        def start(argv,env,start_new_session):
            self.assertTrue(start_new_session);self.assertEqual(GPU,env["CUDA_VISIBLE_DEVICES"])
            return proc
        r=g.guard(["fixed"],smi=None,uuid=GPU,seconds=10,sampler=lambda *_:(23028,512,22516,10),spawn=start,delay=lambda *_:None)
        self.assertEqual("fit_passed",r["status"]);self.assertIsNone(r["billed_cost_usd"]);self.assertFalse(r["checkpoint_resume_verified"])
    def test_budget_and_cli(self):
        self.assertEqual(17,g.budget_seconds(1,200,600))
        with self.assertRaises(ValueError):g.budget_seconds(0,200,10)
        result=subprocess.run([sys.executable,str(FILE),"--max-length","4096"],capture_output=True)
        self.assertEqual(2,result.returncode)
    def test_exact_native_receipt_and_capacity_selection(self):
        def row(micro, free=512, ctx=512, sku=GPU):
            native=dict(status="cuda_4b_one_step_fit_not_training_accepted",optimizer_steps=1,revision=g.REVISION,
                training_profile=g.PROFILE,synthetic_sequence_tokens=ctx,micro_batch_size=micro,
                non_padding_tokens=ctx*micro,precision="fp16",scope="one_optimizer_step_no_owner_data_no_published_adapter",
                elapsed_seconds=2.0,peak_cuda_allocated_bytes=100,peak_cuda_reserved_bytes=110)
            parsed=g.verify_fit(json.dumps(native),ctx,micro)
            with self.assertRaises(ValueError): g.verify_fit(json.dumps({**native,"optimizer_steps":0}),ctx,micro)
            return dict(status="fit_passed",fit=parsed,requested_context=ctx,requested_micro_batch_size=micro,
                min_free_mib=free,sample_count=3,gpu_uuid=sku,trainer_sha256="b"*64,revision=g.REVISION)
        r=g.choose_micro_batch([row(1),row(2),row(3,511),row(4)])
        self.assertEqual((r["micro_batch_size"],r["training_authorized"]),(2,False))
        for bad in ([row(1,511)], [row(1),row(2,ctx=192)], [row(1),row(2,sku="other")], [row(1),row(1)]):
            with self.assertRaises(ValueError): g.choose_micro_batch(bad)
if __name__=="__main__":unittest.main()
