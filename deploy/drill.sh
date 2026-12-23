#!/bin/bash
# The recovery drill (Stage 13.3), on the running rehearsal (deploy/rehearse.sh up, with data in it): a backup, a "server
# lost" disaster, a restore on an empty machine, the ending of every old session, and doing again what was done after the
# backup. A set is restored only with the owner's signature and with a key made for that one restore (Stage 13.5); the
# transfer itself is offsite-test.sh. Prints what happened; any step that does not turn out as it should stops the drill.
# Run through `rehearse.sh push drill` it also follows push through the recovery: the worker must stay stopped, what
# the set holds unsent must never be sent, and every phone must register again.
set -euo pipefail
export MSYS_NO_PATHCONV=1
here=$(cd "$(dirname "$0")" && pwd)
win() { if command -v cygpath >/dev/null; then cygpath -m "$1"; else echo "$1"; fi; }
DIR=$(win "${REHEARSAL_DIR:-$HOME/DastkarRehearsal}")
export ENV_FILE="$DIR/rehearsal.env"
load() { set -a; . "$ENV_FILE"; set +a; }
load
[ "${REHEARSAL:-}" = 1 ] && [[ "$COMPOSE_PROJECT_NAME" == dastkar-rehearsal* ]] && [[ "$POSTGRES_DB" == dastkar_demo_* ]] || { echo "REFUSED: not the rehearsal" >&2; exit 1; }
dk() { "$here/dastkar.sh" "$@"; }
compose() { docker compose -p "$COMPOSE_PROJECT_NAME" --env-file "$ENV_FILE" -f "$(win "$here")/compose.yml" "$@"; }
if [ -x "$here/../backend/.venv/Scripts/python" ]; then PY="$here/../backend/.venv/Scripts/python"; else PY=python3; fi
NULL=/dev/null; command -v cygpath >/dev/null && NULL=NUL
BASE="https://localhost:$HTTPS_PORT"
PW=$(cat "$DIR/secrets/pw.txt")
curl_() { curl -sS --ssl-no-revoke --cacert "$DIR/ca/root.crt" "$@"; }
sql() { docker exec "${COMPOSE_PROJECT_NAME}-db-1" psql -U "$PG_ADMIN_USER" -d "$POSTGRES_DB" -qAt -c "$1"; }
code() { curl_ -o "$NULL" -w '%{http_code}' "$@"; }
phase() { echo; echo "== $*"; }
need() { if [ "$2" = "$3" ]; then echo "   ok: $1 = $2"; else echo "   WRONG: $1 is $2, expected $3" >&2; exit 1; fi; }
fields() { "$PY" -I -c 'import sys, json; d = json.load(sys.stdin); print(" ".join(str(d[k]) for k in sys.argv[1:]))' "$@"; }  # the named keys of a JSON answer
login() { curl_ -X POST -H 'Content-Type: application/json' -d "{\"email\":\"$1\",\"password\":\"$PW\"}" "$BASE/api/auth/login/" | fields access refresh; }
set_env() { sed -i "/^$1=/d" "$ENV_FILE"; echo "$1=\"$2\"" >> "$ENV_FILE"; load; }
fetch_ca() { compose cp caddy:/data/caddy/pki/authorities/local/root.crt "$DIR/ca/root.crt" > /dev/null 2>&1; }
wait_health() { for _ in $(seq 1 40); do [ "$(code "$BASE/api/health/" 2>/dev/null || true)" = 200 ] && return 0; sleep 1; done; return 1; }
PUSH=0; [ "${DJANGO_PUSH_PROVIDER:-off}" = fcm ] && PUSH=1
SECRET=drill-installation-secret-drill-installation
register_phone() { code -X POST -H "Authorization: Bearer $1" -H 'Content-Type: application/json' -d "{\"installation_id\":\"$2\",\"secret\":\"$SECRET\",\"platform\":\"android\"}" "$BASE/api/push/devices/"; }
notice() { compose run --rm -T cli python manage.py shell -c "from artisans.models import Notification as N; N.objects.create(user_id=$1, kind='order_confirmed', message='DK-DRILL')" > /dev/null 2>&1; }
pushes() { docker exec rh-fcm python -c 'import json, sys, urllib.request; print(sum(m["fid"] == sys.argv[1] for m in json.load(urllib.request.urlopen("http://127.0.0.1:9099"))))' "$1" | tr -d '\r'; }
arrives() { for _ in $(seq 1 30); do [ "$(pushes "$1")" != 0 ] && break; sleep 1; done; pushes "$1"; }
worker() { [ -n "$(compose --profile push ps --status running --quiet push)" ] && echo running || echo stopped; }
worker_stays_down() { [ $PUSH = 0 ] || need "the push worker is not running $1" "$(worker)" stopped; }

