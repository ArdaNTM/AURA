#!/usr/bin/env bash
# Explicit owner-side entrypoint. This script never imports/reconfigures WSL.
set -euo pipefail
umask 077
here=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
root=/opt/aura-model-factory
hf_revision=cdbee75f17c01a7cc42f958dc650907174af0554
help() {
  cat <<'HELP'
AURA Model Factory (başka bir WSL dağıtımını değiştirmez)
  model-factory.sh init                           CUDA bağımlılıklarını doğrulayarak kur
  model-factory.sh snapshot                       Sabit Qwen 4B modelini indir
  model-factory.sh train [train_local seçenekleri] Onaylı Parquet ile eğit/devam et
  model-factory.sh gguf [produce_gguf seçenekleri] llama.cpp, birleştirme ve GGUF
  model-factory.sh evaluate [değerlendirme seçenekleri]
İşlem kendiliğinden başlamaz. Windows kurulumu ayrı, açık onay gerektirir.
Ayrıntılar: README.tr.md
HELP
}
sub=${1:-help}
case "$sub" in help|-h|--help) help; exit 0;; esac
shift
fail() { printf '%s\n' "$1" >&2; exit 2; }
# The Windows-side import and readonly probe verify its VHDX and swap on D:.
[[ ${WSL_DISTRO_NAME:-} == AURA-Model-Factory && $(uname -m) == x86_64 ]] ||
  fail 'Yalnız D: üzerinde doğruladığın AURA-Model-Factory x86_64 WSL2 dağıtımında çalıştır.'
grep -qi 'microsoft.*wsl2' /proc/sys/kernel/osrelease || fail 'WSL2 doğrulanamadı.'
[[ $(id -u) != 0 ]] || fail 'Kurulumdan sonra model hattını ayrı, yetkisiz Linux kullanıcısıyla çalıştır.'
[[ $(findmnt -no FSTYPE -T /) == ext4 ]] || fail 'Dağıtımın ext4 kökü doğrulanamadı.'
[[ $(readlink -m "$root") == "$root" && ! -L "$root" ]] ||
  fail 'Model Factory kökü yönlendirilmiş; işlem durduruldu.'
if [[ "$sub" == init ]]; then
  [[ $# == 0 ]] || fail 'init ek seçenek kabul etmez.'
  command -v uv >/dev/null || fail 'Linux uv 0.13.13 ve Python 3.12 gerekli.'
  [[ $(uv --version) == 'uv 0.13.13 '* || $(uv --version) == 'uv 0.13.13' ]] || fail 'Sabit uv 0.13.13 sürümünü kullan.'
  command -v python3.12 >/dev/null || fail 'Python 3.12 kurulu değil.'
  for folder in "$root" "$root/cache" "$root/tmp" "$root/models" "$root/runs"; do
    [[ ! -L "$folder" && $(readlink -m "$folder") == "$folder" ]] ||
      fail 'Model Factory yolunda yönlendirme var.'
    mkdir -p -- "$folder"
    [[ -d "$folder" && -O "$folder" ]] || fail 'Model Factory dizini bu kullanıcıya ait değil.'
  done
fi
[[ -d "$root" && -O "$root" && $(findmnt -no FSTYPE -T "$root") == ext4 ]] || fail 'Önce init çalıştır.'
for folder in "$root/cache" "$root/tmp" "$root/models" "$root/runs" "$root/.venv"; do
  [[ ! -L "$folder" && $(readlink -m "$folder") == "$folder" ]] ||
    fail 'Model Factory çalışma dizini yönlendirilmiş.'
done
export XDG_CACHE_HOME="$root/cache" UV_CACHE_DIR="$root/cache/uv" HF_HOME="$root/cache/huggingface" HF_XET_CACHE="$root/cache/huggingface/xet"
export HF_HUB_DISABLE_IMPLICIT_TOKEN=1 HF_HUB_DISABLE_TELEMETRY=1
export TMPDIR="$root/tmp" PYTHONDONTWRITEBYTECODE=1
export PYTHONNOUSERSITE=1 UV_NO_CONFIG=1
unset PYTHONPATH PYTHONHOME UV_SYSTEM_PYTHON UV_PYTHON_DOWNLOADS VIRTUAL_ENV UV_INDEX UV_INDEX_URL UV_EXTRA_INDEX_URL UV_DEFAULT_INDEX UV_FIND_LINKS
python="$root/.venv/bin/python"
case "$sub" in
  init)
    [[ ! -e "$root/.venv" ]] || fail 'Ortam zaten var; mevcut ortam değiştirilmedi.'
    uv venv --no-python-downloads --python python3.12 "$root/.venv"
    uv pip sync --require-hashes --no-build --torch-backend cu128 \
      --default-index https://pypi.org/simple --python "$python" "$here/train-cu128.lock"
    "$python" -B -c 'import torch, transformers, peft, trl, bitsandbytes; print("Bağımlılıklar hazır; CUDA erişimi:", torch.cuda.is_available())'
    ;;
  snapshot)
    [[ $# == 0 ]] || fail 'Sabit model indirmesi ek seçenek kabul etmez.'
    exec "$python" -B "$here/train_local.py" snapshot --models-dir "$root/models" --revision "$hf_revision"
    ;;
  train)
    for arg in "$@"; do case "$arg" in --base|--base=*|--revision|--revision=*) fail "Model ve revision bu giriş noktasında sabittir.";; esac; done
    # Scope the default immutable model. Python CLI validates dataset/run pins.
    exec "$python" -B "$here/train_local.py" train --base "$root/models/$hf_revision" --revision "$hf_revision" "$@"
    ;;
  gguf)
    exec "$python" -B "$here/produce_gguf.py" "$@"
    ;;
  evaluate)
    exec "$python" -B "$here/run_ollama_evaluation.py" "$@"
    ;;
  *) fail 'Bilinmeyen komut; --help kullan.';;
esac
