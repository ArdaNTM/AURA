#!/usr/bin/env bash
# Owner-operated; never enables a service or provisions a resource.
set -euo pipefail
umask 077
export PATH=/usr/bin:/bin
unset PGHOST PGHOSTADDR PGPORT PGUSER PGDATABASE PGSERVICE PGSERVICEFILE PGOPTIONS PGPASSWORD PGPASSFILE PGSSLMODE PGREQUIREAUTH PGCLIENTENCODING PGCONNECT_TIMEOUT
export PGCONNECT_TIMEOUT=5 PGPASSFILE=/dev/null

die() { printf '%s\n' "$1" >&2; exit 2; }
[[ $# -ge 4 && $# -le 5 ]] || die 'Kullanım: aura-a1-pg-vault.sh backup|rehearse VERITABANI YEDEK-ADI AGE-ALICI-VEYA-KIMLIK [GUVENILIR-SHA256]'
[[ $2 =~ ^[a-z][a-z0-9_]{0,47}$ && $3 =~ ^[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}$ ]] || die 'Veritabanı veya yedek adı geçersiz.'
(( EUID != 0 )) || die 'Root olarak çalıştırma. Yetkilendirilmiş PostgreSQL yerel hesabını kullan.'
mountpoint -q /var/lib/aura || die 'Kalıcı veri diski /var/lib/aura üzerinde bağlı değil.'
vault=/var/lib/aura/backup-pg
[[ -d $vault && $(realpath -- "$vault") == "$vault" ]] || die 'Fiziksel yedek dizini gerekli.'
[[ $(stat -c '%u:%a' -- "$vault") == "$EUID:700" ]] || die 'Yedek dizini çağıranın 0700 dizini olmalı.'
archive="$vault/$3.dump.age"
pg=(--host=/var/run/postgresql --port=5432 --no-password)
case "$1" in
  backup)
    [[ $# == 4 ]] || die 'Backup dört argüman ister.'
    [[ $4 =~ ^age1[023456789acdefghjklmnpqrstuvwxyz]{58}$ ]] || die 'Tek bir age X25519 alıcısı gerekli.'
    temp=$(mktemp "$vault/.backup.XXXXXXXX")
    trap 'rm -f -- "$temp"' EXIT
    if ! pg_dump "${pg[@]}" --format=custom --no-owner --no-acl --dbname="$2" 2>/dev/null |
      age --encrypt --recipient "$4" > "$temp"; then
      die 'Yedekleme başarısız; arşiv yayınlanmadı.'
    fi
    sync -- "$temp"
    ln -T -- "$temp" "$archive" || die 'Yedek adı dolu, üzerine yazılmadı.'
    sync -- "$vault"
    sha256sum -- "$archive"
    ;;
  rehearse)
    [[ $# == 5 && $5 =~ ^[0-9a-f]{64}$ ]] || die 'Prova için bağımsız kaydedilmiş SHA-256 gerekli.'
    [[ $2 =~ ^aura_restore_[a-z0-9_]+$ ]] || die 'Geri yükleme yalnız yeni aura_restore_* prova veritabanına yapılabilir.'
    [[ -f $archive && ! -L $archive && -O $archive ]] || die 'Özel yedek bulunamadı.'
    [[ -f $4 && ! -L $4 && $(stat -c '%u:%a' -- "$4") == "$EUID:600" ]] || die 'age kimliği çağıranın bağlantısız 0600 dosyası olmalı.'
    actual=$(sha256sum -- "$archive")
    [[ ${actual%% *} == "$5" ]] || die 'Yedek özeti eşleşmedi.'
    age --decrypt --identity "$4" "$archive" >/dev/null || die 'Yedek şifre doğrulamasından geçmedi.'
    # Creation is atomic; a pre-existing DB is never restored, dropped or changed.
    createdb "${pg[@]}" --template=template0 "$2" 2>/dev/null || die 'Prova veritabanı oluşturulamadı veya zaten var.'
    if ! age --decrypt --identity "$4" "$archive" |
      pg_restore "${pg[@]}" --single-transaction --exit-on-error --no-owner --no-acl --dbname="$2" 2>/dev/null; then
      die 'Geri yükleme başarısız. Prova veritabanı bırakıldı; canlı veriye dokunulmadı.'
    fi
    printf '%s\n' 'Prova kopyası oluşturuldu; canlıya aktarım yapılmadı.'
    ;;
  *) die 'Yalnız backup ve rehearse desteklenir.' ;;
esac
