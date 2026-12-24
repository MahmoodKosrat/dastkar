#!/bin/bash
# Operates the stack in deploy/compose.yml, on a server and in the rehearsal alike. ENV_FILE names the environment
# file (see deploy/rehearse.sh for what it holds); nothing here reads backend/.env, and the development compose project
# `dastkar` is refused.
#   build | up | migrate | roles | reopen | down | logs <service> | manage <args> | owner-manage <args>
#   job expire|tokens|media-check|backup      what the scheduler runs (deploy/systemd), one at a time
# With DJANGO_PUSH_PROVIDER=fcm, up and reopen also start the push worker, and with DJANGO_EMAIL_DELIVERY=smtp the mail
# worker (neither while a recovery is pending).
#   keygen                                    a new key pair, on the owner's computer: the private half never goes to a server
#   restore-key                               on a server being restored: a one-time key, removed after a verified restore
#   restore <set>                             into an empty database and empty media folders; begins a recovery (see below)
#   rotate-key                                new DJANGO_SECRET_KEY and DJANGO_EMAIL_CODE_KEY: every session and emailed
#                                             code ends, no address stays verified; the application is stopped
#   finish-recovery --security-actions-redone  ends a recovery
# A recovery is the state RECOVERY_PENDING in the environment file records: "restore rotate-key reconcile" from the start
# of `restore`, each word removed when done. While anything is pending: the application cannot be started until the
# restore is verified and the key replaced; Caddy answers everyone but RECOVERY_ALLOW_FROM (nobody, if unset) with 503;
# no scheduled job runs. `finish-recovery` is the owner's statement that every action in the record was done again.
set -euo pipefail
export MSYS_NO_PATHCONV=1
here=$(cd "$(dirname "$0")" && pwd)
: "${ENV_FILE:?name the environment file}"
[ -f "$ENV_FILE" ] || { echo "no such file: $ENV_FILE" >&2; exit 1; }
set -a; . "$ENV_FILE"; set +a
: "${COMPOSE_PROJECT_NAME:?}" "${LOCK_DIR:?}"
[ "$COMPOSE_PROJECT_NAME" != dastkar ] || { echo "REFUSED: dastkar is the development project" >&2; exit 1; }
hereW=$(if command -v cygpath >/dev/null; then cygpath -m "$here"; else echo "$here"; fi)  # docker.exe wants C:/..., not /c/...
compose() { docker compose -p "$COMPOSE_PROJECT_NAME" --env-file "$ENV_FILE" -f "$hereW/compose.yml" "$@"; }
say() { echo "$(date -u +%FT%TZ) $*"; }
profiles=""
if [ "${DJANGO_PUSH_PROVIDER:-off}" = fcm ]; then profiles=push; fi
if [ "${DJANGO_EMAIL_DELIVERY:-off}" = smtp ]; then profiles=${profiles:+$profiles,}mail; fi
if [ -n "$profiles" ]; then export COMPOSE_PROFILES=$profiles; fi
start_worker() { # $1 service, $2 whether it is switched on
  if [ "$2" != yes ]; then compose --profile "$1" rm -sf "$1" > /dev/null 2>&1; return 0; fi  # switched off
  [ -n "${RECOVERY_PENDING:-}" ] || compose up -d "$1"
}
start_push() {
  start_worker push "$([ "${DJANGO_PUSH_PROVIDER:-off}" = fcm ] && echo yes || echo no)"
  start_worker mail "$([ "${DJANGO_EMAIL_DELIVERY:-off}" = smtp ] && echo yes || echo no)"
}
set_var() { sed -i "/^$1=/d" "$ENV_FILE"; echo "$1=\"$2\"" >> "$ENV_FILE"; }  # a value without quotes or backslashes
pending() { [[ " ${RECOVERY_PENDING:-} " == *" $1 "* ]]; }
if [ -n "${RECOVERY_PENDING:-}" ]; then export ALLOW_FROM="${RECOVERY_ALLOW_FROM:-192.0.2.1/32}"; fi  # 192.0.2.1 is nobody
need_recovered() {
  if pending restore || pending rotate-key; then
    echo "REFUSED: a recovery is not finished (still to do: ${RECOVERY_PENDING}). The application stays down until the restore is verified and rotate-key has been run." >&2
    exit 1
  fi
}

