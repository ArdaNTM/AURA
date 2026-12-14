#!/usr/bin/env bash
# Copy ciphertext only to an existing private local directory. No uploader.
set -euo pipefail
umask 077
export PATH=/usr/bin:/bin
die() { printf '%s\n' "$1" >&2; exit 2; }
[[ $# == 3 && $1 =~ ^[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}$ && $2 =~ ^[a-f0-9]{64}$ ]] ||
  die 'Kullanım: aura-a1-pg-export.sh YEDEK-ADI GÜVENİLEN-SHA256 ÖZEL-YEREL-DİZİN'
(( EUID != 0 )) || die 'Root olarak çalıştırma.'
mountpoint -q /var/lib/aura || die 'Kalıcı veri diski bağlı değil.'
vault=/var/lib/aura/backup-pg
[[ -d $vault && $(realpath -- "$vault") == "$vault" && $(stat -c '%u:%a' -- "$vault") == "$EUID:700" ]] ||
  die 'Kaynak yedek dizini çağıranın 0700 dizini olmalı.'
archive="$vault/$1.dump.age"
[[ -f $archive && ! -L $archive && $(stat -c '%u:%a:%h' -- "$archive") == "$EUID:600:1" ]] ||
  die 'Kaynak yedek çağıranın 0600 kipli normal dosyası olmalı.'
dest=$(realpath -e -- "$3") || die 'Hedef dizin bulunamadı.'
[[ -d $dest && $dest == "$3" && $(stat -c '%u:%a' -- "$dest") == "$EUID:700" ]] ||
  die 'Hedef mevcut, mutlak ve bağlantısız 0700 dizin olmalı.'
case $(findmnt -n -o FSTYPE --target "$dest") in
  ext4|xfs|btrfs|tmpfs) ;;
  *) die 'Yalnız yerel dosya sistemi kabul edilir. Ağ hedefi veya bilinmeyen depolama kullanılmaz.' ;;
esac
[[ $dest != "$vault" ]] || die 'Yedek dizini dışa aktarım hedefi olamaz.'
tmp=$(mktemp "$dest/.pg-export.XXXXXXXX")
trap 'rm -f -- "$tmp"' EXIT
cat -- "$archive" >"$tmp"
actual=$(sha256sum -- "$tmp")
[[ ${actual%% *} == "$2" ]] || die 'Yedek SHA-256 değeri eşleşmedi; dışa aktarılmadı.'
IFS= read -r -n 21 header <"$tmp" || die 'Şifreli arşiv başlığı okunamadı.'
[[ $header == age-encryption.org/v1 ]] || die 'age arşiv başlığı bulunamadı.'
sync -- "$tmp"
ln -T -- "$tmp" "$dest/$1.dump.age" || die 'Hedef dolu; üzerine yazılmadı.'
sync -- "$dest"
printf 'sha256=%s bytes=%s\n' "$2" "$(stat -c '%s' -- "$tmp")"
