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
  model-factory.sh cuda-smoke [--gpu-lease-dir DIZIN] Sahip onaylı ufak gerçek NF4 CUDA adımı
  model-factory.sh cuda-fit [--max-length N]     Sabit 4B model ile tek gerçek CUDA adımı
  model-factory.sh prepare-pretoken-cache ...  CUDA olmadan özel ön token dosyası oluştur
  model-factory.sh snapshot                       Sabit Qwen 4B modelini indir
  model-factory.sh train [train_local seçenekleri] Onaylı Parquet ile eğit/devam et
  model-factory.sh gguf setup-tools --workspace DIZIN Sabit kaynağı ve CPU araçlarını tek adımda hazırla
  model-factory.sh gguf fetch-source --output DIZIN Sabit llama.cpp kaynak kodunu indir
  model-factory.sh gguf [produce_gguf seçenekleri] llama.cpp, birleştirme ve GGUF
  model-factory.sh plan-resume [seçenekler]       Eğitim başlatmadan SHA onaylı devam planı
  model-factory.sh progress --run-dir DIZIN      Aktif/son eğitimin özel ilerleme kaydı
  model-factory.sh evaluate [değerlendirme seçenekleri]
  model-factory.sh release init|register|candidate|show|select|rollback [seçenekler]
  model-factory.sh release serve-selected [seçenekler] Seçili modeli özel loopback adayında çalıştır
  model-factory.sh release infer-selected-gpu [seçenekler] Seçili GGUF ile onaylı tek GPU işi çalıştır
  model-factory.sh release run-selected-cuda-job [seçenekler] Seçili modeli özel geçici CUDA sürecinde çalıştır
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
# Ambient uv options must not redirect installs, choose an extra index, or
# replace the locked dependency profile. Set our supported options below.
for name in "${!UV_@}"; do unset "$name"; done
export XDG_CACHE_HOME="$root/cache" UV_CACHE_DIR="$root/cache/uv" HF_HOME="$root/cache/huggingface" HF_XET_CACHE="$root/cache/huggingface/xet"
export HF_HUB_DISABLE_IMPLICIT_TOKEN=1 HF_HUB_DISABLE_TELEMETRY=1
export TMPDIR="$root/tmp" PYTHONDONTWRITEBYTECODE=1
export PYTHONNOUSERSITE=1 UV_NO_CONFIG=1
unset PYTHONPATH PYTHONHOME VIRTUAL_ENV
python="$root/.venv/bin/python"
venv="$root/.venv"
pending="$venv/.aura-lock-sha256"
ready="$venv/.aura-ready"
lockfile="$here/train-cu128.lock"

present() { [[ -e "$1" || -L "$1" ]]; }
private_file() { [[ -f "$1" && ! -L "$1" && -O "$1" && $(stat -c '%a:%h' -- "$1") == '600:1' ]]; }
lock_digest() { sha256sum -- "$1" | cut -d ' ' -f 1; }

install_locked() {
  local sum scratch done_file dir
  # The private directory inode is the lock, so it remains stable across
  # interruptions and can never be replaced by a leftover PID/lock file.
  [[ $(stat -c '%a' -- "$root") == 700 ]] ||
    fail 'Model Factory kökü 0700 kipli olmalı.'
  exec 9<"$root"
  flock -n 9 || fail 'Başka bir Model Factory kurulumu sürüyor.'
  # Sync the very same bytes used for the identity, even if the source
  # checkout changes while dependencies are being downloaded.
  [[ $(readlink -m "$root/tmp") == "$root/tmp" && $(stat -c '%a' -- "$root/tmp") == 700 ]] ||
    fail 'Model Factory geçici dizini 0700 kipli olmalı.'
  lock_snapshot=$(mktemp --suffix=.txt -- "$root/tmp/.aura-lock.XXXXXXXX")
  trap 'rm -f -- "$lock_snapshot"' EXIT
  cat -- "$lockfile" >"$lock_snapshot"
  sum=$(lock_digest "$lock_snapshot")
  [[ "$sum" =~ ^[0-9a-f]{64}$ ]] || fail 'Bağımlılık kilidinin özeti alınamadı.'

  if ! present "$venv"; then
    # Identify the new directory before publishing it. uv builds the venv
    # in place so Python and package entry points keep their correct paths.
    scratch=$(mktemp -d -- "$root/.aura-venv-init.XXXXXXXX")
    printf '%s\n' "$sum" >"$scratch/.aura-lock-sha256"
    mv -T --no-clobber -- "$scratch" "$venv"
    [[ ! -e "$scratch" ]] || fail 'Ortam hedefi oluştu; hiçbir dosyanın üzerine yazılmadı.'
  fi

  [[ -d "$venv" && ! -L "$venv" && -O "$venv" && $(stat -c '%a' -- "$venv") == 700 ]] &&
    private_file "$pending" ||
    fail 'Mevcut ortam bu kurulum tarafından oluşturulmamış; değiştirilmedi.'
  cmp -s -- "$pending" <(printf '%s\n' "$sum") ||
    fail 'Bağımlılık kilidi değişti; mevcut ortam değiştirilmedi.'
  if present "$ready"; then
    private_file "$ready" && cmp -s -- "$ready" <(printf '%s\n' "$sum") ||
      fail 'Kurulum tamamlanma kaydı doğrulanamadı; ortam değiştirilmedi.'
    printf '%s\n' 'Bu kilit için ortam zaten hazır.'
    return
  fi

  # uv may link bin/python to the pinned interpreter, but must never
  # install scripts or packages through a redirected destination directory.
  for dir in "$venv/bin" "$venv/lib" "$venv/lib/python3.12" "$venv/lib/python3.12/site-packages"; do
    if present "$dir"; then
      [[ -d "$dir" && -O "$dir" && $(readlink -m "$dir") == "$dir" ]] ||
        fail 'Ortamın kurulum yolu yönlendirilmiş; değiştirilmedi.'
    fi
  done
  if present "$venv/pyvenv.cfg"; then
    [[ -f "$venv/pyvenv.cfg" && ! -L "$venv/pyvenv.cfg" && -O "$venv/pyvenv.cfg" ]] ||
      fail 'Mevcut Python ortamı yapılandırması geçersiz.'
  fi
  if [[ ! -x "$python" || ! -f "$venv/pyvenv.cfg" ]]; then
    uv venv --allow-existing --no-python-downloads --python python3.12 "$venv"
  fi
  [[ $(readlink -f "$python") == "$(readlink -f "$(command -v python3.12)")" ]] ||
    fail 'Python ortamı beklenen Python 3.12 çalıştırıcısına bağlı değil.'
  uv pip sync --require-hashes --no-build --torch-backend cu128 \
    --default-index https://pypi.org/simple --python "$python" "$lock_snapshot" ||
    fail 'Bağımlılık kurulumu tamamlanmadı; aynı init komutuyla kaldığın yerden dene.'
  # A dependency-only installation is valid without a GPU; CUDA fit/training
  # remains a separate acceptance. Publish readiness only after imports work.
  "$python" -B -c 'import torch, transformers, peft, trl, bitsandbytes; print("Bağımlılıklar hazır; CUDA erişimi:", torch.cuda.is_available())' ||
    fail 'Bağımlılıklar yüklenemedi; aynı init komutuyla yeniden dene.'
  done_file=$(mktemp -- "$venv/.aura-ready-stage.XXXXXXXX")
  printf '%s\n' "$sum" >"$done_file"
  mv -T --no-clobber -- "$done_file" "$ready"
  [[ ! -e "$done_file" ]] || fail 'Kurulum kaydı oluştu; üzerine yazılmadı.'
}