roles() { compose exec -T -e DB_OWNER_PASSWORD -e DB_APP_PASSWORD -e DB_BACKUP_PASSWORD -e DB_PUSH_PASSWORD -e DB_MAIL_PASSWORD db \
  sh -c 'psql -X -q -U "$POSTGRES_USER" -d "$POSTGRES_DB" -v ON_ERROR_STOP=1' < "$here/roles.sql"; }
migrate() { compose up -d --wait db; roles; compose run --rm -T cli-owner python manage.py migrate --noinput; roles; }

# One maintenance task at a time: a backup waits for a running job, a job is skipped while a backup runs.
lock="$LOCK_DIR/maintenance.lock"
take_lock() { # $1: seconds to wait
  mkdir -p "$LOCK_DIR"
  [ -z "$(find "$lock" -maxdepth 0 -mmin +180 2>/dev/null)" ] || { say "removing a lock older than three hours"; rmdir "$lock"; }
  for _ in $(seq 0 "$1"); do mkdir "$lock" 2>/dev/null && return 0; sleep 1; done
  return 1
}

backup() (
  [ -s "$RECIPIENTS_DIR/recipients.txt" ] || { echo "no public key in $RECIPIENTS_DIR" >&2; exit 1; }
  compose stop web  # while it is stopped Caddy answers 503 with a Retry-After
  trap 'compose up -d --wait web' EXIT  # a failed backup never leaves the site down
  compose run --rm -T tools backup-set.sh && compose run --rm -T tools prune-sets.sh --apply
)

