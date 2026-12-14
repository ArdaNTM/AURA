"""Opt-in single-device training execution modes; legacy receipts remain unchanged."""
from __future__ import annotations

import hashlib
from importlib.metadata import PackageNotFoundError, version
import json
import re
import time

import dataset_manifest as gate
from packed_collator import ordered_groups
from liger_ce import LIGER_SHA256

STOCK = "qlora-nf4-r8-v1"
BF16_LORA = "lora-bf16-r8-v1"
PACK512 = "pack512-fa2"
FA2_PIN = "2.8.3"
MIN_FREE_BYTES = 512 * 1024**2
EXPERIMENTAL_VERSIONS = {"torch": "2.8.0+cu128", "transformers": "4.57.1",
                         "accelerate": "1.10.1", "peft": "0.17.1", "trl": "0.24.0"}

def need(result, error):
    if not result:
        raise gate.ValidationError(error)

def requested(args):
    layout = getattr(args, "batch_layout", "legacy")
    precision = getattr(args, "training_precision", "auto")
    weights = getattr(args, "training_weights", "nf4")
    micro = getattr(args, "micro_batch_size", 1)
    optimizer = getattr(args, "training_optimizer", "paged-adamw-8bit")
    loss_backend = getattr(args, "training_loss_backend", "torch-ce")
    wheel = getattr(args, "liger_wheel", None)
    need(loss_backend in ("torch-ce","liger-ce") and (wheel is not None)==(loss_backend=="liger-ce"),
         "Liger CE ve sabit wheel yolu birlikte seçilmeli.")
    if (layout, precision, weights, micro, optimizer) == ("legacy", "auto", "nf4", 1, "paged-adamw-8bit"):
        need(loss_backend=="torch-ce","Liger CE için ayrı deneysel eğitim düzeni gerekli.")
        return None
    need(layout in ("bucketed", PACK512) and precision in ("fp16", "bf16") and
         weights in ("nf4", "bf16") and (weights != "bf16" or precision == "bf16") and
         type(micro) is int and 1 <= micro <= 4 and (layout != PACK512 or micro == 1) and
         optimizer in ("paged-adamw-8bit", "adamw-torch", "adamw-torch-fused"),
         "Deneysel profil: açık FP16/BF16, geçerli düzen ve mikro parti gerekli.")
    need(layout != PACK512 or args.max_length == 512, "Paketli FA2 yolu yalnız 512 token profili içindir.")
    execution = {"layout": layout, "weight_dtype": weights, "micro_batch_size": micro,
                 "optimizer": optimizer, "flash_attn_version": FA2_PIN if layout == PACK512 else None}
    if loss_backend=="liger-ce":
        execution["loss_backend"] = loss_backend
        execution["liger_wheel_sha256"] = LIGER_SHA256
    return execution

def plan_packs(rows, max_length):
    return ordered_groups([len(row["input_ids"]) for row in rows], max_length)

def package_identity(execution, rows, max_length):
    out = execution.copy()
    if execution["layout"] == PACK512:
        serialized = [[list(g.indices), g.tokens] for g in plan_packs(rows, max_length)]
        out["pack_sha256"] = hashlib.sha256(json.dumps(serialized, separators=(",", ":")).encode("ascii")).hexdigest()
    else:
        out["pack_sha256"] = None
    return out

def valid_identity(identity):
    execution = identity.get("execution")
    if "execution" not in identity:
        return identity.get("profile") == STOCK and identity.get("precision") in ("fp16", "bf16")
    if type(execution) is not dict or set(execution) - {"loss_backend","liger_wheel_sha256"} != {
        "layout", "weight_dtype", "micro_batch_size", "optimizer", "flash_attn_version", "pack_sha256"
    }:
        return False
    if ("loss_backend" in execution or "liger_wheel_sha256" in execution) and not (
            execution.get("loss_backend")=="liger-ce" and execution.get("liger_wheel_sha256")==LIGER_SHA256):
        return False
    layout, weights, size = (execution[k] for k in ("layout","weight_dtype","micro_batch_size"))
    precision = identity.get("precision")
    if (layout not in ("bucketed", PACK512) or weights not in ("nf4","bf16") or
        identity.get("profile") != (STOCK if weights == "nf4" else BF16_LORA) or
        precision not in ("fp16","bf16") or (weights=="bf16" and precision!="bf16") or
        type(size) is not int or not 1<=size<=4 or
        execution["optimizer"] not in ("paged-adamw-8bit","adamw-torch","adamw-torch-fused")):
        return False
    pin, pkg = execution["pack_sha256"], execution["flash_attn_version"]
    if layout == PACK512:
        return identity.get("max_length")==512 and size==1 and pkg==FA2_PIN and isinstance(pin,str) and bool(re.fullmatch(r"[a-f0-9]{64}",pin))
    return pin is None and pkg is None