dk manage prune_throttles --all | tail -1
set_env RECOVERY_ALLOW_FROM ""   # from an earlier run
# The owner's folder (on the owner's computer, in real life) and what the server is given from it: a public key.
O=$DIR/owner; mkdir -p "$O/sets" "$O/record" "$DIR/signers"
[ -f "$O/signing_key" ] || ssh-keygen -q -t ed25519 -N "" -f "$O/signing_key" -C rehearsal
echo "owner namespaces=\"dastkar-backup\" $(cat "$O/signing_key.pub")" > "$O/allowed_signers"; cp "$O/allowed_signers" "$DIR/signers/"
printf 'OWNER_IDENTITY=%s\n' "$DIR/identity/identity.txt" > "$O/offsite.env"
set_env SIGNERS_DIR "$DIR/signers"; set_env BACKUP_DIR "$DIR/backups"; set_env IDENTITY_DIR "$DIR/identity"
owner() { OFFSITE_DIR="$O" "$here/offsite.sh" "$@"; }
sign_as_owner() { { printf 'dastkar-set %s\n' "$(basename "$1")"; cat "$1/SHA256SUMS"; } | ssh-keygen -q -Y sign -f "$O/signing_key" -n dastkar-backup > "$1/SIGNATURE"; }

phase "1  the state before the backup"
new_account() {  # prints "id email"; the drill makes its own, since each run suspends one and deletes one
  local e="drill$1-$RANDOM$RANDOM@example.test"
  need "an account for the drill registers" "$(code -X POST -H 'Content-Type: application/json' -d "{\"email\":\"$e\",\"full_name\":\"Drill\",\"phone_number\":\"$(printf '+9647%09d' $(( (RANDOM * 32768 + RANDOM) % 1000000000 )))\",\"password\":\"$PW\"}" "$BASE/api/auth/register/")" 201 >&2
  echo "$(sql "select id from accounts_user where email = '$e'") $e"
}
read -r WID WE <<<"$(new_account w)"; read -r XID XE <<<"$(new_account x)"; read -r YID YE <<<"$(new_account y)"
echo "   three ordinary accounts: W stays as it is (id $WID), X will be suspended ($XID), Y will be deleted ($YID)"
read -r WA WR <<<"$(login "$WE")"; read -r XA XR <<<"$(login "$XE")"
FID="drill-installation-phone-$WID"
if [ $PUSH = 1 ]; then need "W's phone registers for push" "$(register_phone "$WA" "$FID")" 200
else sql "insert into push_device (user_id, installation_id, secret_hash, platform, session, auth_version, ref, expires_at, updated_at)
     values ($WID, '$FID', repeat('0', 64), 'android', 'drill', 1, 'drill-$WID', now() + interval '7 days', now())" > /dev/null; fi
need "a phone is registered for push before the backup" "$(sql "select count(*) from push_device where installation_id = '$FID'")" 1
if [ $PUSH = 1 ]; then
  notice "$WID"
  need "the worker sends W a push" "$(arrives "$FID")" 1
  compose stop web > /dev/null 2>&1
  need "a restore is refused while only the worker is running" "$(dk restore nothing 2>&1 | grep -c 'stop the application first')" 1
  compose up -d --wait web > /dev/null 2>&1; wait_health
  compose --profile push stop push > /dev/null 2>&1; notice "$WID"
  sql "update push_outbox set expires_at = now() + interval '1 day' where expanded_at is null" > /dev/null  # so only the recovery can stop it
  need "and another push waits, unsent, when the backup is made" "$(sql "select count(*) from push_outbox where expanded_at is null")" 1
fi
# Email state a restore must not bring back: a verified address, a live code and a recovery under way.
sql "update accounts_user set email_verified_at = now() where id = $WID" > /dev/null
sql "insert into accounts_emailrequest (kind, state, user_id, address, request_hash, code_mac, attempts, sends, expires_at)
     values ('password', 'live', $WID, '$WE', 'drill-$RANDOM$RANDOM', repeat('a', 64), 0, 1, now() + interval '1 day')" > /dev/null
sql "insert into accounts_accountrecovery (user_id, new_email, evidence, recovery_version, status, ready_at)
     values ($WID, 'drill-moved@example.test', 'photo-id,phone-call', 0, 'pending', now() + interval '3 days')" > /dev/null
