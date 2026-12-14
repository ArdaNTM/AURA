"""Bound one explicitly approved A10.1 CUDA fit; never provisions resources."""
import argparse
import hashlib
import sys
import csv
from decimal import Decimal
import json
import math
import os
from pathlib import Path
import re
import signal
import subprocess
import time
import tempfile

REVISION = "cdbee75f17c01a7cc42f958dc650907174af0554"
MIB_FLOOR = 512
PROFILE = "qlora-nf4-r8-fp16-256-deterministic-v1"
CONTEXTS = (192, 256, 512, 1024, 2048)
UUID = re.compile(r"GPU-[0-9a-fA-F-]{36}\Z")
QUERY = "--query-gpu=uuid,name,memory.total,memory.free,memory.used,utilization.gpu"
SAMPLE_PERIOD = 0.25
SAMPLE_TIMEOUT = 0.5
MAX_GAP = 1.0
APPROVAL = "approved-isolated-oracle-a10-fit"


DRIVER = re.compile(r"[0-9]{2,4}(?:\.[0-9]{1,3}){1,2}\Z", re.ASCII)
PCI_BUS = re.compile(r"[0-9a-f]{8}:[0-9a-f]{2}:[0-9a-f]{2}\.[0-7]\Z", re.ASCII)
DEVICE_UUID = re.compile(r"GPU-[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}\Z", re.ASCII)


def read_host_identity(smi, uuid, *, invoke=subprocess.run):
    """Observe driver and PCI identity without starting CUDA or allocating memory."""
    out = invoke([str(smi), "-i", uuid,
                  "--query-gpu=uuid,name,driver_version,pci.bus_id",
                  "--format=csv,noheader,nounits"],
                 capture_output=True, text=True, timeout=SAMPLE_TIMEOUT, check=True)
    rows = list(csv.reader(out.stdout.splitlines(), skipinitialspace=True))
    if len(rows) != 1 or len(rows[0]) != 4:
        raise ValueError("Tek ve kesin A10 sürücü kimliği alınamadı.")
    rid, name, driver, pci = (x.strip() for x in rows[0])
    identity = dict(gpu_uuid=rid, driver_version=driver, pci_bus_id=pci.lower())
    if rid != uuid or name != "NVIDIA A10" or not valid_host_identity(identity, uuid):
        raise ValueError("NVIDIA A10 veya sürücü kimliği doğrulanamadı.")
    return identity


def valid_host_identity(identity, uuid):
    return (type(identity) is dict and set(identity) == {"gpu_uuid", "driver_version", "pci_bus_id"}
            and all(type(value) is str for value in identity.values())
            and bool(DEVICE_UUID.fullmatch(identity["gpu_uuid"])) and identity["gpu_uuid"] == uuid
            and bool(DRIVER.fullmatch(identity["driver_version"]))
            and bool(PCI_BUS.fullmatch(identity["pci_bus_id"])))


def run_with_unchanged_host(work, *, uuid, deadline, observe=read_host_identity, clock=time.monotonic):
    def identity():
        if deadline - clock() <= SAMPLE_TIMEOUT:
            raise TimeoutError("A10 sürücü doğrulaması için süre doldu.")
        value = observe(Path("/usr/bin/nvidia-smi"), uuid)
        if not valid_host_identity(value, uuid) or clock() >= deadline:
            raise ValueError("A10 sürücü kimliği onay penceresinde doğrulanamadı.")
        return value

    before = identity()
    result = work()
    after = identity()
    if before != after:
        raise ValueError("A10 sürücü veya PCI kimliği benchmark sırasında değişti.")
    return dict(result, gpu_host_identity=before)