def runtime_check(torch, execution, native_bf16, bf16):
    need(not bf16 or native_bf16, "Bu CUDA aygıtında yerel BF16 desteği yok.")
    for pkg, pin in EXPERIMENTAL_VERSIONS.items():
        try:
            actual = version(pkg)
        except PackageNotFoundError:
            actual = None
        need(actual == pin, f"Deneysel eğitim bağımlılığı sabit sürümde değil: {pkg} {pin}.")
    if execution["layout"] == PACK512:
        need(torch.cuda.get_device_capability(0) >= (8,0), "FlashAttention 2 için en az Ampere gerekli.")
        try:
            actual = version("flash-attn")
        except PackageNotFoundError:
            actual = None
        need(actual == FA2_PIN, f"İzole ortamda doğrulanmış FlashAttention {FA2_PIN} gerekli; geri dönüş yapılmadı.")
        try:
            from flash_attn import flash_attn_varlen_func
            need(callable(flash_attn_varlen_func), "FlashAttention 2 varlen sembolü yok.")
        except (ImportError, OSError):
            raise gate.ValidationError("FlashAttention 2 bu CUDA/PyTorch ortamına yüklenemedi.") from None
    check_headroom(torch.cuda)

def check_headroom(cuda):
    free,_ = cuda.mem_get_info(0)
    need(free >= MIN_FREE_BYTES, "GPU boş belleği 512 MiB sınırının altına indi.")

def experimental_trainer_options(opts, execution):
    opts = opts.copy()
    opts.update(per_device_train_batch_size=execution["micro_batch_size"],
                group_by_length=execution["layout"]=="bucketed" and execution["micro_batch_size"]>1,
                optim=execution["optimizer"].replace("-", "_"),
                full_determinism=False, include_num_input_tokens_seen="non_padding",
                average_tokens_across_devices=False, dataloader_num_workers=0)
    return opts

def token_loss(outputs, labels, num_items_in_batch=None):
    """Sum restricted causal CE / total shifted targets for this accumulation window."""
    import torch
    from torch.nn import functional as F
    logits = outputs.logits
    shifted = torch.nn.functional.pad(labels, (0,1), value=-100)[..., 1:].contiguous()
    local = shifted.ne(-100).sum()
    denominator = local if num_items_in_batch is None else num_items_in_batch
    if isinstance(denominator, torch.Tensor):
        denominator=denominator.to(logits.device)
    return F.cross_entropy(logits.float().reshape(-1,logits.shape[-1]), shifted.reshape(-1),
                           ignore_index=-100, reduction="sum") / denominator

def loss_for_execution(execution, wheel):
    if execution.get("loss_backend") != "liger-ce":
        return token_loss
    from liger_ce import causal_token_loss, load_liger_cross_entropy
    fused_sum = load_liger_cross_entropy(wheel)
    def loss(outputs, labels, num_items_in_batch=None):
        return causal_token_loss(outputs.logits, labels, num_items_in_batch=num_items_in_batch,
                                 cross_entropy_sum=fused_sum)
    return loss

def make_trainer_class(Trainer, loss_fn=token_loss):
    class FixedTokenTrainer(Trainer):
        """Close the default per-batch scaling loophole with exact shifted targets."""
        def __init__(self, *args, **kwargs):
            super().__init__(*args, compute_loss_func=loss_fn, **kwargs)
            self.model_accepts_loss_kwargs = False
            self.checkpoint_seconds = 0.
            self.checkpoint_count = 0

        def _save_checkpoint(self, *args, **kwargs):
            began = time.monotonic()
            super()._save_checkpoint(*args, **kwargs)
            self.checkpoint_seconds += time.monotonic()-began
            self.checkpoint_count += 1

        def _get_num_items_in_batch(self, batch_samples, device):
            if not batch_samples:
                return None
            if (self.accelerator.num_processes != 1 or self.args.n_gpu > 1):
                raise gate.ValidationError("Deneysel yol yalnız tek eğitim işleminde desteklenir.")
            return sum(batch["labels"][..., 1:].ne(-100).sum() for batch in batch_samples).to(device)
    return FixedTokenTrainer

def resume_options(identity):
    x=identity.get("execution")
    if not x:
        return []
    opts = ["--batch-layout",x["layout"],"--training-precision",identity["precision"],
            "--training-weights",x["weight_dtype"],"--micro-batch-size",str(x["micro_batch_size"]),
            "--training-optimizer",x["optimizer"]]
    if x.get("loss_backend")=="liger-ce":
        opts.extend(["--training-loss-backend","liger-ce"])
    return opts