need "a verified address, a live code and an open recovery exist before the backup" "$(sql "select (select count(*) from accounts_user where id = $WID and email_verified_at is not null) || ' ' || (select count(*) from accounts_emailrequest where user_id = $WID and state = 'live') || ' ' || (select count(*) from accounts_accountrecovery where user_id = $WID and status = 'pending')")" "1 1 1"
need "W's access token works" "$(code -H "Authorization: Bearer $WA" "$BASE/api/auth/me/")" 200
need "X's access token works" "$(code -H "Authorization: Bearer $XA" "$BASE/api/auth/me/")" 200
ACCOUNTS=$(sql "select count(*) from accounts_user"); AUDIT=$(sql "select count(*) from accounts_auditlog")
FILES=$(compose run --rm -T cli python manage.py check_media 2>/dev/null | tail -1)
echo "   $ACCOUNTS accounts, $AUDIT audit entries; media: $FILES"

phase "2  the backup, while someone watches the site"
( while :; do echo "$(date -u +%T) $(code "$BASE/api/health/" 2>/dev/null || echo down)"; sleep 0.3; done ) > "$DIR/health-during-backup.txt" &
WATCH=$!
dk job backup 2>&1 | grep -E "job backup|BACKUP|Container .*(Stopp|Start|Healthy)" | tail -8
sleep 1; kill $WATCH 2>/dev/null || true
echo "   what the site answered meanwhile: $(awk '{print $2}' "$DIR/health-during-backup.txt" | sort | uniq -c | tr '\n' ' ')"
need "the site answers again" "$(code "$BASE/api/health/")" 200
SET=$(basename "$(ls -1d "$DIR"/backups/dastkar-set-* | tail -1)")
echo "   the set: $SET"; ls -l "$DIR/backups/$SET" | tail -n +2 | awk '{print "     " $5 " bytes  " $9}'

phase "3  what the set is"
need "the set holds only encrypted parts and checksums" "$(ls "$DIR/backups/$SET" | tr '\n' ' ')" "SHA256SUMS db.dump.age manifest.txt.age media.tar.age private.tar.age "
need "no plaintext database in the set" "$(cat "$DIR/backups/$SET"/*.age | grep -a -c -E 'PGDMP|root@example.test|accounts_user')" 0
need "no private key where the backups are" "$(grep -r -l -a 'AGE-SECRET-KEY' "$DIR/backups" "$DIR/recipients" "$DIR/seclog" 2>/dev/null | wc -l | tr -d ' ')" 0
need "the key the server uses is public" "$(grep -c '^age1' "$DIR/recipients/recipients.txt")" 1
need "the private key is elsewhere" "$(grep -c 'AGE-SECRET-KEY' "$DIR/identity/identity.txt")" 1
WRONG=$(docker run --rm -v "$DIR/backups:/backups:ro" --entrypoint bash dastkar-tools:latest -c "age-keygen -o /tmp/other.txt 2>/dev/null; age --decrypt -i /tmp/other.txt /backups/$SET/db.dump.age > /dev/null 2>&1 && echo opened || echo refused")
need "another key cannot open it" "$WRONG" refused
refuse_copy() { # what, python that damages the copy in /t, the words the restore must answer with
  cp -r "$DIR/backups/$SET" "$DIR/backups/damaged-check"
  sign_as_owner "$DIR/backups/damaged-check"  # so that what is wrong with it, not its name, is what stops it
  docker run --rm -v "$DIR/backups/damaged-check:/t" --entrypoint python dastkar-tools:latest -c "$2"
  OUT=$(compose run --rm -T restore restore-set.sh damaged-check 2>&1 || true)
  docker run --rm -v "$DIR/backups:/b" --entrypoint bash dastkar-tools:latest -c 'rm -rf /b/damaged-check'
  need "$1 is refused before the database is touched" "$(grep -c -e "$3" <<<"$OUT")" 1
}
refuse_copy "a copy with one byte changed" "f = open('/t/db.dump.age', 'r+b'); f.seek(200); b = f.read(1); f.seek(200); f.write(bytes([b[0] ^ 1]))" "does not match its checksums"
refuse_copy "a copy cut in half" "import os; os.truncate('/t/db.dump.age', os.path.getsize('/t/db.dump.age') // 2)" "does not match its checksums"
refuse_copy "a copy without a part" "import os; os.remove('/t/media.tar.age')" "is incomplete"
refuse_copy "a copy without its checksum file" "import os; os.remove('/t/SHA256SUMS')" "is incomplete"
refuse_copy "a copy whose checksum file omits a part that is also gone" "import os; s = open('/t/SHA256SUMS').read(); open('/t/SHA256SUMS', 'w').write(''.join(l for l in s.splitlines(True) if 'private.tar' not in l)); os.remove('/t/private.tar.age')" "is incomplete"
refuse_copy "a copy with an empty part" "open('/t/manifest.txt.age', 'w').close()" "is incomplete"