def parse_sample(raw, uuid):
    rows = list(csv.reader(raw.splitlines(), skipinitialspace=True))
    if len(rows) != 1 or len(rows[0]) != 6:
        raise ValueError("Tek ve kesin GPU telemetrisi alınamadı.")
    rid, name, total, free, used, util = rows[0]
    if rid != uuid or name.strip() != "NVIDIA A10":
        raise ValueError("Seçilen fiziksel NVIDIA A10 doğrulanamadı.")
    if not all(re.fullmatch(r"[0-9]+", x.strip(), flags=re.ASCII) for x in (total, free, used, util)):
        raise ValueError("GPU sayaçları geçersiz.")
    total, free, used, util = map(int, (total, free, used, util))
    if not (22000 <= total <= 24576 and 0 <= free <= total and 0 <= used <= total and 0 <= util <= 100):
        raise ValueError("GPU sayaçları aralık dışında.")
    return total, free, used, util


def take_sample(smi, uuid):
    out = subprocess.run(
        [str(smi), "-i", uuid, QUERY, "--format=csv,noheader,nounits"],
        capture_output=True, text=True, timeout=SAMPLE_TIMEOUT, check=True
    )
    return parse_sample(out.stdout, uuid)


def budget_seconds(max_cost_cents, hourly_cost_cents, cap_seconds):
    if not (max_cost_cents > 0 and hourly_cost_cents > 0 and 1 <= cap_seconds <= 600):
        raise ValueError("Ücret ve süre sınırları geçersiz.")
    bound = min(Decimal(cap_seconds), Decimal(max_cost_cents) * 3600 / Decimal(hourly_cost_cents))
    # Keep one full second for forced cleanup before the selected compute window.
    if bound < 2:
        raise ValueError("Bütçe güvenli süreç kapanışı için yetersiz.")
    return float(bound - 1)


