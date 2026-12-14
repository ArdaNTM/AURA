"""One bounded 512-token A10 experiment; never provisions machines or accepts quality."""
import argparse
import hashlib
import importlib.metadata as md
import json
import math
import os
from pathlib import Path
import re
import signal
import stat
import subprocess
import sys
import time

import gpu_guard as g

HERE=Path(__file__).resolve().parent
REV=g.REVISION
DATA="LicenseRef-AURA-Benchmark-Only"
PROBE_SHA="95359619443cf66af439d24c01ead79e47d6310b3813308dbcf298eba3d2fabd"
STEPS=6
PAUSE=2
CONTEXT=512
HASH=re.compile(r"[a-f0-9]{64}\Z",re.ASCII)
BINARY_STATE=("adapter_model.safetensors","optimizer.pt","scheduler.pt","rng_state.pth","scaler.pt")
APPROVAL="approved-isolated-oracle-a10-512-repro"
MAX_FILE=512*1024**2
BUDGET_REF=re.compile(r"[A-Za-z0-9_.:-]{8,100}\Z",re.ASCII)


def need(test, message):
    if not test: raise ValueError(message)


def digest_json(obj):
    return hashlib.sha256(json.dumps(obj,sort_keys=True,separators=(",",":"),allow_nan=False).encode()).hexdigest()


def read(path,maximum):
    with os.fdopen(os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK),"rb") as f:
        i=os.fstat(f.fileno())
        need(stat.S_ISREG(i.st_mode) and i.st_nlink==1 and i.st_uid==os.geteuid()
             and not i.st_mode&0o022 and 0<i.st_size<=maximum,"Untrusted or oversized input: "+path.name)
        data=f.read(maximum+1)
        j=path.lstat()
        need(len(data)==i.st_size and (i.st_dev,i.st_ino,i.st_size,i.st_ctime_ns,i.st_mtime_ns)==
             (j.st_dev,j.st_ino,j.st_size,j.st_ctime_ns,j.st_mtime_ns),"Input changed: "+path.name)
        return data


def js(path):
    obj=json.loads(read(path,2**20))
    need(type(obj) is dict,"Non-object metadata")
    return obj


def sha(path,maximum=MAX_FILE,deadline=None,system=False):
    with os.fdopen(os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK),"rb") as f:
        i=os.fstat(f.fileno())
        need(stat.S_ISREG(i.st_mode) and (system or (i.st_nlink==1 and i.st_uid==os.geteuid()))
             and not i.st_mode&0o022 and 0<i.st_size<=maximum,"Untrusted or oversized input: "+path.name)
        digest=hashlib.sha256(); count=0
        while chunk:=f.read(1024**2):
            count+=len(chunk)
            need(count<=maximum and (deadline is None or time.monotonic()<deadline),"Evidence budget/file limit exceeded")
            digest.update(chunk)
        j=path.lstat()
        need(count==i.st_size and (i.st_dev,i.st_ino,i.st_size,i.st_ctime_ns,i.st_mtime_ns)==
             (j.st_dev,j.st_ino,j.st_size,j.st_ctime_ns,j.st_mtime_ns),"Input changed: "+path.name)
        return digest.hexdigest()


def pins():
    # Fingerprint source and installed distribution metadata, not a cryptographic
    # attestation of every installed native library. Use a pre-verified isolated image.
    files={p.name:sha(p,2**20) for p in sorted((*HERE.glob("*.py"), HERE/"train-cu128.lock"))}
    dists=sorted((d.metadata["Name"].lower().replace("_","-"),d.version) for d in md.distributions())
    need(len(dists)==len(dict(dists)),"Duplicate installed distribution name")
    return {"revision":REV,"factory_sha256":digest_json(files),
            "trainer_sha256":files["train_local.py"],
            "environment_sha256":digest_json(dict(python=sys.version,executable=sha(Path(sys.executable).resolve(),system=True),dist=dists))}