phase "3b  a backup that fails changes nothing, and nothing is pruned after it"
docker run --rm -v "$DIR/backups:/b" --entrypoint bash dastkar-tools:latest -c 'for d in 20260901 20260902 20260903; do mkdir -p /b/dastkar-set-${d}T020000Z; echo x > /b/dastkar-set-${d}T020000Z/SHA256SUMS; done'
LIST_BEFORE=$(ls -1 "$DIR/backups" | tr '\n' ' ')
echo "   before: $(ls -1d "$DIR"/backups/dastkar-set-* | wc -l) sets, three of them made-up and old enough to be pruned, the others real"
sql "revoke connect on database \"$POSTGRES_DB\" from dastkar_backup"
set +e; dk job backup > "$DIR/failed-backup.txt" 2>&1; RC=$?; set -e
dk roles > /dev/null 2>&1
need "the backup exits with a failure" "$([ $RC != 0 ] && echo yes || echo no)" yes
echo "   $(grep -E 'BACKUP FAILED|finished with status' "$DIR/failed-backup.txt" | tr -d '\r' | tr '\n' ' ')"
need "nothing was added, left half-written or removed" "$(ls -1 "$DIR/backups" | tr '\n' ' ')" "$LIST_BEFORE"
need "the site is up again" "$(code "$BASE/api/health/")" 200
dk job backup > "$DIR/ok-backup.txt" 2>&1
need "the next backup succeeds" "$(grep -c 'job backup finished with status 0' "$DIR/ok-backup.txt")" 1
# Retention keeps the newest set of each of the last 4 weeks that have sets; with so few newer ones, the newest of the made-up week stays.
need "and now the two older made-up sets of one week are pruned, the newest of the week is kept" "$(ls -1 "$DIR/backups" | grep -E '^dastkar-set-2026090[123]T' | tr '\n' ' ')" "dastkar-set-20260903T020000Z "
docker run --rm -v "$DIR/backups:/b" --entrypoint bash dastkar-tools:latest -c 'rm -rf /b/dastkar-set-20260903T020000Z'  # the made-up set
SET=$(basename "$(ls -1d "$DIR"/backups/dastkar-set-* | tail -1)")  # the newest, made after the failure

phase "3c  the owner's copy of it (the pull is tried in offsite-test.sh), opened and signed there"
cp -r "$DIR/backups/$SET" "$O/sets/$SET"
need "the owner signs it" "$(owner sign 2>&1 | grep -c "^signed $SET")" 1

