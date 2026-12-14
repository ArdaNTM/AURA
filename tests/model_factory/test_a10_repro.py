from functools import partial
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import sys
import time
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"scripts/model_factory"))
import a10_repro as r

H="a"*64
GPU="GPU-12345678-1234-1234-1234-123456789abc"
def j(p,data):p.write_text(json.dumps(data))
def mock_fixture(root, fail=None, profile=r.REFERENCE, steady=False, mixed=False):
    calls=[]
    layout,precision,weights,micro,accum,optimizer=r.PROFILES[profile]
    if mixed and layout!="pack512-fa2": micro,accum=2,2
    checkpoints={0:0,2:1792,4:4352,6:6144} if mixed and layout!="pack512-fa2" else {i:i*1024 for i in (0,2,4,6)}
    model_profile="lora-bf16-r8-v1" if weights=="bf16" else "qlora-nf4-r8-v1"
    def invoke(cmd, name, **kwargs):
        calls.append(name)
        if name=="plan-resume":
            return dict(status="checkpoint_resume_plan_only",checkpoint_sha256=H,
                        run_identity_sha256=cmd[cmd.index("--run-identity-sha256")+1],
                        precision=precision,revision=r.REV),{}
        if name=="resume":
            assert cmd[cmd.index("--checkpoint-sha256")+1]==H
        assert all(cmd[cmd.index(k)+1]==str(v) for k,v in (
            ("--batch-layout",layout),("--training-precision",precision),("--training-weights",weights),
            ("--micro-batch-size",micro),("--accumulate",accum),("--training-optimizer",optimizer)))
        dest=Path(cmd[cmd.index("--run-dir")+1])
        dest.mkdir(exist_ok=True)
        end=2 if name=="pause" else 6
        extra={}
        if profile=="nf4-fp16-liger-ce":
            assert cmd[cmd.index("--training-loss-backend")+1]=="liger-ce"
            assert "--liger-wheel" in cmd
            extra=dict(loss_backend="liger-ce",liger_wheel_sha256=r.LIGER_SHA256)
        if mixed:
            extra["pack_sha256"]=r.digest_json([[[i,i+1],512] for i in range(0,12,2)]) if layout=="pack512-fa2" else None
        if name!="resume":j(dest/"aura-run.json",dict(precision=precision,accumulate=accum,
            dataset_sha256=H,revision=r.REV,profile=model_profile,max_length=512,max_steps=6,save_steps=2,seed=42,execution=dict(
              layout=layout,weight_dtype=weights,micro_batch_size=micro,optimizer=optimizer,**extra)))
        for i in ((4,6) if name=="resume" else range(2,end+1,2)):
            ck=dest/"checkpoints"/f"checkpoint-{i}";ck.mkdir(parents=True)
            j(ck/".aura-checkpoint-complete",{"step":i})
            j(ck/"trainer_state.json",{"global_step":i,"num_input_tokens_seen":checkpoints[i]})
            for f in r.BINARY_STATE if precision=="fp16" else r.BASE_STATE:
                (ck/f).write_text(f+"broken" if fail==(name,f) else f)
        if name!="pause":
            (dest/"adapter").mkdir()
            (dest/"adapter"/"adapter_model.safetensors").write_text("identical fixture")
        report=dict(schema=1,profile=model_profile,physical_acceptance=False,
          non_padding_tokens_since_resume=(0 if fail=="count" else checkpoints[end]-checkpoints[2 if name=="resume" else 0]),
          wall_seconds_including_eval_checkpoint=5,checkpoint_save_wall_seconds=.1,
          checkpoint_save_count=1,peak_cuda_allocated_bytes=1000000,peak_cuda_reserved_bytes=2000000)
        if steady:
            n=max(0,(end-2 if name=="resume" else end)-2)
            v=(checkpoints[end]-checkpoints[end-n]) if n else 0
            if fail=="window" and n: v+=128
            report["steady_state"]=dict(measured_optimizer_steps=n,non_padding_tokens=v,
                cuda_step_window_seconds=n*.5 if n else None,
                non_padding_tokens_per_second=(v/(n*.5) if n else None),warmup_optimizer_steps=2)
        j(dest/f"experiment-step-{end}.json",report)
        return (dict(status="checkpoint_paused",resume_step=2) if name=="pause" else
                dict(status="local_adapter_saved",steps=6,precision=precision)),{}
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
        self.assertEqual(r.REFERENCE,result["profile"])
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
    def test_each_profile_keeps_work_and_binds_resume_identity(self):
        for profile in r.PROFILES:
            with self.subTest(profile=profile), tempfile.TemporaryDirectory() as w:
                self.args.profile=profile; self.args.run_root=Path(w)
                _,run=mock_fixture(self.args.run_root,profile=profile,steady=True)
                self.args.liger_wheel=(Path(w)/"reviewed.whl") if profile=="nf4-fp16-liger-ce" else None
                with patch.object(r,"verify_liger_wheel") as reviewed:
                    result=r.suite(self.args,self.deadline,run=run)
                self.assertEqual(reviewed.called, self.args.liger_wheel is not None)
                self.assertEqual(18432,result["non_padding_tokens"])
                self.assertEqual(10,result["steady_state"]["measured_optimizer_steps"])
                self.assertEqual(2048,result["steady_state"]["non_padding_tokens_per_second"])
                self.assertFalse(result["packing_uplift_measured"])
    def test_steady_state_fails_closed(self):
        obj=dict(measured_optimizer_steps=4,non_padding_tokens=4096,
                 cuda_step_window_seconds=2.,non_padding_tokens_per_second=100,warmup_optimizer_steps=2)
        with self.assertRaisesRegex(ValueError,"rate"):r.verified_steady(obj,6144)
        obj.update(measured_optimizer_steps=0,non_padding_tokens=0,
                   cuda_step_window_seconds=None,non_padding_tokens_per_second=0)
        with self.assertRaisesRegex(ValueError,"Empty"):r.verified_steady(obj,2048)
    def test_unknown_profile_does_not_launch(self):
        self.args.profile="arbitrary"
        with self.assertRaisesRegex(ValueError,"Bilinmeyen"):
            r.suite(self.args,self.deadline,run=lambda *args,**kwargs:self.fail("launched"))
    def test_mixed_profiles_compare_two_complete_passes_and_variable_counters(self):
        for profile in r.MIXED_PROFILES:
            with self.subTest(profile=profile), tempfile.TemporaryDirectory() as w:
                self.args.workload="paired-192-320"; self.args.profile=profile; self.args.run_root=Path(w)
                _,run=mock_fixture(self.args.run_root,profile=profile,steady=True,mixed=True)
                result=r.suite(self.args,self.deadline,run=run)
                self.assertEqual((result["non_padding_tokens"],result["complete_epoch_count"],
                                  result["effective_examples_per_optimizer_update"]),(18432,2,4))
                self.assertFalse(result["packing_uplift_measured"])
                self.assertEqual(result["training_segments"]["pause"]["nonpadding"],
                                 1792 if profile==r.REFERENCE else 2048)
                self.assertEqual(result["training_segments"]["resume"]["steady_state"]["non_padding_tokens"],
                                 1792 if profile==r.REFERENCE else 2048)

    def test_rejects_mismatched_variable_window_even_when_rate_is_consistent(self):
        self.args.workload="paired-192-320"
        self.assertNotIn(2000,r.mixed_checkpoint_tokens(2,False))
        calls,inject=mock_fixture(self.args.run_root,fail="window",steady=True,mixed=True)
        with self.assertRaisesRegex(ValueError,"token budget"):
            r.suite(self.args,self.deadline,run=inject)
        self.assertEqual(calls,["full-a"])

    def test_expired_budget_never_runs(self):
        with self.assertRaisesRegex(ValueError,"tükendi"):
            r.execute_once([],root=self.args.run_root,name="forbidden",deadline=0,uuid=GPU,
                           guardian=lambda *_,**__:self.fail("launched"))
if __name__=="__main__":unittest.main()