def checkpoint(run,step,deadline=None):
    p=run/"checkpoints"/f"checkpoint-{step}"
    need(p.resolve()==p and p.is_dir(),"Checkpoint dizini eksik veya yönlendirilmiş.")
    state=js(p/"trainer_state.json")
    need(js(p/".aura-checkpoint-complete")=={"step":step} and state.get("global_step")==step
         and type(state.get("num_input_tokens_seen")) is int
         and state["num_input_tokens_seen"]==step*2*CONTEXT,"Checkpoint adımı veya token sayısı eşleşmedi.")
    return {"tokens":state["num_input_tokens_seen"],
            "state_sha256":digest_json({name:sha(p/name,deadline=deadline) for name in BINARY_STATE})}


def metrics(run,step,expected_tokens):
    report=js(run/f"experiment-step-{step}.json")
    tokens=report.get("non_padding_tokens_since_resume")
    wall=report.get("wall_seconds_including_eval_checkpoint")
    checkpoint_wall=report.get("checkpoint_save_wall_seconds")
    count=report.get("checkpoint_save_count")
    alloc=report.get("peak_cuda_allocated_bytes")
    reserve=report.get("peak_cuda_reserved_bytes")
    need(report.get("schema")==1 and report.get("profile")=="qlora-nf4-r8-v1"
         and report.get("physical_acceptance") is False
         and type(tokens) is int and tokens==expected_tokens and type(count) is int and count>0
         and type(wall) in (float,int) and math.isfinite(wall) and wall>0
         and type(checkpoint_wall) in (float,int) and math.isfinite(checkpoint_wall) and 0<=checkpoint_wall<=wall
         and type(alloc) is int and type(reserve) is int and 0<alloc<=reserve<=24576*2**20,
         "Eğitim kaydı, token veya VRAM doğrulaması başarısız.")
    return dict(nonpadding=tokens,trainer_wall_seconds=wall,checkpoint_seconds=checkpoint_wall,
                checkpoint_count=count,torch_peak_allocated_bytes=alloc,torch_peak_reserved_bytes=reserve)


def execute_once(argv, *, root, name, deadline, uuid, clock=time.monotonic, guardian=g.guard):
    remaining=deadline-clock()
    need(remaining>1.5,"Onaylı toplam süre tükendi.")
    log=root/(name+".stdout.json")
    with log.open("xb") as dest:
        def spawn_checked(argv, **kwargs):
            return subprocess.Popen(argv,stdout=dest,**kwargs)
        r=guardian(argv,smi=Path("/usr/bin/nvidia-smi"),uuid=uuid,seconds=remaining,spawn=spawn_checked)
    # Pin telemetry status to child exit AND actual data under the unchanged guard.
    need(r.get("status")=="fit_passed" and r.get("child_exit")==0 and r.get("sample_count",0)>=2
         and type(r.get("min_free_mib")) is int and r["min_free_mib"]>=g.MIB_FLOOR,
         "Guard blocked stage "+name+": "+str(r.get("error"))[:500])
    need(clock()<deadline,"Total approval window elapsed")
    return js(log),r