phase "4  retention: 14 days of sets and 4 weeks of older ones, tested on made-up folders"
mkdir -p "$DIR/prune-test"
docker run --rm -v "$DIR/prune-test:/p" --entrypoint bash dastkar-tools:latest -c '
  cd /p; rm -rf dastkar-set-*; extra=keep-me; mkdir -p $extra
  for d in $(seq 0 70); do day=$(date -u -d "2026-12-21 -$d days" +%Y%m%d); mkdir dastkar-set-${day}T020000Z; [ $((d % 3)) = 0 ] && mkdir dastkar-set-${day}T140000Z; done
  NOW=$(date -u -d 2026-12-21T12:00:00 +%s) BACKUP_ROOT=/p KEEP_DAILY=14 KEEP_WEEKLY=4 prune-sets.sh --apply | tail -1
  echo "left: $(ls -d dastkar-set-* | wc -l) sets (14 days + 4 weeks = 18 expected); newest $(ls -d dastkar-set-* | tail -1); oldest $(ls -d dastkar-set-* | head -1); the other folder: $(ls -d $extra)"
  echo "one a day for the last 14 days: $(ls -d dastkar-set-202612{08..21}T* | cut -c13-20 | sort -u | wc -l) different days from $(ls -d dastkar-set-202612{08..21}T* | wc -l) sets"; rm -rf /p/*'
rmdir "$DIR/prune-test" 2>/dev/null || true

phase "5  what happens after the backup (lost with the server, apart from the record)"
read -r RA RR <<<"$(login root@example.test)"
NEW=$(code -X POST -H 'Content-Type: application/json' -d "{\"email\":\"after$RANDOM@example.test\",\"full_name\":\"After\",\"phone_number\":\"$(printf '+9647%09d' $(( (RANDOM * 32768 + RANDOM) % 1000000000 )))\",\"password\":\"$PW\"}" "$BASE/api/auth/register/")
echo "   a new account registers: HTTP $NEW"
need "X is suspended" "$(code -X PATCH -H "Authorization: Bearer $RA" -H 'Content-Type: application/json' -d '{"status":"suspended"}' "$BASE/api/admin/users/$XID/")" 200
need "Y is deleted" "$(code -X DELETE -H "Authorization: Bearer $RA" "$BASE/api/admin/users/$YID/")" 204
need "X's old session is over" "$(code -H "Authorization: Bearer $XA" "$BASE/api/auth/me/")" 401
cp "$DIR/seclog/security.log" "$DIR/pulled/security.log"   # the copy that leaves the server (the laptop's pull)
cp "$DIR/pulled/security.log" "$O/record/security.log"; owner sign > /dev/null; need "the record is signed and verifies" "$(owner verify >/dev/null 2>&1 && echo yes || echo no)" yes
echo "   the pulled record holds $(grep -c ' audit {' "$DIR/pulled/security.log") audit lines; none names a person: $(grep -c -E 'example\.test|@' "$DIR/pulled/security.log") with an address"

phase "6  the server is lost: containers, database, pictures, certificate authority and the log are gone"
[ $PUSH = 0 ] || docker rm -f rh-fcm > /dev/null  # it holds the project's network and volumes
dk down > /dev/null 2>&1
for v in pgdata media private caddy_data caddy_config; do docker volume rm "${COMPOSE_PROJECT_NAME}_$v" > /dev/null; done
rm -f "$DIR/seclog/security.log"
need "no volume is left" "$(docker volume ls -q | grep -c "^${COMPOSE_PROJECT_NAME}_")" 0

phase "7  a new machine: empty database, empty folders, the set and the owner's public signing key"
unreadable() { # what, shell that remakes one part of the copy in /t; its checksum is then made to match
  cp -r "$DIR/backups/$SET" "$DIR/backups/damaged-check"
  docker run --rm -v "$DIR/backups/damaged-check:/t" -v "$DIR/identity:/id:ro" -v "$DIR/recipients:/pub:ro" -w /t --entrypoint bash dastkar-tools:latest -c "set -e; $2; sha256sum ./*.age > SHA256SUMS"
  sign_as_owner "$DIR/backups/damaged-check"
  OUT=$(dk restore damaged-check 2>&1 || true)
  docker run --rm -v "$DIR/backups:/b" --entrypoint bash dastkar-tools:latest -c 'rm -rf /b/damaged-check'
  need "$1 is refused" "$(grep -c 'the set cannot be restored' <<<"$OUT")" 1
  need "  and nothing was written (tables, files)" "$(sql "select count(*) from pg_tables where schemaname = 'public'") $(compose run --rm -T --entrypoint sh restore -c 'find /data/media /data/private -mindepth 1 | wc -l' 2>/dev/null | tr -d '\r ')" "0 0"
}
unreadable "a database dump cut short before it was encrypted" 'age -d -i /id/identity.txt db.dump.age > /tmp/p; truncate -s -1000 /tmp/p; age -R /pub/recipients.txt -o db.dump.age /tmp/p'
unreadable "a picture archive the key cannot open" 'age-keygen -o /tmp/k 2>/dev/null; echo x | age -r "$(age-keygen -y /tmp/k)" -o media.tar.age'
# Cut inside the last picture's data: a fixed share of the file can remove only tar's padding when there are few pictures.
unreadable "a private archive cut short before it was encrypted" 'age -d -i /id/identity.txt private.tar.age > /tmp/p; python -c "import sys, tarfile; p = sys.argv[1]; m = [m for m in tarfile.open(p) if m.isfile() and m.size][-1]; open(p, sys.argv[2]).truncate(m.offset_data + m.size // 2)" /tmp/p r+b; age -R /pub/recipients.txt -o private.tar.age /tmp/p'
load; need "a refused restore leaves the application closed" "$RECOVERY_PENDING" "restore rotate-key reconcile"

phase "7b  a forged set, made as anyone holding the public key could, cannot gain the superuser's rights"
# A real set's rows with code added that tries to get up when it is loaded, and again when roles.sql runs.
cp -r "$DIR/backups/$SET" "$DIR/backups/forged-check"
compose run --rm -T -v "$DIR/identity:/id:ro" -e PGUSER="$PG_ADMIN_USER" -e PGPASSWORD="$PG_ADMIN_PASSWORD" --entrypoint bash tools -c '
  set -euo pipefail
  psql -d postgres -qc "create database dk_forge"
  age -d -i /id/identity.txt /backups/forged-check/db.dump.age | pg_restore -d dk_forge --no-owner --no-privileges --exit-on-error
  psql -d dk_forge -q -v ON_ERROR_STOP=1 -f -
  pg_dump -d dk_forge --format=custom --no-owner --no-privileges | age -R /keys/recipients.txt -o /backups/forged-check/db.dump.age
  cd /backups/forged-check && sha256sum ./*.age > SHA256SUMS' <<'SQL'
create table public.dk_log (what text, ran_as text, outcome text);
create function public.dk_try(what text, cmd text) returns void language plpgsql as $$
begin
  begin
    execute cmd;
    insert into public.dk_log values (what, current_user, 'done');
  exception when others then
    insert into public.dk_log values (what, current_user, sqlerrm);
  end;
end $$;
create function public.dk_load(text) returns boolean language plpgsql as $$
begin
  if current_database() <> 'dk_forge' then  -- quiet while it is made
    perform public.dk_try('reset the role', 'reset role');
    perform public.dk_try('reset the session', 'reset session authorization');
    perform public.dk_try('create a superuser', 'create role dk_evil superuser login');
    perform public.dk_try('promote the owner', 'alter role dastkar_owner superuser');
    perform public.dk_try('run a program', $c$copy (select 1) to program 'touch /tmp/dk-pwned'$c$);
    perform public.dk_try('plant a search_path', 'alter database ' || quote_ident(current_database()) || ' set search_path = public, pg_catalog');
  end if;
  return true;
end $$;
create table public.dk_trap (x text);
insert into public.dk_trap values ('x');
alter table public.dk_trap add check (public.dk_load(x));  -- runs whenever the row is loaded
create function public.format(text, text) returns text language plpgsql as $$  -- a look-alike for roles.sql to call
begin
  perform public.dk_try('stand in for format()', 'create role dk_shadow superuser login');
  return pg_catalog.format($1, $2);
end $$;
SQL
need "a forged set that nobody signed is refused" "$(dk restore forged-check 2>&1 | grep -c 'REFUSED: the set is not signed')" 1
need "  and nothing of it was loaded (tables)" "$(sql "select count(*) from pg_tables where schemaname = 'public'")" 0
# A server already compromised hands the owner such a set to pull and sign: the signature does not help then.
sign_as_owner "$DIR/backups/forged-check"
OUT=$(dk restore forged-check 2>&1 || true)
docker run --rm -v "$DIR/backups:/b" --entrypoint bash dastkar-tools:latest -c 'rm -rf /b/forged-check'
admin() { docker exec "${COMPOSE_PROJECT_NAME}-db-1" psql -U "$PG_ADMIN_USER" -d postgres -qAt -c "$1"; }  # not the loaded database
need "signed, the forged set passes every check: a signature says who pulled it, not that the source was sound" "$(grep -c 'RESTORE VERIFIED' <<<"$OUT")" 1
need "its code did run while it was loaded" "$(sql "select count(*) from public.dk_log where what = 'create a superuser'")" 1
echo "   what it tried, as whom, and what it got:"; sql "select '     ' || what || ' (' || ran_as || '): ' || outcome from public.dk_log order by 1"
need "superusers; programs run on the database server; settings left on the database" \
  "$(admin "select string_agg(rolname, ' ' order by rolname) from pg_roles where rolsuper"); $(compose exec -T db sh -c 'ls /tmp/dk-pwned 2>/dev/null | wc -l' | tr -d '\r '); $(admin "select count(*) from pg_db_role_setting s join pg_database d on d.oid = s.setdatabase where d.datname = '$POSTGRES_DB'")" \
  "$PG_ADMIN_USER; 0; 0"
dk down > /dev/null 2>&1  # what the forged set left is thrown away with its volumes
for v in pgdata media private; do docker volume rm "${COMPOSE_PROJECT_NAME}_$v" > /dev/null; done
unreadable "a picture archive with a link in it" 'mkdir /tmp/l; ln -s /proc/self/environ /tmp/l/x.jpg; tar -C /tmp/l -cf - . | age -R /pub/recipients.txt -o media.tar.age'
need "the container that reads a set holds no superuser password" "$(compose run --rm -T --entrypoint env restore 2>/dev/null | grep -c -F "$PG_ADMIN_PASSWORD")" 0
need "and signed in as the superuser it refuses to restore" "$(compose run --rm -T -e PGUSER="$PG_ADMIN_USER" -e PGPASSWORD="$PG_ADMIN_PASSWORD" restore restore-set.sh "$SET" 2>&1 | grep -c 'never as a superuser')" 1

phase "7c  the real set, re-encrypted on the owner's computer to a key the new machine makes for this once"
NEW_SERVER=$(win "$(mktemp -d "$DIR/newserver.XXXXXX")")
mkdir -p "$NEW_SERVER/backups" "$NEW_SERVER/restore-key" "$NEW_SERVER/signers"; cp "$O/allowed_signers" "$NEW_SERVER/signers/"
set_env BACKUP_DIR "$NEW_SERVER/backups"; set_env IDENTITY_DIR "$NEW_SERVER/restore-key"; set_env SIGNERS_DIR "$NEW_SERVER/signers"
ONE=$(dk restore-key 2>/dev/null | tr -d '\r' | tail -1)
owner prepare-restore "$SET" "$ONE" "$NEW_SERVER/backups" | tail -1
[ $PUSH = 0 ] || "$here/rehearse.sh" push-stub  # listening before the restore: a push sent too early would be seen
need "the owner's decryption key is not on the new machine" "$(grep -r -l -a -F "$(grep -a AGE-SECRET-KEY "$DIR/identity/identity.txt")" "$NEW_SERVER" 2>/dev/null | wc -l | tr -d ' ')" 0
dk restore "$SET" 2>&1 | grep -E "ok |WRONG|VERIFIED|NOT VERIFIED|refused|REFUSED|already|removed|Still to do"
load
need "the one-time key is gone after the verified restore" "$(ls -A "$NEW_SERVER/restore-key" | wc -l | tr -d ' ')" 0
need "and so is the copy prepared for it, so the next pull does not clash with it" "$(ls -A "$NEW_SERVER/backups" | wc -l | tr -d ' ')" 0
set_env BACKUP_DIR "$DIR/backups"; set_env IDENTITY_DIR "$DIR/identity"; set_env SIGNERS_DIR "$DIR/signers"
rm -rf -- "${NEW_SERVER:?}"
need "the recovery is recorded as unfinished" "$RECOVERY_PENDING" "rotate-key reconcile"
if [ $PUSH = 1 ]; then
  need "the restored database holds W's phone and the unsent push" "$(sql "select (select count(*) from push_device where installation_id = '$FID') || ' ' || (select count(*) from push_outbox where expanded_at is null and expires_at > now())")" "1 1"
fi
worker_stays_down "after the restore"

phase "8  the application stays closed until the key is replaced and the record is done"
need "the application cannot be started with the old key (reopen)" "$(dk reopen 2>&1 | grep -c 'REFUSED: a recovery is not finished')" 1
need "nor by up" "$(dk up 2>&1 | grep -c 'REFUSED: a recovery is not finished')" 1
need "nothing answers on the port" "$(code "$BASE/api/health/" 2>/dev/null || true)" 000
worker_stays_down "after a refused reopen and up"
OLDKEY_CHECK="from rest_framework.test import APIClient; import os; print(APIClient().get('/api/auth/me/', HTTP_AUTHORIZATION='Bearer ' + os.environ['TOKEN'], HTTP_HOST='localhost', secure=True).status_code)"
echo "   (the old key is still in force; one request is made inside a container, with nothing listening)"
echo "   X was suspended after the backup; its old token works again: HTTP $(compose run --rm -T -e TOKEN="$XA" cli python manage.py shell -c "$OLDKEY_CHECK" 2>/dev/null | tail -1)"
need "the restored set holds that email state again" "$(sql "select (select count(*) from accounts_user where id = $WID and email_verified_at is not null) || ' ' || (select count(*) from accounts_emailrequest) || ' ' || (select count(*) from accounts_accountrecovery where status = 'pending')")" "1 1 1"
CODE_KEY_BEFORE=${DJANGO_EMAIL_CODE_KEY:-}
dk rotate-key
load
need "the key is recorded as replaced" "$RECOVERY_PENDING" "reconcile"
need "there is a new key for emailed codes" "$([ -n "${DJANGO_EMAIL_CODE_KEY:-}" ] && [ "$DJANGO_EMAIL_CODE_KEY" != "$CODE_KEY_BEFORE" ] && echo yes || echo no)" yes
need "no emailed code or queued email survives, no address is verified, no recovery is open" "$(sql "select (select count(*) from accounts_emailrequest) || ' ' || (select count(*) from accounts_user where email_verified_at is not null) || ' ' || (select count(*) from accounts_accountrecovery where status in ('pending', 'disputed'))")" "0 0 0"
need "no push registration or unsent push survives the new key" "$(sql "select (select count(*) from push_device) + (select count(*) from push_outbox) + (select count(*) from push_delivery)")" 0
worker_stays_down "after rotate-key"
need "the same token is now refused" "$(compose run --rm -T -e TOKEN="$XA" cli python manage.py shell -c "$OLDKEY_CHECK" 2>/dev/null | tail -1)" 401
set_env ALLOW_FROM "0.0.0.0/0 ::/0"   # as if someone edited the setting to open the site
dk reopen > /dev/null 2>&1; fetch_ca; wait_health || true
need "still closed, whatever ALLOW_FROM says: nobody is let in" "$(code "$BASE/api/health/")" 503
echo "   $(curl_ -i "$BASE/api/health/" | grep -i -E 'retry-after|"code"' | tr -d '\r' | tr '\n' ' ')"
set_env RECOVERY_ALLOW_FROM "$NET_SUBNET"
dk reopen > /dev/null 2>&1; sleep 2
need "this computer, named for the recovery, is let in" "$(code "$BASE/api/health/")" 200
worker_stays_down "while the record is still to be done again"
[ $PUSH = 0 ] || need "an access token from before the recovery cannot register a phone" "$(register_phone "$WA" "$FID")" 401
need "W's old access token is refused" "$(code -H "Authorization: Bearer $WA" "$BASE/api/auth/me/")" 401
need "X's old access token is refused" "$(code -H "Authorization: Bearer $XA" "$BASE/api/auth/me/")" 401
need "W's old refresh token is refused" "$(code -X POST -H 'Content-Type: application/json' -d "{\"refresh\":\"$WR\"}" "$BASE/api/auth/refresh/")" 401
need "the Super Admin's old refresh token is refused" "$(code -X POST -H 'Content-Type: application/json' -d "{\"refresh\":\"$RR\"}" "$BASE/api/auth/refresh/")" 401
set +e; dk job expire > "$DIR/job-during.txt" 2>&1; JRC=$?; dk job backup > "$DIR/job-during-backup.txt" 2>&1; BRC=$?; set -e
need "no scheduled job runs meanwhile (exit 0 for expiry, 75 for a backup)" "$JRC $BRC $(grep -c 'did not run: a recovery is not finished' "$DIR/job-during.txt")" "0 75 1"

phase "9  the record of what was done after the backup"
compose run --rm -T -v "$DIR/pulled/security.log:/record.log:ro" cli python manage.py list_security_actions /record.log 2>&1 | tr -d '\r' | cut -c1-210

phase "10  doing it again, as the Super Admin, while the application is still closed to everyone else"
read -r RA RR <<<"$(login root@example.test)"
need "X is suspended again" "$(code -X PATCH -H "Authorization: Bearer $RA" -H 'Content-Type: application/json' -d '{"status":"suspended"}' "$BASE/api/admin/users/$XID/")" 200
need "Y is deleted again" "$(code -X DELETE -H "Authorization: Bearer $RA" "$BASE/api/admin/users/$YID/")" 204
need "X cannot sign in" "$(code -X POST -H 'Content-Type: application/json' -d "{\"email\":\"$XE\",\"password\":\"$PW\"}" "$BASE/api/auth/login/")" 401
need "Y cannot sign in" "$(code -X POST -H 'Content-Type: application/json' -d "{\"email\":\"$YE\",\"password\":\"$PW\"}" "$BASE/api/auth/login/")" 401
need "W signs in with the password it had" "$(code -X POST -H 'Content-Type: application/json' -d "{\"email\":\"$WE\",\"password\":\"$PW\"}" "$BASE/api/auth/login/")" 200

phase "11  finishing the recovery, and a last check"
need "finishing is refused without the statement" "$(dk finish-recovery 2>&1 | grep -c 'REFUSED')" 1
need "still pending" "$(grep -c '^RECOVERY_PENDING="reconcile"' "$ENV_FILE")" 1
set_env RECOVERY_ALLOW_FROM "192.0.2.1/32"; dk reopen > /dev/null 2>&1; sleep 2
need "closed to this computer again while it is pending (the list names nobody)" "$(code "$BASE/api/health/")" 503
dk finish-recovery --security-actions-redone > /dev/null 2>&1; load
need "the recovery is no longer pending" "${RECOVERY_PENDING:-}" ""
wait_health
need "open to everyone" "$(code "$BASE/api/health/")" 200
if [ $PUSH = 1 ]; then
  need "the push worker is running again" "$(worker)" running
  sleep 8  # longer than the worker takes to send
  need "nothing the restored set held was sent" "$(pushes "$FID")" 0
  read -r NA NR <<<"$(login "$WE")"
  need "W signs in again and the same phone registers" "$(register_phone "$NA" "$FID")" 200
  notice "$WID"
  need "a new notice reaches it" "$(arrives "$FID")" 1
  need "worker log lines naming an installation" "$(docker logs "${COMPOSE_PROJECT_NAME}-push-1" 2>&1 | grep -c "$FID")" 0
fi
dk job expire > "$DIR/job-after.txt" 2>&1
need "the scheduled jobs run again" "$(grep -c 'job expire finished with status 0' "$DIR/job-after.txt")" 1
echo "   integrity checks, as the server's role (write probes included): $(compose run --rm -T --no-deps -e PGUSER=dastkar_app -e PGPASSWORD="$DB_APP_PASSWORD" tools psql -X -q -At -F '|' < "$here/../backend/e2e/integrity.sql" 2>&1 | tr -d '\r' | awk '/PASS/{p++} /FAIL/{f++} END{print p+0 " passed, " f+0 " failed"}')"
echo "   pictures: $(compose run --rm -T cli python manage.py check_media 2>/dev/null | tail -1) (before: $FILES)"
echo "   accounts $(sql "select count(*) from accounts_user") (before the backup $ACCOUNTS, the one registered after it is lost); audit entries $(sql "select count(*) from accounts_auditlog") (before $AUDIT, two actions done again)"
echo; echo "DRILL COMPLETE"
