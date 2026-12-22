#!/bin/bash
# Restores one backup set into an empty database and two empty media folders, then checks the result against the
# set's own manifest. The private key is mounted for this run only (/identity/identity.txt). Needs: PGHOST PGUSER
# (a superuser) PGPASSWORD, TARGET_DB, the roles of deploy/roles.sql, /data/media, /data/private, /backups.
set -euo pipefail
umask 077
set_dir=/backups/${1:?name of the set}
[ -d "$set_dir" ] || { echo "no such set: $1" >&2; exit 1; }
identity=/identity/identity.txt
target=${TARGET_DB:?}
psql_admin() { PGDATABASE=postgres psql -X -qAt "$@"; }
decrypt() { age --decrypt -i "$identity" "$1"; }

for part in db.dump.age media.tar.age private.tar.age manifest.txt.age; do
  { [ -s "$set_dir/$part" ] && grep -q -F "  ./$part" "$set_dir/SHA256SUMS"; } || { echo "the set is incomplete: $part is missing, empty or not listed" >&2; exit 1; }
done
(cd "$set_dir" && sha256sum --check --quiet SHA256SUMS) || { echo "the set does not match its checksums" >&2; exit 1; }
manifest=$(decrypt "$set_dir/manifest.txt.age")
field() { grep -o "\b$1=[^ ]*" <<<"$manifest" | head -1 | cut -d= -f2; }
[ "$(field format)" = dastkar-backup-set-1 ] || { echo "not a backup set of this format" >&2; exit 1; }

# Every part is read to its end before anything is written: age authenticates a whole stream, pg_restore and tar read a
# whole archive. Nothing is kept. `cat` takes what a reader leaves behind, so age never meets a closed pipe.
check() { decrypt "$set_dir/$1" | { "${@:2}" >/dev/null && cat >/dev/null; } || { echo "the set cannot be restored: $1 does not decrypt or is not readable to its end" >&2; exit 1; }; }
check db.dump.age pg_restore --file=/dev/null
check media.tar.age tar --list --file -
check private.tar.age tar --list --file -

[ -n "$(psql_admin -c "select 1 from pg_roles where rolname = 'dastkar_owner'")" ] || { echo "run deploy/roles.sql first" >&2; exit 1; }
if [ -n "$(psql_admin -c "select 1 from pg_database where datname = '$target'")" ]; then
  tables=$(PGDATABASE=$target psql -X -qAt -c "select count(*) from pg_tables where schemaname = 'public'")
  [ "$tables" = 0 ] || { echo "$target already holds $tables tables: restore only into an empty database" >&2; exit 1; }
else
  psql_admin -c "create database \"$target\" owner dastkar_owner" >/dev/null
fi
for folder in /data/media /data/private; do
  [ -z "$(find "$folder" -mindepth 1 -print -quit)" ] || { echo "$folder is not empty" >&2; exit 1; }
done

decrypt "$set_dir/db.dump.age" | PGDATABASE=$target pg_restore --dbname="$target" --no-owner --no-privileges --role=dastkar_owner --exit-on-error
decrypt "$set_dir/media.tar.age" | tar -C /data/media --extract --no-same-owner --no-overwrite-dir --file -
decrypt "$set_dir/private.tar.age" | tar -C /data/private --extract --no-same-owner --no-overwrite-dir --file -

tree() { (cd "$1" && find . -type f -print0 | LC_ALL=C sort -z | xargs -0 -r sha256sum | sha256sum | cut -d' ' -f1); }
sql() { PGDATABASE=$target psql -X -qAt -c "$1"; }
bad=0
same() { if [ "$2" = "$3" ]; then echo "  ok    $1 = $2"; else echo "  WRONG $1: set says $2, restored $3"; bad=1; fi; }
same migrations "$(field migrations)" "$(sql 'select count(*) from django_migrations')"
same accounts "$(field accounts)" "$(sql 'select count(*) from accounts_user')"
same audit_entries "$(field audit_entries)" "$(sql 'select count(*) from accounts_auditlog')"
same media_tree "$(field media_tree)" "$(tree /data/media)"
same private_tree "$(field private_tree)" "$(tree /data/private)"
[ $bad = 0 ] || { echo "RESTORE NOT VERIFIED: do not open the application" >&2; exit 1; }
echo "RESTORE VERIFIED $1 into $target (made $(field created))"
