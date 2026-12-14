from functools import partial
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import sys
import time
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"scripts/model_factory"))
import a10_repro as r

H="a"*64
GPU="GPU-12345678-1234-1234-1234-123456789abc"
def j(p,data):p.write_text(json.dumps(data))
def mock_fixture(root, fail=None):
    calls=[]
    def invoke(cmd, name, **kwargs):
        calls.append(name)
        if name=="plan-resume":
            return dict(status="checkpoint_resume_plan_only",checkpoint_sha256=H,
                        run_identity_sha256=cmd[cmd.index("--run-identity-sha256")+1],
                        precision="fp16",revision=r.REV),{}
        if name=="resume":
            assert cmd[cmd.index("--checkpoint-sha256")+1]==H
        dest=Path(cmd[cmd.index("--run-dir")+1])
        dest.mkdir(exist_ok=True)
        end=2 if name=="pause" else 6
        if name!="resume":j(dest/"aura-run.json",{"test_only":True})
        for i in ((4,6) if name=="resume" else range(2,end+1,2)):
            ck=dest/"checkpoints"/f"checkpoint-{i}";ck.mkdir(parents=True)
            j(ck/".aura-checkpoint-complete",{"step":i})
            j(ck/"trainer_state.json",{"global_step":i,"num_input_tokens_seen":i*1024})
            for f in r.BINARY_STATE:
                (ck/f).write_text(f+"broken" if fail==(name,f) else f)
        if name!="pause":
            (dest/"adapter").mkdir()
            (dest/"adapter"/"adapter_model.safetensors").write_text("identical fixture")
        j(dest/f"experiment-step-{end}.json",dict(schema=1,profile="qlora-nf4-r8-v1",physical_acceptance=False,
          non_padding_tokens_since_resume=(0 if fail=="count" else (end-2 if name=="resume" else end)*1024),
          wall_seconds_including_eval_checkpoint=5,checkpoint_save_wall_seconds=.1,
          checkpoint_save_count=1,peak_cuda_allocated_bytes=1000000,peak_cuda_reserved_bytes=2000000))
        return (dict(status="checkpoint_paused",resume_step=2) if name=="pause" else
                dict(status="local_adapter_saved",steps=6,precision="fp16")),{}
    return calls,invoke
class Test(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root=Path(self.temp.name)
        self.args=SimpleNamespace(run_root=root,gpu_uuid=GPU,dataset_sha256=H,base=root/"base",
                                  dataset=root/"test.parquet",gpu_lease_dir=root/"lease")
        self.deadline=time.monotonic()+15
    def test_exact_2_plus_1_process_route_and_accounting(self):
        calls,inject=mock_fixture(self.args.run_root)
        result=r.suite(self.args,self.deadline,run=inject)
        self.assertEqual(["full-a","full-b","pause","plan-resume","resume"],calls)
        self.assertEqual(18432,result["non_padding_tokens"])
        self.assertFalse(result["quality_acceptance"])
        self.assertIsNone(result["billed_cost_usd"])
    def test_mismatch_prevents_resume(self):
        calls,inject=mock_fixture(self.args.run_root,("pause","scaler.pt"))
        with self.assertRaisesRegex(ValueError,"Duraklatılan checkpoint"):r.suite(self.args,self.deadline,run=inject)
        self.assertEqual(["full-a","full-b","pause"],calls)
    def test_fake_bad_counter_closed(self):
        calls,inject=mock_fixture(self.args.run_root,"count")
        with self.assertRaisesRegex(ValueError,"token"):r.suite(self.args,self.deadline,run=inject)
        self.assertEqual(["full-a"],calls)
    def test_real_cpu_child_with_fake_telemetry(self):
        guardian=partial(r.g.guard,sampler=lambda *_:(23028,700,4000,20))
        cmd=[sys.executable,"-c",'print(\'{"status":"cpu_fixture_only"}\')']
        out,v=r.execute_once(cmd,root=self.args.run_root,name="cpu",deadline=self.deadline,uuid=GPU,guardian=guardian)
        self.assertEqual("cpu_fixture_only",out["status"])
        self.assertEqual(700,v["min_free_mib"])
    def test_expired_budget_never_runs(self):
        with self.assertRaisesRegex(ValueError,"tükendi"):
            r.execute_once([],root=self.args.run_root,name="forbidden",deadline=0,uuid=GPU,
                           guardian=lambda *_,**__:self.fail("launched"))
if __name__=="__main__":unittest.main()