def suite(args, deadline, run=execute_once, clock=time.monotonic):
    root=args.run_root
    common=[sys.executable,"-B",str(HERE/"train_local.py")]
    train=common+["train","--base",str(args.base),"--revision",REV,"--dataset",str(args.dataset),
       "--dataset-sha256",args.dataset_sha256,"--allow-license",DATA,"--max-length",str(CONTEXT),
       "--steps",str(STEPS),"--save-steps","2","--accumulate","2","--seed","42","--batch-layout","bucketed",
       "--training-precision","fp16","--training-weights","nf4","--micro-batch-size","1",
       "--training-optimizer","paged-adamw-8bit","--gpu-lease-dir",str(args.gpu_lease_dir)]
    telemetry={}
    def invoke(name,arguments,expect):
        result,guard=run(arguments,root=root,name=name,deadline=deadline,uuid=args.gpu_uuid)
        need(result.get("status")==expect,"Unexpected stage status: "+name)
        telemetry[name]=guard
        return result

    # Later stages cannot fire after an earlier failure.
    rows={}
    checkpoints={}
    for name in ("full-a","full-b"):
        folder=root/name;out=invoke(name,train+["--run-dir",str(folder)],"local_adapter_saved")
        need(out.get("steps")==STEPS and out.get("precision")=="fp16","Full run optimizer count/profile failed")
        rows[name]=metrics(folder,STEPS,STEPS*2*CONTEXT)
        checkpoints[name]=[checkpoint(folder,k,deadline) for k in (PAUSE,4,STEPS)]
    need(checkpoints["full-a"]==checkpoints["full-b"],"Kesintisiz koşuların checkpoint durumları eşleşmedi.")
    folder=root/"restarted"
    cmd=train+["--run-dir",str(folder)]
    paused=invoke("pause",cmd+["--pause-after-checkpoint",str(PAUSE)],"checkpoint_paused")
    need(paused.get("resume_step")==PAUSE,"Pause step differs")
    rows["pause"]=metrics(folder,PAUSE,PAUSE*2*CONTEXT)
    pause_state=checkpoint(folder,PAUSE,deadline)
    need(pause_state==checkpoints["full-a"][0],"Duraklatılan checkpoint kesintisiz koşularla eşleşmedi.")
    identity=sha(folder/"aura-run.json",2**20)
    prep=invoke("plan-resume",common+["plan-resume","--run-dir",str(folder),"--revision",REV,
          "--run-identity-sha256",identity,"--dataset-sha256",args.dataset_sha256,
          "--resume-step",str(PAUSE)],"checkpoint_resume_plan_only")
    cp=prep.get("checkpoint_sha256")
    need(prep.get("run_identity_sha256")==identity and prep.get("precision")=="fp16"
         and prep.get("revision")==REV and isinstance(cp,str) and HASH.fullmatch(cp),"Resume acceptance pin mismatch")
    done=invoke("resume",cmd+["--resume-step",str(PAUSE),"--checkpoint-sha256",cp],"local_adapter_saved")
    need(done.get("steps")==STEPS and done.get("precision")=="fp16","Resumed optimizer count/profile failed")
    rows["resume"]=metrics(folder,STEPS,(STEPS-PAUSE)*2*CONTEXT)
    checkpoints["restarted"]=[checkpoint(folder,k,deadline) for k in (PAUSE,4,STEPS)]
    need(checkpoints["restarted"]==checkpoints["full-a"],"Devam koşusunun checkpoint durumları eşleşmedi.")
    adapters=[sha(root/n/"adapter"/"adapter_model.safetensors",deadline=deadline) for n in ("full-a","full-b","restarted")]
    need(len(set(adapters))==1,"Son adapter dosyaları eşleşmedi.")
    need(clock()<deadline,"Post-run evidence exceeded approval time")
    total=sum(r["nonpadding"] for r in rows.values())
    need(total==3*STEPS*2*CONTEXT,"Restart accounting must count resumed tokens once")
    return dict(status="bounded_512_reproducibility_passed",context=CONTEXT,steps_per_path=STEPS,
        checkpoint_state_sha256=checkpoints["full-a"],adapter_sha256=adapters[0],telemetry=telemetry,
        training_segments=rows,non_padding_tokens=total,
        checkpoint_seconds=sum(v["checkpoint_seconds"] for v in rows.values()),
        torch_peak_allocated_bytes=max(v["torch_peak_allocated_bytes"] for v in rows.values()),
        torch_peak_reserved_bytes=max(v["torch_peak_reserved_bytes"] for v in rows.values()),
        approved_compute_window_is_not_bill=True,
        billed_cost_usd=None,quality_acceptance=False,production_acceptance=False)


def preflight_data(x):
    need(x.dataset_sha256==PROBE_SHA,"Yalnız sabit 512-token donanım tanı Parquet dosyası kabul edilir.")
    import pyarrow as pa
    import pyarrow.parquet as pq
    from transformers import AutoTokenizer
    from train_local import encode_chat
    import verify_dataset as data
    tokenizer=AutoTokenizer.from_pretrained(x.base,local_files_only=True,use_fast=True,trust_remote_code=False)
    overlap=data.PromptOverlap()
    def observe(split,messages):
        overlap.observe(split,messages)
        ids,labels=encode_chat(tokenizer,messages,CONTEXT)
        need(len(ids)==CONTEXT and sum(y==tokenizer.eos_token_id for y in labels)==sum(m["role"]=="assistant" for m in messages),
             "Probe sequence length or labels differ")
    counts=data.verify(x.dataset,x.dataset_sha256,{DATA},pa,pq,observe=observe)
    need(counts=={"train":8,"validation":2,"test":2} and overlap.report()["distinct_overlapping_prompts"]==0,
         "Benchmark split counts or cross-split separation differ")


