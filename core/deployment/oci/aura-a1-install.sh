#!/usr/bin/env bash
# Stage the locked A1 profile without invoking Git, uv, or the runtime as root.
set -euo pipefail

usage() {
  printf '%s\n' 'Kullanım: aura-a1-install.sh [--check | --install]' \
    'Varsayılan --check: yerel önkoşulları denetler; hiçbir dosyayı değiştirmez.' \
    '--install: servis hesabı, özel ayar dosyası ve systemd birimini kurar; başlatmaz.'
}

fail() { printf '%s\n' "$*" >&2; exit 1; }
[[ $# -le 1 ]] || { usage >&2; exit 2; }
mode=${1:---check}
case "$mode" in
  -h|--help) usage; exit 0 ;;
  --check|--install) ;;
  *) usage >&2; exit 2 ;;
esac
export PATH=/usr/sbin:/usr/bin:/sbin:/bin LC_ALL=C
unset CDPATH ENV BASH_ENV
umask 077

release=/opt/aura/JAS
profile="$release/core/deployment/oci"
config_dir=/etc/aura
config="$config_dir/core-a1.env"
unit=/etc/systemd/system/aura-core-a1.service
service_home=/var/lib/aura-core

[[ $(uname -s):$(uname -m) == Linux:aarch64 ]] ||
  fail 'Bu kurulum yalnızca Linux ARM64 (aarch64) üzerinde çalışır.'
[[ $(readlink -f -- "${BASH_SOURCE[0]}") == "$profile/aura-a1-install.sh" ]] ||
  fail "Betik denetlenmiş sürümün sabit konumundan çalıştırılmalı: $profile"
[[ -d /run/systemd/system ]] || fail 'Çalışan bir systemd gerekli.'
for candidate in /opt /opt/aura "$release" "$release/core" "$release/core/.venv" \
  "$release/core/.venv/bin" "$release/core/deployment" "$profile" \
  "$profile/aura-a1-install.sh" "$profile/aura-core-a1.service" "$profile/core-a1.env.example"; do
  [[ -e "$candidate" && ! -L "$candidate" ]] ||
    fail "Beklenen doğrudan dosya veya dizin eksik: $candidate"
  read -r owner mode_bits < <(stat -c '%u %a' -- "$candidate")
  (( owner == 0 && (8#$mode_bits & 022) == 0 )) ||
    fail "Sürüm dosyası root'a ait olmalı, grup ve diğerleri yazamamalı: $candidate"
done
[[ -x "$release/core/.venv/bin/python" ]] ||
  fail 'Sabit bağımlılık ortamı eksik. README’deki uv sync adımını ayrı kurulum kullanıcısıyla tamamla.'
if [[ -e "$config_dir" || -L "$config_dir" ]]; then
  [[ -d "$config_dir" && ! -L "$config_dir" && $(stat -c '%u:%a' -- "$config_dir") == 0:750 ]] ||
    fail '/etc/aura gerçek bir dizin olmalı: root sahibi, 0750 izinleri.'
fi
[[ ! -e "$config" && ! -L "$config" && ! -e "$unit" && ! -L "$unit" ]] ||
  fail 'Mevcut ayar veya servis korunuyor. Kurulum dosyalarının üzerine yazılmadı.'
if [[ "$mode" == --check ]]; then
  printf '%s\n' 'A1 kurulum önkoşulları geçti; dosya değiştirilmedi ve servis başlatılmadı.'
  exit 0
fi
(( EUID == 0 )) || fail '--install yönetici izni gerektirir.'
[[ ! -e "$service_home" && ! -L "$service_home" ]] || fail 'Mevcut servis durumu bulundu; temiz kurulum durduruldu.'
if ! getent group aura-core >/dev/null; then groupadd --system aura-core; fi
if ! getent passwd aura-core >/dev/null; then
  useradd --system --gid aura-core --home-dir "$service_home" \
    --shell /usr/sbin/nologin aura-core
fi
IFS=: read -r _ _ uid gid _ home shell < <(getent passwd aura-core)
[[ "$uid" =~ ^[0-9]+$ && "$uid" != 0 && "$gid" != 0 &&
   "$gid" == "$(getent group aura-core | cut -d: -f3)" &&
   "$home" == "$service_home" && "$shell" == /usr/sbin/nologin ]] ||
  fail 'Mevcut aura-core hesabı beklenen ayrıcalıksız servis hesabı değil.'
install -d -m 0750 -- "$config_dir"
config_tmp='' unit_tmp='' created_config=0 created_unit=0 installed=0
cleanup() {
  [[ -z "$config_tmp" ]] || rm -f -- "$config_tmp"
  [[ -z "$unit_tmp" ]] || rm -f -- "$unit_tmp"
  if (( installed == 0 )); then
    (( created_unit == 0 )) || rm -f -- "$unit"
    (( created_config == 0 )) || rm -f -- "$config"
  fi
}
trap cleanup EXIT
config_tmp=$(mktemp "$config_dir/.aura-a1-env.XXXXXX")
unit_tmp=$(mktemp /etc/systemd/system/.aura-a1-service.XXXXXX)
cp -- "$profile/core-a1.env.example" "$config_tmp"
token=$(openssl rand -hex 32)
[[ "$token" =~ ^[0-9a-f]{64}$ ]] || fail 'Güvenli erişim anahtarı üretilemedi.'
printf '\nAURA_API_BEARER_TOKEN=%s\n' "$token" >>"$config_tmp"
unset token
install -m 0644 -- "$profile/aura-core-a1.service" "$unit_tmp"
ln -T -- "$config_tmp" "$config"
created_config=1
ln -T -- "$unit_tmp" "$unit"
created_unit=1
systemctl daemon-reload
installed=1
printf '%s\n' 'Servis ve özel ayar dosyası hazır; servis başlatılmadı.' \
  'Model ayarını doğrula, sonra: sudo systemctl enable --now aura-core-a1.service'
