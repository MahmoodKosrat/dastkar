#!/bin/bash
# The off-site path (Stage 13.5), on the running rehearsal (deploy/rehearse.sh up). A throwaway SSH server loads the real
# rules (deploy/sshd/dastkar-pull.conf) and serves sets and a record from Linux volumes, so file permissions are real.
# The owner's side is deploy/offsite.sh on this computer, with temporary keys. Removes what it made; writes no database.
set -euo pipefail
export MSYS_NO_PATHCONV=1
here=$(cd "$(dirname "$0")" && pwd)
win() { if command -v cygpath >/dev/null; then cygpath -m "$1"; else echo "$1"; fi; }
DIR=$(win "${REHEARSAL_DIR:-$HOME/DastkarRehearsal}")
export ENV_FILE="$DIR/rehearsal.env"
set -a; . "$ENV_FILE"; set +a
[ "${REHEARSAL:-}" = 1 ] && [[ "$COMPOSE_PROJECT_NAME" == dastkar-rehearsal* ]] && [[ "$POSTGRES_DB" == dastkar_demo_* ]] || { echo "REFUSED: not the rehearsal" >&2; exit 1; }
compose() { docker compose -p "$COMPOSE_PROJECT_NAME" --env-file "$ENV_FILE" -f "$(win "$here")/compose.yml" "$@"; }

T=$(win "$(mktemp -d "$DIR/offsite-test.XXXXXX")")
VB=$COMPOSE_PROJECT_NAME-offsite-backups; VR=$COMPOSE_PROJECT_NAME-offsite-record; SSHD=$COMPOSE_PROJECT_NAME-offsite-sshd
PORT=2222; O=$T/owner
cleanup() { docker rm -f "$SSHD" >/dev/null 2>&1; docker volume rm "$VB" "$VR" >/dev/null 2>&1; rm -rf -- "$T"; }
trap cleanup EXIT
pass=0; fail=0
expect() { if [ "$2" = "$3" ]; then pass=$((pass + 1)); echo "PASS  $1"; else fail=$((fail + 1)); echo "FAIL  $1: got [$2], expected [$3]"; fi; }
status() { if "$@" >"$T/last.txt" 2>&1; then echo ok; else echo failed; fi; }
said() { grep -c -- "$1" "$T/last.txt" || true; }
root() { docker run --rm --user root -v "$VB:/b" -v "$VR:/r" --entrypoint bash dastkar-tools:latest -c "$1"; }
tools() { docker run --rm --entrypoint bash "$@"; }
owner() { OFFSITE_DIR="$O" "$here/offsite.sh" "$@"; }

echo "-- a server: a real set and a record in Linux volumes, an SSH server with the pull-only rules"
docker volume create "$VB" >/dev/null; docker volume create "$VR" >/dev/null
root 'chown 10001:10001 /b /r; chmod 0750 /b /r'
compose run --rm -T -v "$VB:/backups" tools backup-set.sh 2>&1 | grep -E "BACKUP"
root 'for i in 1 2 3; do echo "audit {\"id\": $i}"; done > /r/security.log; chown 10001:10001 /r/security.log; chmod 0644 /r/security.log'
docker build -q -t dastkar-rehearsal-sshd - >/dev/null <<'DOCKER'
FROM dastkar-tools:latest
USER root
RUN apt-get update && apt-get install -y --no-install-recommends openssh-server && rm -rf /var/lib/apt/lists/* \
 && useradd --system --no-create-home --gid 10001 --shell /usr/sbin/nologin dastkar-pull \
 && mkdir -p /run/sshd /etc/dastkar /srv/dastkar-export/backups /srv/dastkar-export/record && chmod 755 /srv/dastkar-export
DOCKER
mkdir -p "$O" "$T/in"
for k in "$O/pull_key" "$O/signing_key" "$T/other_key"; do ssh-keygen -q -t ed25519 -N "" -f "$k" -C rehearsal; done
cp "$O/pull_key.pub" "$T/in/pull_authorized_keys"
cp "$here/sshd/dastkar-pull.conf" "$T/in/" 2>/dev/null || : > "$T/in/dastkar-pull.conf"
docker run -d --name "$SSHD" -p "127.0.0.1:$PORT:22" -v "$T/in:/in:ro" -v "$VB:/srv/dastkar-export/backups:ro" \
  -v "$VR:/srv/dastkar-export/record:ro" --entrypoint sh dastkar-rehearsal-sshd -c \
  'install -m 644 /in/dastkar-pull.conf /etc/ssh/sshd_config.d/ && install -m 644 /in/pull_authorized_keys /etc/dastkar/ && ssh-keygen -A && exec /usr/sbin/sshd -D -e' >/dev/null
for _ in $(seq 1 30); do docker logs "$SSHD" 2>&1 | grep -q "Server listening" && break; sleep 1; done
# The host key comes from the server's own console, never from the first connection.
printf '[127.0.0.1]:%s %s\n' "$PORT" "$(docker exec "$SSHD" cut -d' ' -f1,2 /etc/ssh/ssh_host_ed25519_key.pub)" > "$O/known_hosts"
cp "$O/known_hosts" "$T/known_hosts.good"
printf 'PULL_HOST=127.0.0.1\nPULL_PORT=%s\nOWNER_IDENTITY=%s\n' "$PORT" "$DIR/identity/identity.txt" > "$O/offsite.env"
echo "owner namespaces=\"dastkar-backup\" $(cat "$O/signing_key.pub")" > "$O/allowed_signers"

echo "-- the pull"
expect "pull succeeds with the pinned host key" "$(status owner pull)" ok
SET=$(ls "$O/sets" 2>/dev/null | head -1)
expect "one set, its five files" "$(ls "$O/sets/$SET" 2>/dev/null | tr '\n' ' ')" "SHA256SUMS db.dump.age manifest.txt.age media.tar.age private.tar.age "
expect "the record came too" "$(grep -c . "$O/record/security.log" 2>/dev/null || true)" 3
expect "the server's sets are closed to everyone outside its group" "$(root "stat -c %a:%g /b/$SET /b/$SET/db.dump.age | tr '\n' ' '")" "750:10001 640:10001 "
expect "so another user there cannot read one" "$(docker exec --user nobody "$SSHD" sh -c 'cat /srv/dastkar-export/backups/*/db.dump.age >/dev/null 2>&1 && echo read || echo refused')" refused
expect "a second pull has nothing new and succeeds" "$(status owner pull)$(said 'new: 0')" ok1