def main():
    p=argparse.ArgumentParser(description=__doc__,allow_abbrev=False)
    sub=p.add_subparsers(dest="action",required=True)
    sub.add_parser("pins")
    a=sub.add_parser("run",allow_abbrev=False)
    for k in ("base","dataset","run-root","gpu-lease-dir"):
        a.add_argument("--"+k,type=Path,required=True)
    for k in ("factory-sha256","environment-sha256","trainer-sha256","dataset-sha256","gpu-uuid","approval-reference"):
        a.add_argument("--"+k,required=True)
    for k in ("hourly-cost-cents","max-cost-cents","max-seconds"):
        a.add_argument("--"+k,required=True,type=int)
    a.add_argument("--approval",required=True,choices=(APPROVAL,))
    x=p.parse_args()
    if x.action=="pins":
        try:
            print(json.dumps(pins(),sort_keys=True));return 0
        except (ValueError,OSError) as e:
            print("Durduruldu: "+str(e),file=sys.stderr);return 2
    os.umask(0o077)
    started=time.monotonic()
    try:
        need(sys.platform=="linux" and os.geteuid()!=0 and "microsoft" not in Path("/proc/sys/kernel/osrelease").read_text().lower(),
             "Yetkisiz ve izole Linux işçisi gerekli; WSL kabul edilmez.")
        need(BUDGET_REF.fullmatch(x.approval_reference) and g.UUID.fullmatch(x.gpu_uuid),"Approval reference or physical UUID invalid")
        current=pins()
        need(all(getattr(x,k)==current[k] for k in ("factory_sha256","environment_sha256","trainer_sha256")),"Model Factory veya ortam SHA-256 kimliği eşleşmedi.")
        deadline=started+g.budget_seconds(x.max_cost_cents,x.hourly_cost_cents,x.max_seconds)
        need(all(y==y.resolve() and not y.is_relative_to("/mnt") for y in (x.base,x.dataset,x.run_root,x.gpu_lease_dir)) and x.base.name==REV and x.base.is_dir(),"Canonical isolated paths/revision required")
        need(x.dataset.suffix==".parquet" and x.dataset_sha256==PROBE_SHA and sha(x.dataset,2**20)==PROBE_SHA,"Onaylı 512-token tanı Parquet SHA-256 değeri eşleşmedi.")
        preflight_data(x)
        need(time.monotonic()<deadline-1.5,"Approval window elapsed during preflight")
        x.run_root.mkdir(mode=0o700,parents=False,exist_ok=False)
        previous=signal.getsignal(signal.SIGTERM)
        def cancel(_signum,_frame):raise KeyboardInterrupt("Operatör iptal etti.")
        signal.signal(signal.SIGTERM,cancel)
        try:
            result=suite(x,deadline)
        except (ValueError,OSError,KeyboardInterrupt,subprocess.SubprocessError) as e:
            result=dict(status="bounded_512_reproducibility_blocked",error=str(e),billed_cost_usd=None,quality_acceptance=False,production_acceptance=False)
        finally: signal.signal(signal.SIGTERM,previous)
        elapsed=time.monotonic()-started
        if result["status"].endswith("_passed"):
            result["suite_wall_non_padding_tokens_per_second"]=result["non_padding_tokens"]/elapsed
        result.update(current,elapsed_seconds_including_setup_and_evidence=elapsed,
                      approval_reference=x.approval_reference,dataset_sha256=x.dataset_sha256,
                      provider_claim="operator supplied; no cloud API attestation")
        with (x.run_root/"a10-repro-receipt.json").open("x",encoding="utf-8") as f:
            json.dump(result,f,ensure_ascii=False,allow_nan=False);f.write("\n");f.flush();os.fsync(f.fileno())
        print(json.dumps(result,ensure_ascii=False,allow_nan=False))
        return 0 if result["status"].endswith("_passed") else 2
    except (ValueError,OSError,KeyboardInterrupt,subprocess.SubprocessError,ImportError) as e:
        print("Durduruldu: "+str(e),file=sys.stderr);return 2

if __name__=="__main__": raise SystemExit(main())
