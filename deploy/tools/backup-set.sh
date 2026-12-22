#!/bin/bash
# One backup set: the database and both media folders, encrypted to the public key in /keys/recipients.txt as they are
# read, so no plaintext copy is ever written. Only the public key is here: a server that holds these backups cannot
# open them. The application must be stopped while this runs (deploy/dastkar.sh does that), so the pictures and the rows
# are of one moment. Needs: PGHOST PGDATABASE PGUSER PGPASSWORD; /data/media and /data/private; /keys; /backups.
set -euo pipefail
umask 027  # the group (10001) may read: the server's read-only account copies the sets
stamp=$(date -u +%Y%m%dT%H%M%SZ)
partial=/backups/.partial-$stamp
final=/backups/dastkar-set-$stamp
trap 'status=$?; [ $status -eq 0 ] || { rm -rf "$partial"; echo "BACKUP FAILED (exit $status); nothing was kept" >&2; }' EXIT
[ -s /keys/recipients.txt ] || { echo "no public key in /keys/recipients.txt" >&2; exit 1; }
mkdir "$partial"

tree() { (cd "$1" && find . -type f -print0 | LC_ALL=C sort -z | xargs -0 -r sha256sum | sha256sum | cut -d' ' -f1); }
count() { find "$1" -type f | wc -l; }
sql() { psql -X -qAt -c "$1"; }

pg_dump --format=custom --no-owner --no-privileges | age -R /keys/recipients.txt -o "$partial/db.dump.age"
tar -C /data/media --create --file - . | age -R /keys/recipients.txt -o "$partial/media.tar.age"
tar -C /data/private --create --file - . | age -R /keys/recipients.txt -o "$partial/private.tar.age"

{
  echo "format=dastkar-backup-set-1"
  echo "created=$stamp"
  echo "database=$PGDATABASE"
  echo "server=$(sql 'show server_version')"
  echo "migrations=$(sql 'select count(*) from django_migrations')"
  echo "last_migration=$(sql "select app || '.' || name from django_migrations order by id desc limit 1")"
  echo "accounts=$(sql 'select count(*) from accounts_user')"
  echo "audit_entries=$(sql 'select count(*) from accounts_auditlog')"
  echo "media_files=$(count /data/media) media_tree=$(tree /data/media)"
  echo "private_files=$(count /data/private) private_tree=$(tree /data/private)"
} | age -R /keys/recipients.txt -o "$partial/manifest.txt.age"

(cd "$partial" && sha256sum ./*.age > SHA256SUMS)
mv "$partial" "$final"
echo "BACKUP OK $(basename "$final") $(du -sk "$final" | cut -f1) KiB"