echo "-- who may connect"
printf '[127.0.0.1]:%s %s\n' "$PORT" "$(cut -d' ' -f1,2 "$T/other_key.pub")" > "$O/known_hosts"
expect "a server showing another host key is refused" "$(status owner pull) $(said 'Host key verification failed')" "failed 1"
: > "$O/known_hosts"
expect "an unknown server is refused, not trusted on first sight" "$(status owner pull)" failed
cp "$T/known_hosts.good" "$O/known_hosts"
cp "$O/pull_key" "$T/pull_key.good"; cp "$T/other_key" "$O/pull_key"
expect "another client key is refused" "$(status owner pull)" failed
cp "$T/pull_key.good" "$O/pull_key"

echo "-- what the pull key can do"
ssh_opts=(-F /dev/null -o "UserKnownHostsFile=$O/known_hosts" -o GlobalKnownHostsFile=/dev/null -o StrictHostKeyChecking=yes -o IdentitiesOnly=yes -o BatchMode=yes -i "$O/pull_key")
sftp_() { sftp -q -b - "${ssh_opts[@]}" -P "$PORT" dastkar-pull@127.0.0.1; }
expect "only the export folder exists for it" "$(echo 'ls -1 /' | sftp_ 2>/dev/null | grep -v '^sftp>' | tr -d ' ' | tr '\n' ' ')" "/backups /record "
expect "it cannot write" "$(printf 'put "%s" record/planted\n' "$O/known_hosts" | status sftp_)" failed
expect "it cannot remove" "$(echo "rm backups/$SET/SHA256SUMS" | status sftp_)" failed
expect "it runs no command" "$(timeout 20 ssh "${ssh_opts[@]}" -p "$PORT" dastkar-pull@127.0.0.1 id </dev/null 2>/dev/null | grep -c -a 'uid=' || true)" 0
set +e; timeout 20 ssh "${ssh_opts[@]}" -o ExitOnForwardFailure=yes -p "$PORT" -N -R 12345:127.0.0.1:22 dastkar-pull@127.0.0.1 </dev/null >/dev/null 2>&1; rc=$?; set -e
expect "it forwards no port (ssh gives up at once)" "$([ $rc != 0 ] && [ $rc != 124 ] && echo refused || echo "rc=$rc")" refused
expect "the server's rules for this account" "$(docker exec "$SSHD" /usr/sbin/sshd -T -C user=dastkar-pull,host=localhost,addr=127.0.0.1 2>/dev/null | grep -E '^(authenticationmethods|chrootdirectory|disableforwarding|forcecommand|passwordauthentication|permittty) ' | sort | tr '\n' ';')" \
  "authenticationmethods publickey;chrootdirectory /srv/dastkar-export;disableforwarding yes;forcecommand internal-sftp -R;passwordauthentication no;permittty no;"