def stop_group(proc):
    try:
        # The guard launches in a private session; never touches a different worker.
        os.killpg(proc.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    proc.wait(timeout=1)


def guard(argv, *, smi, uuid, seconds, sampler=take_sample, spawn=subprocess.Popen, clock=time.monotonic, delay=time.sleep):
    start = clock()
    last = start
    minimum = math.inf
    peak = 0
    utils = []
    proc = None
    outcome = "blocked_before_fit"
    child_status = None
    try:
        while True:
            if clock() - start + SAMPLE_TIMEOUT >= seconds:
                raise TimeoutError("A10 fit süre/bütçe penceresi doldu.")
            _, free, used, util = sampler(smi, uuid)
            now = clock()
            if now - last > MAX_GAP:
                raise TimeoutError("GPU örnekleme aralığı güvenli sınırı aştı.")
            last = now
            minimum = min(minimum, free)
            peak = max(peak, used)
            utils.append(util)
            if free < MIB_FLOOR:
                raise ValueError("512 MiB boş VRAM sınırı aşıldı.")
            if proc is None:
                env = dict(os.environ, CUDA_VISIBLE_DEVICES=uuid)
                proc = spawn(argv, env=env, start_new_session=True)
                outcome = "interrupted_fit"
            else:
                child_status = proc.poll()
                if child_status is not None:
                    outcome = "fit_passed" if child_status == 0 else "fit_failed"
                    break
            delay(SAMPLE_PERIOD)
    except (OSError, ValueError, TimeoutError, subprocess.SubprocessError, KeyboardInterrupt) as e:
        error = str(e)
    else:
        error = None
    finally:
        if proc is not None and (outcome != "fit_passed" or proc.poll() is None):
            stop_group(proc)
    return dict(schema=1,status=outcome,error=error,child_exit=child_status,
                elapsed_seconds=round(clock()-start,6),sample_count=len(utils),
                min_free_mib=None if not utils else minimum,peak_device_memory_used_mib=peak if utils else None,
                gpu_utilization_sample_mean_pct=sum(utils)/len(utils) if utils else None,
                billed_cost_usd=None,checkpoint_resume_verified=False,
                scope="single CUDA fit only; sampled metrics, declared compute window is not a real invoice cap")


def verify_fit(raw, context, micro):
    """Classify only the exact machine-readable trainer receipt, not exit code alone."""
    if len(raw) > 32768:
        raise ValueError("CUDA ölçüm çıktısı sınırı aşıldı.")
    obj=json.loads(raw)
    if type(obj) is not dict or any(obj.get(k)!=v for k,v in {
        "status":"cuda_4b_one_step_fit_not_training_accepted", "optimizer_steps":1,
        "revision":REVISION, "training_profile":PROFILE, "synthetic_sequence_tokens":context,
        "micro_batch_size":micro, "non_padding_tokens":context*micro,
        "precision":"fp16", "scope":"one_optimizer_step_no_owner_data_no_published_adapter"
    }.items()):
        raise ValueError("CUDA ölçümü istenen profile bağlanamadı.")
    elapsed=obj.get("elapsed_seconds")
    allocated,reserved=(obj.get(k) for k in ("peak_cuda_allocated_bytes","peak_cuda_reserved_bytes"))
    if (type(elapsed) not in (int,float) or not math.isfinite(elapsed) or elapsed<=0
        or type(allocated) is not int or type(reserved) is not int or not 0<allocated<=reserved):
        raise ValueError("Geçerli CUDA süre/bellek ölçümü bulunmadı.")
    return {"context":context,"micro_batch_size":micro,"non_padding_tokens":context*micro,
            "fit_elapsed_seconds_including_load":elapsed,
            "peak_torch_allocated_bytes":allocated,"peak_torch_reserved_bytes":reserved}


def choose_micro_batch(records):
    """Select a 512-token capacity candidate only from comparable pinned fit receipts."""
    if not records:
        raise ValueError("Karşılaştırılabilir A10 sığma kaydı yok.")
    identity={(x.get("gpu_uuid"),x.get("trainer_sha256"),x.get("revision")) for x in records}
    if (len(identity)!=1 or not records[0].get("gpu_uuid") or not records[0].get("trainer_sha256")
        or records[0].get("revision")!=REVISION):
        raise ValueError("A10 GPU, trainer veya revision aynı değil.")
    sizes={}
    for x in records:
        size=x.get("requested_micro_batch_size")
        if type(size) is not int or size not in range(1,5) or size in sizes or x.get("requested_context")!=512:
            raise ValueError("A10 mikro parti ölçümleri karşılaştırılamaz.")
        fit=x.get("fit") or {}
        samples=x.get("sample_count")
        free=x.get("min_free_mib")
        sizes[size]=(x.get("status")=="fit_passed" and fit.get("micro_batch_size")==size and
                     fit.get("context")==512 and fit.get("non_padding_tokens")==512*size and
                     type(samples) is int and samples>=2 and type(free) is int and free>=MIB_FLOOR)
    selected=0
    for size in range(1,5):
        if not sizes.get(size): break
        selected=size
    if not selected:
        raise ValueError("512 token için fiziksel alt sınırı geçen mikro parti yok.")
    return {"schema":1,"context":512,"micro_batch_size":selected,"purpose":"fit_only",
            "throughput_ranked":False,"training_authorized":False}

def selection(argv):
    p=argparse.ArgumentParser(description="Salt okunur 512-token A10 mikro parti seçimi.")
    p.add_argument("--receipt", action="append", nargs=2, metavar=("PATH","SHA256"), required=True)
    a=p.parse_args(argv)
    try:
        if not 1<=len(a.receipt)<=4:
            raise ValueError("1–4 fiziksel sığma kaydı gerekli.")
        receipts=[]
        for filename,pin in a.receipt:
            path=Path(filename)
            fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
            with os.fdopen(fd,"rb") as stream:
                raw=stream.read(32769)
            if len(raw)>32768 or hashlib.sha256(raw).hexdigest()!=pin:
                raise ValueError("Ölçüm kaydı SHA-256 ile eşleşmiyor.")
            receipts.append(json.loads(raw))
        result=choose_micro_batch(receipts)
    except (OSError,ValueError,TypeError,AttributeError) as exc:
        p.error(str(exc))
    print(json.dumps(result,ensure_ascii=False))
    return 0


def main():
    if len(sys.argv)>1 and sys.argv[1]=="select-micro-batch":
        return selection(sys.argv[2:])
    p=argparse.ArgumentParser(description=__doc__,allow_abbrev=False)
    p.add_argument("--gpu-uuid",required=True)
    p.add_argument("--base",required=True,type=Path)
    p.add_argument("--trainer-sha256",required=True)
    p.add_argument("--max-length",required=True,type=int,choices=CONTEXTS)
    p.add_argument("--fit-micro-batch-size",type=int,choices=(1,2,3,4),default=1)
    p.add_argument("--gpu-lease-dir",required=True,type=Path)
    p.add_argument("--max-cost-cents",required=True,type=int)
    p.add_argument("--hourly-cost-cents",required=True,type=int)
    p.add_argument("--max-seconds",required=True,type=int)
    p.add_argument("--approval",required=True,choices=(APPROVAL,))
    p.add_argument("--report",required=True,type=Path)
    a=p.parse_args()
    if a.fit_micro_batch_size!=1 and a.max_length!=512:
        p.error("Mikro parti 2–4 denemesi yalnız 512 token içindir.")
    if not UUID.fullmatch(a.gpu_uuid):
        p.error("Fiziksel GPU UUID geçersiz.")
    if not sys.platform.startswith("linux") or os.geteuid()==0 or "microsoft" in Path("/proc/sys/kernel/osrelease").read_text().lower():
        p.error("Yalnız ayrı ve yetkisiz Linux benchmark işçisi kabul edilir; WSL/Windows değil.")
    here=Path(__file__).resolve().parent
    trainer=here/"train_local.py"
    raw=trainer.read_bytes()
    if trainer.is_symlink() or hashlib.sha256(raw).hexdigest()!=a.trainer_sha256 or PROFILE.encode() not in raw or b"--training-profile" not in raw:
        p.error("Sabit deterministik CUDA giriş noktası doğrulanamadı.")
    if not a.base.is_dir() or a.base.is_symlink() or a.base.resolve()!=a.base or a.base.name!=REVISION:
        p.error("Sabit model dizini doğrulanamadı.")
    seconds=budget_seconds(a.max_cost_cents,a.hourly_cost_cents,a.max_seconds)
    # Reserve report destination without overwriting pre-existing evidence or following symlinks.
    fd=os.open(a.report,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,"w",encoding="utf-8") as output:
        cmd=[sys.executable,"-B",str(trainer),"cuda-fit","--base",str(a.base),"--revision",REVISION,"--training-profile",PROFILE,
             "--max-length",str(a.max_length),"--fit-micro-batch-size",str(a.fit_micro_batch_size),
             "--gpu-lease-dir",str(a.gpu_lease_dir)]
        previous=signal.getsignal(signal.SIGTERM)
        def cancel(_signum,_frame): raise KeyboardInterrupt("İşçi iptal edildi.")
        signal.signal(signal.SIGTERM,cancel)
        try:
            with tempfile.TemporaryFile(mode="w+b") as result:
                def start(argv, **kwargs):
                    return subprocess.Popen(argv, stdout=result, **kwargs)
                receipt=guard(cmd,smi=Path("/usr/bin/nvidia-smi"),uuid=a.gpu_uuid,seconds=seconds,spawn=start)
                if receipt["status"]=="fit_passed":
                    result.seek(0)
                    try:
                        receipt["fit"]=verify_fit(result.read(32769),a.max_length,a.fit_micro_batch_size)
                    except (ValueError,TypeError):
                        receipt["status"]="fit_failed"
                        receipt["error"]="CUDA başarı çıktısı doğrulanmadı."
        finally:
            signal.signal(signal.SIGTERM,previous)
        receipt.update(gpu_uuid=a.gpu_uuid,trainer_sha256=a.trainer_sha256,revision=REVISION,
                       requested_context=a.max_length,requested_micro_batch_size=a.fit_micro_batch_size)
        json.dump(receipt,output,ensure_ascii=False,allow_nan=False);output.write("\n");output.flush();os.fsync(output.fileno())
    print(json.dumps(receipt,ensure_ascii=False))
    return 0 if receipt["status"]=="fit_passed" else 2


if __name__=="__main__":
    raise SystemExit(main())