# Older releases have no known provenance marker. Do not adopt or modify them
# during init; preserve their existing read/operation behavior.
if [[ "$sub" != init ]] && present "$pending"; then
  private_file "$pending" && private_file "$ready" && cmp -s -- "$pending" "$ready" ||
    fail 'Bağımlılık kurulumu yarım; aynı init komutunu yeniden çalıştır.'
  cmp -s -- "$ready" <(lock_digest "$lockfile") ||
    fail 'Bağımlılık kilidi değişti; bu ortamla eşleşen paketi kullan.'
fi
case "$sub" in
  init)
    install_locked
    ;;
  cuda-smoke)
    exec "$python" -B "$here/train_local.py" cuda-smoke "$@"
    ;;
  snapshot)
    [[ $# == 0 ]] || fail 'Sabit model indirmesi ek seçenek kabul etmez.'
    exec "$python" -B "$here/train_local.py" snapshot --models-dir "$root/models" --revision "$hf_revision"
    ;;
  train|cuda-fit|prepare-pretoken-cache)
    for arg in "$@"; do case "$arg" in --base|--base=*|--revision|--revision=*) fail "Model ve revision bu giriş noktasında sabittir.";; esac; done
    # Scope the default immutable model. Python CLI validates dataset/run pins.
    exec "$python" -B "$here/train_local.py" "$sub" --base "$root/models/$hf_revision" --revision "$hf_revision" "$@"
    ;;
  gguf)
    if [[ ${1:-} == from-run ]]; then
      shift
      for arg in "$@"; do case "$arg" in --b|--b=*|--ba*) fail "Temel model bu giriş noktasında sabittir.";; esac; done
      exec "$python" -B "$here/produce_gguf.py" from-run --base "$root/models/$hf_revision" "$@"
    fi
    exec "$python" -B "$here/produce_gguf.py" "$@"
    ;;
  evaluate)
    exec "$python" -B "$here/run_ollama_evaluation.py" "$@"
    ;;
  plan-resume)
    for arg in "$@"; do case "$arg" in --revision|--revision=*) fail "Revision bu giriş noktasında sabittir.";; esac; done
    exec "$python" -B "$here/train_local.py" plan-resume --revision "$hf_revision" "$@"
    ;;
  progress)
    exec "$python" -B "$here/train_local.py" progress "$@"
    ;;
  release)
    operation=${1:-}
    [[ -n "$operation" ]] || fail 'Sürüm işlemi gerekli: init, register, candidate, show, select, rollback, stage-ollama, select-staged, rollback-staged, serve-selected, infer-selected-gpu veya run-selected-cuda-job.'
    shift
    for arg in "$@"; do case "$arg" in --registry|--registry=*|--reg*) fail 'Kayıt dizini bu giriş noktasında sabittir.';; esac; done
    exec "$python" -B "$here/release_registry.py" "$operation" "$@" --registry "$root/releases"
    ;;
  *) fail 'Bilinmeyen komut; --help kullan.';;
esac