echo "-- what a pull will not accept"
root "cp -r /b/$SET /b/dastkar-set-20990101T000000Z; rm /b/dastkar-set-20990101T000000Z/private.tar.age; chown -R 10001:10001 /b"
expect "a set missing a file fails the pull" "$(status owner pull)" failed
expect "  and nothing half-fetched is kept" "$(ls -A "$O/sets" | tr '\n' ' ')" "$SET "
root "rm -r /b/dastkar-set-20990101T000000Z; cp /b/$SET/SHA256SUMS /b/.saved; sed -i '1y/0123456789abcdef/123456789abcdef0/' /b/$SET/SHA256SUMS"
cp "$O/sets/$SET/SHA256SUMS" "$T/sums.local"
expect "a set changed on the server under the same name raises an alarm" "$(status owner pull)$(said ALARM)" failed1
expect "  and the copy already here is kept" "$(cmp -s "$T/sums.local" "$O/sets/$SET/SHA256SUMS" && echo kept || echo changed)" kept
root "mv /b/.saved /b/$SET/SHA256SUMS; chown 10001:10001 /b/$SET/SHA256SUMS"
expect "a newest set that is too old raises an alarm (backups stopped)" "$(MAX_AGE_HOURS=0 status owner pull)$(said 'ALARM.*old')" failed1

echo "-- the record only ever grows"
root 'echo "audit {\"id\": 4}" >> /r/security.log'
expect "new lines are taken" "$(status owner pull) $(grep -c . "$O/record/security.log")" "ok 4"
root 'printf "audit {\"id\": 5" >> /r/security.log'
expect "a line still being written is left for next time" "$(status owner pull) $(grep -c . "$O/record/security.log")" "ok 4"
root 'echo "}" >> /r/security.log'
expect "  and taken when it is whole" "$(status owner pull) $(grep -c . "$O/record/security.log")" "ok 5"
root 'cp /r/security.log /r/.saved; sed -i 2d /r/security.log'
expect "a record with a line taken out raises an alarm" "$(status owner pull)$(said ALARM)" failed1
expect "  and the copy already here is kept" "$(grep -c . "$O/record/security.log")" 5
root 'head -n 2 /r/.saved > /r/security.log'
expect "a shortened record raises an alarm" "$(status owner pull)$(said ALARM)" failed1
root 'echo "audit {\"id\": 100}" > /r/security.log'  # what a rebuilt server writes: a record of its own
expect "a rebuilt server's new record raises an alarm" "$(status owner pull)$(said ALARM)" failed1
mkdir -p "$O/record/before" && mv "$O/record/security.log" "$O/record/before/"
expect "  and is taken once the old one is moved aside" "$(status owner pull) $(grep -c . "$O/record/security.log")" "ok 1"
mv "$O/record/before/security.log" "$O/record/security.log"
root 'mv /r/.saved /r/security.log; chown 10001:10001 /r/security.log; chmod 0644 /r/security.log'

echo "-- signing, on the owner's computer only"
expect "sign succeeds" "$(status owner sign)" ok
expect "the set and the record are signed" "$([ -s "$O/sets/$SET/SIGNATURE" ] && [ -s "$O/record/security.log.sig" ] && echo yes || echo no)" yes
expect "verify passes" "$(status owner verify)" ok
cp "$O/record/security.log" "$T/record.good"; sed -i 1d "$O/record/security.log"
expect "a record changed on this computer fails verify" "$(status owner verify)" failed
cp "$T/record.good" "$O/record/security.log"
tools -v "$T:/t" dastkar-tools:latest -c 'age-keygen -o /t/other.age 2>/dev/null'
mv "$O/sets/$SET/SIGNATURE" "$T/sig.good"
expect "a set the owner's key cannot open is not signed" "$(OWNER_IDENTITY="$T/other.age" status owner sign) $([ -e "$O/sets/$SET/SIGNATURE" ] && echo signed || echo unsigned)" "failed unsigned"
cp "$T/sig.good" "$O/sets/$SET/SIGNATURE"

