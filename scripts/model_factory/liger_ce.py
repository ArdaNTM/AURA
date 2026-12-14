"""Opt-in Liger cross-entropy kernel only. The Qwen LM head is NOT fused."""
import hashlib
import importlib.metadata
import importlib.util
import io
from email.parser import BytesParser
from pathlib import Path
import platform
import zipfile

LIGER_VERSION = "0.6.4"
LIGER_WHEEL = "liger_kernel-0.6.4-py3-none-any.whl"
LIGER_SHA256 = "77b041f97cca2afaaef3b71f2e4d2978bf12b75c75f1de64ca557acfc4e3dc55"
TORCH_VERSION = "2.8.0+cu128"
TRITON_VERSION = "3.4.0"
CUDA_VERSION = "12.8"
IGNORE_INDEX = -100
INFO = "liger_kernel-0.6.4.dist-info"


def _wheel_archive(wheel_path):
    p = Path(wheel_path)
    if p.name != LIGER_WHEEL or not p.is_file() or p.is_symlink() or p.stat().st_size > 1024**2:
        raise ValueError("Sabit Liger wheel dosyası gerekli.")
    data = p.read_bytes()
    if hashlib.sha256(data).hexdigest() != LIGER_SHA256:
        raise ValueError("Liger wheel SHA-256 eşleşmiyor.")
    return zipfile.ZipFile(io.BytesIO(data))


def verify_liger_wheel(wheel_path):
    """Check publisher-pinned artifact bytes and inspect package metadata."""
    with _wheel_archive(wheel_path) as z:
        meta = BytesParser().parsebytes(z.read(INFO + "/METADATA"))
        wheel = BytesParser().parsebytes(z.read(INFO + "/WHEEL"))
        deps = tuple(meta.get_all("Requires-Dist", []))
        if (meta["Name"] != "liger_kernel" or meta["Version"] != LIGER_VERSION
                or wheel.get_all("Tag") != ["py3-none-any"] or wheel["Root-Is-Purelib"] != "true"
                or not {"torch>=2.1.2", "triton>=2.3.1"}.issubset(deps)):
            raise ValueError("Liger wheel ABI/meta sözleşmesi eşleşmiyor.")
    return {"version": LIGER_VERSION, "wheel": LIGER_WHEEL, "sha256": LIGER_SHA256,
            "tag": "py3-none-any", "torch": TORCH_VERSION, "triton": TRITON_VERSION,
            "cuda": CUDA_VERSION, "scope": "cross-entropy-only"}


def load_liger_cross_entropy(wheel_path):
    """Fail closed before model load. No global patch, optional dependency only."""
    verify_liger_wheel(wheel_path)
    if platform.system() != "Linux" or platform.machine() != "x86_64":
        raise ValueError("Liger CE kabul profili Linux x86_64 gerektiriyor.")
    try:
        dist = importlib.metadata.distribution("liger-kernel")
        versions = (dist.version, importlib.metadata.version("torch"), importlib.metadata.version("triton"))
    except importlib.metadata.PackageNotFoundError as e:
        raise ValueError("Ayrı ortamda sabit Liger, Torch ve Triton paketleri gerekli.") from e
    if versions != (LIGER_VERSION, TORCH_VERSION, TRITON_VERSION):
        raise ValueError("Kurulu Liger/Torch/Triton ABI sürümleri eşleşmiyor.")
    root = Path(dist.locate_file("liger_kernel")).resolve(strict=True)
    spec = importlib.util.find_spec("liger_kernel")
    if (spec is None or spec.origin is None
            or Path(spec.origin).resolve() != root / "__init__.py"
            or "liger_kernel" in __import__("sys").modules):
        raise ValueError("Liger kurulum kaynağı doğrulanamadı; yeni süreç gerekli.")
    with _wheel_archive(wheel_path) as z:
        expected = {name for name in z.namelist() if name.startswith("liger_kernel/") and not name.endswith("/")}
        actual = {"liger_kernel/" + item.relative_to(root).as_posix()
                  for item in root.rglob("*")
                  if item.is_file() and "__pycache__" not in item.relative_to(root).parts}
        if expected != actual:
            raise ValueError("Liger kurulum dosya listesi sabit wheel ile eşleşmiyor.")
        for name in expected:
            item = root / name.removeprefix("liger_kernel/")
            if item.is_symlink() or item.resolve() != item or item.read_bytes() != z.read(name):
                raise ValueError("Liger kurulum içeriği sabit wheel ile eşleşmiyor.")

    import torch
    import triton
    if (str(torch.__version__) != TORCH_VERSION or triton.__version__ != TRITON_VERSION
            or torch.version.cuda != CUDA_VERSION or not torch.cuda.is_available()
            or torch.cuda.device_count() != 1
            or torch.cuda.get_device_capability(0) < (8, 0)):
        raise ValueError("Liger CE için tek Ampere+ CUDA GPU ve sabit ABI gerekli.")
    from liger_kernel.transformers.cross_entropy import LigerCrossEntropyLoss
    return LigerCrossEntropyLoss(ignore_index=IGNORE_INDEX, reduction="sum", return_z_loss=False)


def causal_token_loss(logits, labels, *, num_items_in_batch, cross_entropy_sum):
    """Shift once, then sum this batch and divide by exact supervised GA targets.

    The caller must pass the complete accumulation window count for training,
    not a per-pack count. For single-batch evaluation it may pass that batch's
    count, calculated without its first causal column. No zero-loss fallback.
    """
    import torch
    if (logits.ndim != 3 or labels.ndim != 2 or logits.shape[:2] != labels.shape
            or labels.shape[1] < 2 or labels.dtype != torch.long or not logits.is_floating_point()
            or logits.device != labels.device):
        raise ValueError("Liger CE çıktı ve etiket boyutları geçersiz.")
    count = num_items_in_batch
    if isinstance(count, torch.Tensor) and count.ndim == 0 and count.dtype in {torch.int32, torch.int64}:
        count = int(count.item())
    if type(count) is not int or count < 1:
        raise ValueError("Liger CE için tam birikim penceresi hedef sayısı gerekli.")
    shifted = labels[:, 1:].reshape(-1).contiguous()
    supervised = shifted != IGNORE_INDEX
    # Gate indices before launching the fused kernel (invalid indices must not
    # reach its device-side gathers). A packed sample always has an EOS target.
    row_count = int(supervised.sum().item())
    if (row_count == 0 or row_count > count
            or ((shifted < 0) & supervised).any().item()
            or (shifted >= logits.shape[-1]).any().item()):
        raise ValueError("Liger CE hedef etiketi veya hedef sayısı geçersiz.")
    # Liger 0.6.4 overwrites its kernel input with gradients. A private FP32
    # copy preserves the model's logits and ordinary autograd ownership.
    x = logits[:, :-1, :].to(dtype=torch.float32, copy=True, memory_format=torch.contiguous_format)
    return cross_entropy_sum(x.view(-1, x.shape[-1]), shifted) / count