case "${1:?command}" in
  build) compose build web tools ;;
  up)
    need_recovered
    compose up -d --wait db
    migrate
    compose up -d --wait web caddy
    start_push ;;
  migrate) migrate ;;
  roles) roles ;;
  reopen) need_recovered; migrate; compose up -d --wait web caddy; start_push ;;
  down) compose --profile push --profile mail down ;;
  logs) shift; compose logs --no-color --timestamps "$@" ;;
  manage) shift; compose run --rm -T cli python manage.py "$@" ;;
  owner-manage) shift; compose run --rm -T cli-owner python manage.py "$@" ;;
  job)
    name=${2:?job name}
    if [ -n "${RECOVERY_PENDING:-}" ]; then
      say "job $name did not run: a recovery is not finished (still to do: $RECOVERY_PENDING)"
      [ "$name" = backup ] && exit 75
      exit 0
    fi
    wait=0; [ "$name" = backup ] && wait=${BACKUP_LOCK_WAIT:-600}
    if ! take_lock $wait; then
      say "job $name did not run: another maintenance task holds the lock"
      [ "$name" = backup ] && exit 75  # a skipped backup is a failure, a skipped expiry only waits for the next run
      exit 0
    fi
    trap 'rmdir "$lock"' EXIT
    say "job $name start"
    status=0
    case "$name" in
      expire) for c in expire_orders expire_custom_requests prune_throttles prune_push prune_email prune_sessions; do compose run --rm -T cli python manage.py $c || status=1; done ;;
      tokens) compose run --rm -T cli python manage.py flushexpiredtokens || status=1 ;;
      media-check) compose run --rm -T cli python manage.py check_media || status=1 ;;
      backup) backup || status=1 ;;
      *) echo "unknown job: $name" >&2; status=2 ;;
    esac
    say "job $name finished with status $status"
    exit $status ;;
  keygen)
    : "${IDENTITY_DIR:?}" "${RECIPIENTS_DIR:?}"
    mkdir -p "$IDENTITY_DIR" "$RECIPIENTS_DIR"
    docker run --rm -v "$IDENTITY_DIR:/id" -v "$RECIPIENTS_DIR:/pub" --entrypoint bash "dastkar-tools:${IMAGE_TAG:-latest}" -c \
      'set -e; umask 077; [ ! -e /id/identity.txt ] || { echo "a key already exists: not replaced" >&2; exit 1; }
       age-keygen -o /id/identity.txt 2>/dev/null; age-keygen -y /id/identity.txt > /pub/recipients.txt' ;;
  restore-key)
    : "${IDENTITY_DIR:?}"
    mkdir -p "$IDENTITY_DIR"
    docker run --rm -v "$IDENTITY_DIR:/id" --entrypoint bash "dastkar-tools:${IMAGE_TAG:-latest}" -c \
      'set -e; umask 077; [ ! -e /id/identity.txt ] || { echo "a key already exists: not replaced" >&2; exit 1; }
       age-keygen -o /id/identity.txt 2>/dev/null; touch /id/one-time; age-keygen -y /id/identity.txt' ;;
  restore)
    set_name=${2:?name of the set}
    [ -z "$(compose --profile push --profile mail ps --status running --quiet web push mail)" ] || { echo "stop the application first: dastkar.sh down" >&2; exit 1; }
    : "${IDENTITY_DIR:?}"
    set_var RECOVERY_PENDING "restore rotate-key reconcile"  # from here the application stays closed, whatever happens next
    compose up -d --wait db
    roles
    compose run --rm -T restore restore-set.sh "$set_name"
    roles
    set_var RECOVERY_PENDING "rotate-key reconcile"
    # A set prepared for this restore is useless without its key, and would clash with the owner's copy at the next pull.
    docker run --rm -e "SET=$set_name" -v "$IDENTITY_DIR:/id" -v "${BACKUP_DIR:?}:/backups" --entrypoint bash "dastkar-tools:${IMAGE_TAG:-latest}" -c \
      'set -e; [ -e /id/one-time ] || exit 0; rm /id/identity.txt /id/one-time; echo "the one-time restore key was removed"
       if [[ "$SET" =~ ^dastkar-set-[0-9]{8}T[0-9]{6}Z$ ]]; then rm -rf -- "/backups/$SET"; echo "the copy of $SET prepared for it was removed; yours is untouched"; fi'
    say "restore verified. Still to do, in this order: rotate-key; reopen (set RECOVERY_ALLOW_FROM to your address first); list_security_actions and do each again; finish-recovery --security-actions-redone" ;;
  rotate-key)
    new_key() { docker run --rm --entrypoint python "dastkar-tools:${IMAGE_TAG:-latest}" -c 'import secrets; print(secrets.token_urlsafe(64))'; }
    key=$(new_key); code_key=$(new_key)
    compose --profile push --profile mail stop web push mail  # while the old keys are accepted the purge could be undone
    sed -i "s|^DJANGO_SECRET_KEY=.*|DJANGO_SECRET_KEY=$key|" "$ENV_FILE"
    set_var DJANGO_EMAIL_CODE_KEY "$code_key"
    # Every session ends with the key, so every push registration and unsent push goes too: as the server's role, never
    # the superuser, since this may be a database restored from a set. A failure here leaves the recovery pending.
    compose up -d --wait db
    compose run --rm -T cli python manage.py purge_push
    compose run --rm -T cli python manage.py purge_email  # codes, queued mail, verifications, open recoveries
    compose run --rm -T cli python manage.py prune_sessions --all  # no token from before is accepted any more
    if pending rotate-key && ! pending restore; then set_var RECOVERY_PENDING "reconcile"; fi
    say "DJANGO_SECRET_KEY and DJANGO_EMAIL_CODE_KEY replaced in the environment file: every session and emailed code has ended. The application is stopped: start it with up (reopen during a recovery)" ;;
  finish-recovery)
    [ "${2:-}" = --security-actions-redone ] || { echo "REFUSED: finish-recovery --security-actions-redone says every action in the record has been done again" >&2; exit 1; }
    [ "${RECOVERY_PENDING:-}" = reconcile ] || { echo "REFUSED: still to do: ${RECOVERY_PENDING:-nothing is pending}" >&2; exit 1; }
    set_var RECOVERY_PENDING ""
    say "recovery finished: opening the application to everyone"
    exec "$0" reopen ;;
  *) echo "unknown command: $1" >&2; exit 1 ;;
esac