echo "-- signing with a passphrase, as the README tells the owner to (asked through SSH_ASKPASS here)"
cp "$O/signing_key" "$T/plain_key"; cp "$O/signing_key.pub" "$T/plain_key.pub"; cp "$O/allowed_signers" "$T/plain_signers"; cp "$O/sets/$SET/SIGNATURE" "$T/plain_sig"
ssh-keygen -q -t ed25519 -N "rehearsal passphrase" -f "$T/locked_key" -C rehearsal
cp "$T/locked_key" "$O/signing_key"; cp "$T/locked_key.pub" "$O/signing_key.pub"
echo "owner namespaces=\"dastkar-backup\" $(cat "$T/locked_key.pub")" > "$O/allowed_signers"
ask() { printf '#!/bin/sh\necho "%s"\n' "$1" > "$T/askpass.sh"; chmod +x "$T/askpass.sh"; }
locked_sign() { SSH_ASKPASS="$T/askpass.sh" SSH_ASKPASS_REQUIRE=force status owner sign </dev/null; }
rm "$O/sets/$SET/SIGNATURE"; ask "not the passphrase"
expect "a wrong passphrase signs nothing" "$(locked_sign) $(ls "$O/sets/$SET" | grep -c SIGNATURE)" "failed 0"
ask "rehearsal passphrase"
expect "the right one signs the set and the record" "$(locked_sign) $(status owner verify)" "ok ok"
cp "$T/plain_key" "$O/signing_key"; cp "$T/plain_key.pub" "$O/signing_key.pub"; cp "$T/plain_signers" "$O/allowed_signers"; cp "$T/plain_sig" "$O/sets/$SET/SIGNATURE"

echo "-- the restore checks the signature before anything (the database here is full, so a set that passes stops there)"
mkdir -p "$T/target" "$T/signers"; cp "$O/allowed_signers" "$T/signers/"
try() { BACKUP_DIR="$T/target" SIGNERS_DIR="${SIGNERS:-$T/signers}" IDENTITY_DIR="${ID:-$DIR/identity}" \
  compose run --rm -T restore restore-set.sh "$1" 2>&1 | grep -v -E '^ *Container |^time=' | grep -o -E 'REFUSED: [a-z_ ]+|already holds|does not match its checksums|RESTORE [A-Z ]+' | head -1 || true; }
fresh() { rm -rf -- "${T:?}/target/$1"; cp -r "$O/sets/$SET" "$T/target/$1"; }
sign_with() { { printf 'dastkar-set %s\n' "$3"; cat "$T/target/$3/SHA256SUMS"; } | ssh-keygen -q -Y sign -f "$1" -n "$2" > "$T/target/$3/SIGNATURE"; }
fresh "$SET"; expect "a signed set passes to the database step" "$(try "$SET")" "already holds"
rm "$T/target/$SET/SIGNATURE"; expect "an unsigned set is refused" "$(try "$SET")" "REFUSED: the set is not signed"
fresh "$SET"; sign_with "$T/other_key" dastkar-backup "$SET"; expect "a set signed by another key is refused" "$(try "$SET")" "REFUSED: the signature does not match"
fresh "$SET"; sign_with "$O/signing_key" other-purpose "$SET"; expect "a signature made for another purpose is refused" "$(try "$SET")" "REFUSED: the signature does not match"
fresh dastkar-set-20990101T000000Z; expect "a signed set renamed as a newer one is refused" "$(try dastkar-set-20990101T000000Z)" "REFUSED: the signature does not match"
fresh "$SET"; echo x >> "$T/target/$SET/media.tar.age"; tools -v "$T/target/$SET:/s" -w /s dastkar-tools:latest -c 'sha256sum ./*.age > SHA256SUMS'
expect "a part changed after signing, checksums recomputed, is refused" "$(try "$SET")" "REFUSED: the signature does not match"
mkdir -p "$T/nobody"; fresh "$SET"; expect "a server with no allowed signer refuses" "$(SIGNERS="$T/nobody" try "$SET")" "REFUSED: no allowed_signers"

echo "-- a restore never needs the owner's decryption key on the server: the set is re-encrypted to a one-time key"
mkdir -p "$T/onetime"; tools -v "$T/onetime:/k" dastkar-tools:latest -c 'age-keygen -o /k/identity.txt 2>/dev/null; age-keygen -y /k/identity.txt > /k/public.txt'
ONE=$(tr -d '\r\n' < "$T/onetime/public.txt")
expect "prepare-restore succeeds" "$(status owner prepare-restore "$SET" "$ONE" "$T/prepared")" ok
expect "the prepared set passes the restore's checks with the one-time key" "$(rm -rf -- "${T:?}/target/$SET"; cp -r "$T/prepared/$SET" "$T/target/$SET" 2>/dev/null; ID="$T/onetime" try "$SET")" "already holds"
expect "  the owner's key no longer opens it" "$(tools -v "$T/prepared/$SET:/s:ro" -v "$DIR/identity:/id:ro" dastkar-tools:latest -c 'age -d -i /id/identity.txt /s/db.dump.age >/dev/null 2>&1 && echo opened || echo refused')" refused
expect "something that is not a public key is refused" "$(status owner prepare-restore "$SET" "not-a-key" "$T/prepared2")" failed
echo x >> "$O/sets/$SET/db.dump.age"
expect "a copy damaged on this computer is not prepared" "$(status owner prepare-restore "$SET" "$ONE" "$T/prepared3")" failed

echo; echo "$pass passed, $fail failed"; [ $fail = 0 ]
