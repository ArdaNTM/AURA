#!/usr/bin/env bash
# Run only in the disposable, offline CI container with mounted tmpfs paths.
set -euo pipefail
umask 077
export PATH="/usr/local/bin:/usr/lib/postgresql/16/bin:/usr/bin:/bin"
(( EUID != 0 ))
mountpoint -q /var/lib/aura
mountpoint -q /var/run/postgresql
[[ $(findmnt -n -o FSTYPE --mountpoint /var/lib/aura) == tmpfs ]]
[[ $(findmnt -n -o FSTYPE --mountpoint /var/run/postgresql) == tmpfs ]]
[[ $(findmnt -n -o FSTYPE --mountpoint /tmp) == tmpfs ]]
tmp=$(mktemp -d)
trap 'pg_ctl -D "$tmp/db" -m immediate stop >/dev/null 2>&1 || true; rm -rf -- "$tmp"' EXIT
export PGHOST=/var/run/postgresql PGPORT=5432
initdb -D "$tmp/db" -U postgres --auth-local=peer --auth-host=reject >/dev/null
pg_ctl -D "$tmp/db" -l "$tmp/log" -w start -o "-c listen_addresses='' -c unix_socket_directories=/var/run/postgresql" >/dev/null
install -d -m 0700 /var/lib/aura/backup-pg
script=/test/aura-a1-pg-vault.sh
age-keygen -o "$tmp/identity" >/dev/null 2>&1
age-keygen -o "$tmp/other" >/dev/null 2>&1
recipient=$(age-keygen -y "$tmp/identity")

createdb aura_fixture
psql -X -v ON_ERROR_STOP=1 -d aura_fixture >/dev/null <<'SQL'
CREATE TABLE public.clips (id int PRIMARY KEY, title text NOT NULL);
INSERT INTO public.clips VALUES (1, 'Türkçe çalışma'), (2, 'Saklanan veri');
SQL
result=$(bash "$script" backup aura_fixture fixture "$recipient")
sha=${result%% *}
archive=/var/lib/aura/backup-pg/fixture.dump.age
[[ $(stat -c '%a' "$archive") == 600 ]]
[[ $sha == "$(sha256sum "$archive" | cut -d' ' -f1)" ]]
[[ "$(head -n1 "$archive")" == 'age-encryption.org/v1' ]]
! grep -aq 'Saklanan veri' "$archive"

reject() {
  local rc=0
  "$@" >"$tmp/rejection" 2>&1 || rc=$?
  [[ $rc == 2 ]] || { cat "$tmp/rejection" >&2; return 1; }
}
db_missing() {
  [[ $(psql -XAt -d postgres -v ON_ERROR_STOP=1 -c "SELECT count(*) FROM pg_database WHERE datname='$1'") == 0 ]]
}
install -d -m 0700 "$tmp/export"
exporter=/test/aura-a1-pg-export.sh
reject bash "$exporter" fixture "$(printf '%064d' 0)" "$tmp/export"
[[ ! -e "$tmp/export/fixture.dump.age" ]]
bash "$exporter" fixture "$sha" "$tmp/export"
cmp "$archive" "$tmp/export/fixture.dump.age"
reject bash "$exporter" fixture "$sha" "$tmp/export"
reject bash "$script" backup aura_fixture fixture "$recipient"
[[ "$sha" == "$(sha256sum "$archive" | cut -d' ' -f1)" ]]
reject bash "$script" backup aura_missing no_publication "$recipient"
[[ ! -e /var/lib/aura/backup-pg/no_publication.dump.age ]]
reject bash "$script" rehearse aura_restore_wrongsha fixture "$tmp/identity" "$(printf '%064d' 0)"
db_missing aura_restore_wrongsha
reject bash "$script" rehearse aura_restore_wrongkey fixture "$tmp/other" "$sha"
db_missing aura_restore_wrongkey
cp "$archive" /var/lib/aura/backup-pg/truncated.dump.age
truncate -s -8 /var/lib/aura/backup-pg/truncated.dump.age
bad=$(sha256sum /var/lib/aura/backup-pg/truncated.dump.age | cut -d' ' -f1)
reject bash "$script" rehearse aura_restore_truncated truncated "$tmp/identity" "$bad"
db_missing aura_restore_truncated
reject bash "$script" rehearse aura_fixture fixture "$tmp/identity" "$sha"
bash "$script" rehearse aura_restore_fixture fixture "$tmp/identity" "$sha"
read_rows() { psql -XAt -v ON_ERROR_STOP=1 -d "$1" -c 'SELECT id,title FROM public.clips ORDER BY id'; }
[[ "$(read_rows aura_fixture)" == $'1|Türkçe çalışma\n2|Saklanan veri' ]]
[[ "$(read_rows aura_restore_fixture)" == "$(read_rows aura_fixture)" ]]
reject bash "$script" rehearse aura_restore_fixture fixture "$tmp/identity" "$sha"
[[ "$(read_rows aura_restore_fixture)" == "$(read_rows aura_fixture)" ]]
printf '%s\n' 'Gerçek PostgreSQL ve age kabulü: yedek, Türkçe veri, prova, tekrar, yanlış özet/anahtar ve kesik şifreli arşiv kontrolleri geçti.'
