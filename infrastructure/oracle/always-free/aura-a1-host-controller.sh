#!/usr/bin/env bash
# Explicitly Owner-operated. No disk format, OCI API, privilege escalation, package installation or deployment on invocation without an action.
set -euo pipefail
umask 077
export PATH=/usr/bin:/bin
profile=$(dirname -- "$(realpath -- "${BASH_SOURCE[0]}")")
data=/var/lib/aura
service=aura-paired.service
die() { printf '%s\n' "$1" >&2; exit 2; }
platform() {
  [[ $(uname -m) == aarch64 ]] || die 'Yalnız ARM64 A1 sunucusu desteklenir.'
  [[ $(grep -Ec '^ID=ubuntu$' /etc/os-release) == 1 && $(grep -Ec '^VERSION_ID="24.04"$' /etc/os-release) == 1 ]] || die 'Ubuntu 24.04 gerekli.'
}
device_proof() {
  uuid=$1
  [[ $uuid =~ ^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$ ]] || die 'Beklenen mevcut dosya sistemi UUID değeri geçersiz.'
  device=$(realpath -e /dev/oracleoci/oraclevdb) || die 'Beklenen Oracle AURA veri aygıtı bulunamadı.'
  [[ -b $device && $(realpath -e -- "/dev/disk/by-uuid/$uuid") == "$device" ]] || die 'UUID ile Oracle veri aygıtı eşleşmedi; bölüm değil doğrudan mevcut aygıt gerekir.'
  [[ $(lsblk -dnro UUID -- "$device") == "$uuid" ]] || die 'Aygıt üzerinde UUID doğrulanamadı.'
  fstype=$(lsblk -dnro FSTYPE -- "$device")
  case "$fstype" in ext4|xfs) ;; *) die 'Yalnız mevcut ext4 veya XFS; hiçbir biçimlendirme yapılmaz.' ;; esac
}
mounted() {
  [[ $(findmnt -rn --mountpoint "$data" -o MAJ:MIN) == "$(lsblk -dnro MAJ:MIN -- "$device")" ]] &&
    [[ $(findmnt -rn --mountpoint "$data" -o UUID) == "$uuid" ]]
}
runtime() {
  (( EUID != 0 )) || die 'Bu adımı yönetici olmayan özel AURA servis hesabından çalıştır.'
  [[ -x ${AURA_PYTHON:-} && -f $profile/oci_a1_install_pair.py ]] || die 'Doğrulanmış araç dizini ve AURA_PYTHON gerekli.'
  [[ ${AURA_RELEASE_PREFIX:-} == /var/lib/aura/* && ! ${AURA_RELEASE_PREFIX:-} =~ (^|/)\.\.?(/|$) ]] || die 'AURA_RELEASE_PREFIX kalıcı disk altında olmalı.'
  [[ $(realpath -m -- "$AURA_RELEASE_PREFIX") == "$AURA_RELEASE_PREFIX" ]] || die 'Sürüm dizini bağlantı olmamalı.'
  user_units="$HOME/.config/systemd/user"
  [[ -d $user_units && $(stat -c '%u:%a' -- "$user_units") == "$EUID:700" &&      $(realpath -e -- "$user_units") == "$user_units" ]] || die '700 kipli özel systemd user dizini gerekli.'
}
pair() { "$AURA_PYTHON" -IB "$profile/oci_a1_install_pair.py" "$@"; }
private_pg() {
  pg_isready -qh 127.0.0.1 -p 5432 -t 3 || { printf '%s\n' 'Yerel PostgreSQL hazır değil.' >&2; return 2; }
  ss -H -ltn 'sport = :5432' | awk 'BEGIN{n=0} {n++; if($4!="127.0.0.1:5432" && $4!="[::1]:5432") exit 2} END{if(!n) exit 2}' ||
    { printf '%s\n' 'PostgreSQL 5432 yalnız loopback dinlemeli.' >&2; return 2; }
}
cmd=${1:-}; shift || true
case "$cmd" in preflight|mount|postgres-start|install|start|health|rollback) ;; *) die 'Kullanım: aura-a1-host-controller.sh preflight|mount|postgres-start|install|start|health|rollback VERİ-DİSKİ-UUID [argümanlar]';; esac
[[ $# -ge 1 ]] || die 'Owner onaylı mevcut disk UUID değeri gerekli.'
platform
device_proof "$1"; shift
if [[ $cmd == mount ]]; then
  [[ $# == 1 && $1 == --owner-approve-mount ]] && (( EUID == 0 )) || die 'Kalıcı mount birimi için açık Owner onayı ve yönetici hesabı gerekli.'
  [[ -d $data && $(realpath -e -- "$data") == "$data" ]] || die 'Var olan normal mount dizini gerekli.'
  mountpoint -q -- "$data" && die 'Mount noktası zaten bağlı; preflight kullan.'
  [[ -z $(find "$data" -mindepth 1 -maxdepth 1 -print -quit) ]] || die 'Mount dizini boş değil.'
  [[ -z $(lsblk -dnro MOUNTPOINTS -- "$device") ]] || die 'Aygıt başka yerde bağlı.'
  conf=/etc/systemd/system/var-lib-aura.mount
  [[ ! -e $conf && ! -L $conf ]] || die 'Mevcut mount birimine dokunulmadı.'
  [[ $(systemctl show -p LoadState --value var-lib-aura.mount) == not-found ]] || die 'Mevcut veya fstab tarafından üretilen mount birimine dokunulmadı.'
  work=$(mktemp /etc/systemd/system/.aura-mount.XXXXXXXX)
  trap 'rm -f -- "$work"' EXIT
  printf '[Unit]\nDescription=AURA data filesystem\n[Mount]\nWhat=/dev/disk/by-uuid/%s\nWhere=%s\nType=%s\nOptions=nodev,nosuid\n[Install]\nWantedBy=local-fs.target\n' "$uuid" "$data" "$fstype" >"$work"
  chmod 0644 "$work"
  ln -T -- "$work" "$conf"
  if ! systemctl daemon-reload || ! systemctl enable --now var-lib-aura.mount || ! mounted; then
    die 'Mount doğrulanamadı. Otomatik veri silme veya birimi kaldırma yapılmadı; Owner birimi incelemeli.'
  fi
  printf '%s\n' 'Doğrulanan kalıcı dosya sistemi bağlandı.'
  exit
fi
mounted || die 'Beklenen kalıcı aygıt doğru UUID ile bağlı değil.'
case "$cmd" in
  preflight) [[ $# == 0 ]] || die 'Fazladan argüman.'; private_pg || die 'Yerel PostgreSQL hazır değil veya loopback dışında dinliyor.'; printf '%s\n' 'ARM64, kalıcı disk ve localhost PostgreSQL hazır.' ;;
  postgres-start)
    [[ $# == 2 && $1 == --owner-approve-postgres-start && $2 =~ ^[a-f0-9]{64}$ ]] && (( EUID == 0 )) ||
      die 'Kullanım: postgres-start UUID --owner-approve-postgres-start GUVENILIR_UNIT_SHA256'
    # Never discover and start a generic distribution PostgreSQL service.
    pgunit=aura-postgresql.service
    cfg=/etc/systemd/system/$pgunit
    [[ -f $cfg && ! -L $cfg && $(stat -c '%u:%a' -- "$cfg") == 0:644 ]] || die 'Ayrı, root sahipli AURA PostgreSQL birimi gerekli.'
    proof=$(sha256sum -- "$cfg")
    [[ ${proof%% *} == "$2" ]] || die 'PostgreSQL birim özeti eşleşmedi.'
    systemctl daemon-reload
    [[ $(systemctl show -p FragmentPath --value "$pgunit") == "$cfg" && -z $(systemctl show -p DropInPaths --value "$pgunit") ]] ||
      die 'PostgreSQL biriminde doğrulanmamış override.'
    [[ $(systemctl show -p User --value "$pgunit") == aura-postgres ]] || die 'PostgreSQL ayrı aura-postgres hesabıyla çalışmalı.'
    if systemctl is-active --quiet "$pgunit"; then
      private_pg || die 'Çalışan PostgreSQL birimi loopback sınamasını geçmedi.'
      exit
    fi
    systemctl start "$pgunit"
    if ! private_pg; then
      systemctl stop "$pgunit"
      die 'PostgreSQL güvenlik doğrulaması başarısız; başlatılan özel servis durduruldu.'
    fi
    ;;
  install)
    runtime
    [[ $# == 4 && $1 == --owner-approve-install ]] || die 'Kullanım: install UUID --owner-approve-install PAKET COMMIT INDEX_SHA256'
    pair install --prefix "$AURA_RELEASE_PREFIX" --directory "$2" --commit "$3" --index-sha256 "$4"
    ;;
  start)
    runtime; private_pg || die 'Yerel PostgreSQL hazır değil veya loopback dışında dinliyor.'
    [[ $# == 2 && $1 == --owner-approve-start && $2 =~ ^[a-f0-9]{64}$ ]] || die 'Kullanım: start UUID --owner-approve-start GUVENILIR_UNIT_SHA256'
    unit="$user_units/$service"
    [[ -f $unit && ! -L $unit && $(stat -c '%u:%a' -- "$unit") == "$EUID:600" ]] || die 'Mevcut stage-unit çıktısını resmi hedefe yerleştir.'
    proof=$(sha256sum -- "$unit")
    [[ ${proof%% *} == "$2" ]] || die 'Unit özeti eşleşmedi.'
    grep -Fxq -- "ExecStartPre=/usr/bin/findmnt --noheadings --mountpoint /var/lib/aura --source UUID=$uuid" "$unit" ||
      die 'Birim her başlatmada disk UUID değerini denetleyen ExecStartPre satırını içermeli.'
    systemctl --user daemon-reload
    [[ $(systemctl --user show -p FragmentPath --value "$service") == "$unit" && -z $(systemctl --user show -p DropInPaths --value "$service") ]] ||
      die 'Yüklenen birim veya override güvenilir dosyayla eşleşmiyor.'
    systemctl --user start "$service"
    systemctl --user is-active --quiet "$service"
    ;;
  health)
    runtime; private_pg || die 'Yerel PostgreSQL hazır değil veya loopback dışında dinliyor.'
    [[ $# == 0 ]] || die 'Fazladan argüman.'
    systemctl --user is-active --quiet "$service"
    pair status --prefix "$AURA_RELEASE_PREFIX"
    curl --noproxy '*' --fail --silent --show-error --max-time 8 http://127.0.0.1:8000/api/health/live >/dev/null
    curl --noproxy '*' --fail --silent --show-error --max-time 8 http://127.0.0.1:8000/api/health/ready >/dev/null
    printf '%s\n' 'Servis ve Core loopback sağlık uçları hazır; cihaz/model kalite kabulü ayrı.'
    ;;
  rollback)
    runtime; private_pg || die 'Yerel PostgreSQL hazır değil veya loopback dışında dinliyor.'
    [[ $# == 3 && $1 == --owner-approve-rollback ]] || die 'Kullanım: rollback UUID --owner-approve-rollback AKTIF_INDEX_SHA ONCEKI_INDEX_SHA'
    [[ $2 =~ ^[a-f0-9]{64}$ && $3 =~ ^[a-f0-9]{64}$ ]] || die 'Sürüm özetleri geçersiz.'
    pair rollback --prefix "$AURA_RELEASE_PREFIX" --expect-active "$2" --expect-previous "$3"
    systemctl --user stop "$service"
    printf '%s\n' 'Önceki sürüm seçildi, servis durdu. Önceki sürüme ait birimi yeniden üretip doğrulayarak başlat.'
    ;;
esac
