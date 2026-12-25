#!/bin/bash
# The local production rehearsal (Stage 13.3): the stack of deploy/compose.yml on this computer, with its own database,
# media, secrets and certificate authority, reachable only on 127.0.0.1. It never reads backend/.env and never touches the
# development project `dastkar`. Everything it makes lives in REHEARSAL_DIR (default ~/DastkarRehearsal, outside the project).
#   rehearse.sh init     make the folders, the secrets and the key pair, and build the images
#   rehearse.sh up       start the stack, create a Super Admin, the catalog, and fetch the certificate authority
#   rehearse.sh status | down | destroy     (destroy removes this project's containers, volumes and network, nothing else)
#   rehearse.sh jobs     the scheduled jobs: effects, failures, one at a time
#   rehearse.sh offsite  the owner's pull over SSH, signatures, and what a restore accepts (offsite-test.sh)
#   rehearse.sh push     the push worker as its own role, against a stand-in for Firebase (e2e/push_e2e.py)
#   rehearse.sh push drill   the recovery drill (drill.sh) with push switched on, against the same stand-in
#   rehearse.sh mail     the mail worker as its own role, against Mailpit (e2e/email_e2e.py)
#   rehearse.sh logs     what reaches the logs: a 500, a database outage, and no secrets
#   rehearse.sh roles    what each database role may and may not do (e2e/roles_e2e.py)
#   rehearse.sh e2e <script>   an existing e2e script (security_e2e.py ...) through the proxy, as the restricted role
#   rehearse.sh proxy    the HTTPS, size, media and rate-limit checks of e2e/proxy_e2e.py, from four addresses
#   rehearse.sh memory [formats|<kind>]   container memory peaks under picture load (e2e/memory_probe.py)
set -euo pipefail
export MSYS_NO_PATHCONV=1
here=$(cd "$(dirname "$0")" && pwd)
win() { if command -v cygpath >/dev/null; then cygpath -m "$1"; else echo "$1"; fi; }
DIR=$(win "${REHEARSAL_DIR:-$HOME/DastkarRehearsal}")
export ENV_FILE="$DIR/rehearsal.env"
dk() { "$here/dastkar.sh" "$@"; }
rand() { openssl rand -hex "${1:-24}"; }
e2e() { echo "-v $(win "$here/../backend/e2e"):/app/e2e:ro"; }  # the checks are read from the working tree, not the image

load() { set -a; . "$ENV_FILE"; set +a; }
compose() { docker compose -p "$COMPOSE_PROJECT_NAME" --env-file "$ENV_FILE" -f "$(win "$here")/compose.yml" "$@"; }
guard() { # nothing but the rehearsal's own project may be destroyed
  [ "${REHEARSAL:-}" = 1 ] && [[ "$COMPOSE_PROJECT_NAME" == dastkar-rehearsal* ]] && [[ "$POSTGRES_DB" == dastkar_demo_* ]] \
    || { echo "REFUSED: this is not the rehearsal environment" >&2; exit 1; }
}
# Email through Mailpit, and push to a stand-in for Firebase, switched on in the environment file and off again.
mail_on() {
  docker rm -f rh-mail >/dev/null 2>&1 || true
  docker run -d --name rh-mail --network "${COMPOSE_PROJECT_NAME}_app" axllent/mailpit >/dev/null
  printf 'DJANGO_EMAIL_DELIVERY="smtp"\nDJANGO_EMAIL_CODE_KEY="%s"\nDJANGO_EMAIL_HOST="rh-mail"\nDJANGO_EMAIL_PORT="1025"\nDJANGO_EMAIL_TLS="false"\nDJANGO_EMAIL_FROM="Dastkar <dastkar@rehearsal.test>"\n' "$(rand 32)" >> "$ENV_FILE"
  load
}
mail_off() {
  sed -i -E '/^DJANGO_EMAIL_[A-Z_]*=/d' "$ENV_FILE"
  docker rm -f rh-mail >/dev/null 2>&1
  for v in $(env | sed -n 's/^\(DJANGO_EMAIL_[A-Z_]*\)=.*/\1/p'); do unset "$v"; done
  compose --profile mail rm -sf mail >/dev/null 2>&1; dk up >/dev/null 2>&1
}
push_on() {
  mkdir -p "$DIR/push"
  "$here/rehearse.sh" push-stub
  printf 'DJANGO_PUSH_PROVIDER="fcm"\nFCM_PROJECT_ID="rehearsal"\nFCM_BASE_URL="http://rh-fcm:9099"\nPUSH_CREDENTIALS_DIR="%s"\n' "$DIR/push" >> "$ENV_FILE"
  load
}
push_off() {
  sed -i -E '/^(DJANGO_PUSH_PROVIDER|FCM_PROJECT_ID|FCM_BASE_URL|PUSH_CREDENTIALS_DIR)=/d' "$ENV_FILE"
  docker rm -f rh-fcm >/dev/null 2>&1; unset DJANGO_PUSH_PROVIDER FCM_PROJECT_ID FCM_BASE_URL PUSH_CREDENTIALS_DIR
  compose --profile push rm -sf push >/dev/null 2>&1; dk up >/dev/null 2>&1; rm -rf -- "${DIR:?}/push"
}

case "${1:?init|up|status|down|destroy|probe}" in
  init)
    mkdir -p "$DIR"/{secrets,identity,recipients,signers,backups,seclog,pulled,lock,ca}
    if [ ! -f "$ENV_FILE" ]; then
      umask 077
      cat > "$ENV_FILE" <<ENV
COMPOSE_PROJECT_NAME="dastkar-rehearsal"
REHEARSAL="1"
PG_ADMIN_USER="rehearsal_admin"
PG_ADMIN_PASSWORD="$(rand)"
POSTGRES_DB="dastkar_demo_rehearsal"
DB_OWNER_PASSWORD="$(rand)"
DB_APP_PASSWORD="$(rand)"
DB_BACKUP_PASSWORD="$(rand)"
DB_PUSH_PASSWORD="$(rand)"
DB_MAIL_PASSWORD="$(rand)"
DJANGO_SECRET_KEY="$(rand 40)"
DJANGO_ALLOWED_HOSTS="localhost,caddy"
NET_SUBNET="172.31.133.0/24"
CADDY_IP="172.31.133.10"
SITE_ADDRESS="localhost, caddy"
TLS_DIRECTIVE="tls internal"
HTTP_PORT="8080"
HTTPS_PORT="8443"
HTTPS_SUFFIX=":8443"
PUBLISH_ADDR="127.0.0.1"
SECLOG_DIR="$DIR/seclog"
BACKUP_DIR="$DIR/backups"
RECIPIENTS_DIR="$DIR/recipients"
IDENTITY_DIR="$DIR/identity"
SIGNERS_DIR="$DIR/signers"
LOCK_DIR="$DIR/lock"
BACKUP_LOCK_WAIT="5"
ENV
      umask 022
      echo "wrote $ENV_FILE"
    fi
    load
    dk build
    [ -f "$DIR/identity/identity.txt" ] || dk keygen
    echo "public key: $(cat "$DIR/recipients/recipients.txt")" ;;
  up)
    load; guard
    [ -f "$DIR/secrets/pw.txt" ] || { umask 077; printf "Aa1-%s" "$(rand 12)" > "$DIR/secrets/pw.txt"; }
    dk up
    export DJANGO_SUPERUSER_PASSWORD; DJANGO_SUPERUSER_PASSWORD=$(cat "$DIR/secrets/pw.txt")
    compose run --rm -T -e DJANGO_SUPERUSER_PASSWORD cli python manage.py createsuperuser --noinput \
      --email root@example.test --full_name Root --phone_number +9647500000000 2>&1 | tail -1 || true
    dk manage seed_catalog | tail -1
    dk manage seed_attributes | tail -1
    compose cp caddy:/data/caddy/pki/authorities/local/root.crt "$DIR/ca/root.crt"
    echo "the rehearsal's certificate authority: $DIR/ca/root.crt (public part only)" ;;
  status) load; compose ps -a ;;
  down) load; guard; dk down ;;
  destroy)
    load; guard
    compose --profile tools down --remove-orphans
    for v in pgdata media private caddy_data caddy_config; do docker volume rm "${COMPOSE_PROJECT_NAME}_$v" 2>/dev/null || true; done
    echo "removed the rehearsal's containers, network and volumes" ;;
  roles)
    load; guard
    OWNER_PW=$DB_OWNER_PASSWORD BACKUP_PW=$DB_BACKUP_PASSWORD PUSH_PW=$DB_PUSH_PASSWORD MAIL_PW=$DB_MAIL_PASSWORD \
      compose run --rm -T $(e2e) -e OWNER_PW -e BACKUP_PW -e PUSH_PW -e MAIL_PW cli python e2e/roles_e2e.py ;;
  jobs)
    # What the scheduler runs, one job at a time: effects, failures, and one task at a time.
    load; guard
    pass=0; fail=0
    expect() { if [ "$2" = "$3" ]; then pass=$((pass + 1)); echo "PASS  $1: $2"; else fail=$((fail + 1)); echo "FAIL  $1: $2 (expected $3)"; fi; }
    sqla() { docker exec "${COMPOSE_PROJECT_NAME}-db-1" psql -U "$PG_ADMIN_USER" -d "$POSTGRES_DB" -qAt -c "$1"; }
    job() { local out; set +e; out=$(dk job "$@" 2>&1); JOB_STATUS=$?; set -e; JOB_OUT=$out; }
    lock="$LOCK_DIR/maintenance.lock"; rmdir "$lock" 2>/dev/null || true
    echo "-- the five-minute job: rate-limit counters"
    sqla "insert into dastkar_throttlebucket (key, hits, expires) values ('rehearsal-old', '[]', 1), ('rehearsal-live', '[]', extract(epoch from now()) + 3600)" > /dev/null
    job expire
    expect "expire exits 0" "$JOB_STATUS" 0
    expect "all three commands ran" "$(grep -c -E 'Expired [0-9]+ order|Expired [0-9]+ custom|Pruned [0-9]+ rate' <<<"$JOB_OUT")" 3
    expect "the old counter is gone, the live one is not" "$(sqla "select string_agg(key, ',' order by key) from dastkar_throttlebucket where key like 'rehearsal-%'")" "rehearsal-live"
    sqla "delete from dastkar_throttlebucket where key = 'rehearsal-live'" > /dev/null
    echo "-- the five-minute job: sessions"
    sqla "insert into accounts_usersession (sid, ref, user_id, auth_version, platform, signed_in_at, last_used_at, expires_at) select v.sid, gen_random_uuid(), u.id, 0, 'unknown', now(), now(), v.until from accounts_user u, (values ('rehearsal-old', now() - interval '1 day'), ('rehearsal-live', now() + interval '1 day')) v (sid, until) where u.is_superuser" > /dev/null
    job expire
    expect "the ended session is gone, the live one is not" "$(sqla "select string_agg(sid, ',' order by sid) from accounts_usersession where sid like 'rehearsal-%'")" "rehearsal-live"
    sqla "delete from accounts_usersession where sid = 'rehearsal-live'" > /dev/null
    echo "-- the daily job: expired session records"
    sqla "insert into token_blacklist_outstandingtoken (user_id, jti, token, created_at, expires_at) select id, v.jti, '', now() - interval '10 days', v.until from accounts_user, (values ('rehearsal-old', now() - interval '3 days'), ('rehearsal-live', now() + interval '3 days')) v (jti, until) where is_superuser" > /dev/null
    job tokens
    expect "tokens exits 0" "$JOB_STATUS" 0
    expect "the expired record is gone, the live one is not" "$(sqla "select string_agg(jti, ',' order by jti) from token_blacklist_outstandingtoken where jti like 'rehearsal-%'")" "rehearsal-live"
    sqla "delete from token_blacklist_outstandingtoken where jti = 'rehearsal-live'" > /dev/null
    echo "-- the weekly picture check, and a job that fails"
    job media-check
    expect "media-check passes on a complete set" "$JOB_STATUS" 0
    file=$(sqla "select image from artisans_productimage limit 1")
    docker run --rm -v "${COMPOSE_PROJECT_NAME}_private:/p" --entrypoint sh "dastkar-tools:${IMAGE_TAG:-latest}" -c "mv /p/$file /p/$file.held"
    job media-check
    expect "media-check fails (exit 1) when a named picture is missing" "$JOB_STATUS$(grep -c 'missing: artisans.ProductImage' <<<"$JOB_OUT")" 11
    docker run --rm -v "${COMPOSE_PROJECT_NAME}_private:/p" --entrypoint sh "dastkar-tools:${IMAGE_TAG:-latest}" -c "mv /p/$file.held /p/$file"
    job media-check
    expect "and passes again when it is back" "$JOB_STATUS" 0
    sqla "revoke delete on dastkar_throttlebucket from dastkar_app" > /dev/null
    job expire
    expect "expire fails (exit 1) when a command cannot do its work" "$JOB_STATUS" 1
    dk roles > /dev/null 2>&1
    job expire
    expect "and runs again once the right is back" "$JOB_STATUS" 0
    job nothing
    expect "an unknown job is refused (exit 2)" "$JOB_STATUS" 2
    echo "-- one maintenance task at a time"
    mkdir "$lock"
    job expire
    expect "while the lock is held, expire waits for its next turn (exit 0)" "$JOB_STATUS$(grep -c 'did not run' <<<"$JOB_OUT")" 01
    BACKUP_LOCK_WAIT=2 job backup
    expect "and a backup that cannot start is a failure (exit 75)" "$JOB_STATUS" 75
    rmdir "$lock"
    mkdir "$lock"; touch -d '4 hours ago' "$lock"
    job expire
    expect "a lock older than three hours is removed and the job runs" "$JOB_STATUS$(grep -c 'removing a lock' <<<"$JOB_OUT")" 01
    ( dk job backup > "$DIR/overlap-backup.txt" 2>&1 ) &
    sleep 3
    job expire
    expect "during a backup the expiry job does not run" "$JOB_STATUS$(grep -c 'did not run' <<<"$JOB_OUT")" 01
    wait
    expect "the backup finished" "$(grep -c 'job backup finished with status 0' "$DIR/overlap-backup.txt")" 1
    expect "and the lock is released" "$(ls "$LOCK_DIR" | wc -l | tr -d ' ')" 0
    echo; echo "$pass passed, $fail failed"; [ $fail = 0 ] ;;
  offsite) exec "$here/offsite-test.sh" ;;
  push-stub)  # (re)starts the stand-in for Firebase; the drill needs it again on its new machine
    load; guard
    mkdir -p "$DIR/push"
    docker rm -f rh-fcm >/dev/null 2>&1 || true
    rm -f "$DIR/push/service-account.json"
    compose run -d --no-deps -T --name rh-fcm -v "$DIR/push:/out" cli python -m push.stub 9099 /out http://rh-fcm:9099 >/dev/null
    for _ in $(seq 1 30); do [ -s "$DIR/push/service-account.json" ] && break; sleep 1; done
    [ -s "$DIR/push/service-account.json" ] ;;
  push)
    # A stand-in for Firebase on the private network and the worker as dastkar_push; the settings go again afterwards.
    load; guard
    trap push_off EXIT
    push_on
    dk up >/dev/null
    compose cp caddy:/data/caddy/pki/authorities/local/root.crt "$DIR/ca/root.crt" >/dev/null 2>&1
    dk manage prune_throttles --all | tail -1
    if [ "${2:-}" = drill ]; then "$here/drill.sh"; exit; fi
    status=0
    compose run --rm -T $(e2e) -v "$DIR/ca:/ca:ro" -v "$DIR/secrets/pw.txt:/pw.txt:ro" -e SSL_CERT_FILE=/ca/root.crt \
      -e "E2E_BASE=https://caddy:$HTTPS_PORT/api/" -e FCM_STUB=http://rh-fcm:9099 cli python e2e/push_e2e.py /pw.txt || status=1
    echo "worker memory: $(docker stats --no-stream --format '{{.MemUsage}}' "${COMPOSE_PROJECT_NAME}-push-1")"
    echo "worker log lines naming an installation: $(docker logs "${COMPOSE_PROJECT_NAME}-push-1" 2>&1 | grep -c rehearsal-phone)"
    exit $status ;;
  mail)
    # Mailpit on the private network and the mail worker as dastkar_mail; the settings go again afterwards.
    load; guard
    trap mail_off EXIT
    mail_on
    dk up >/dev/null
    compose cp caddy:/data/caddy/pki/authorities/local/root.crt "$DIR/ca/root.crt" >/dev/null 2>&1
    dk manage prune_throttles --all | tail -1
    mkdir -p "$DIR/mail"; rm -f "$DIR/mail/seen.txt"
    status=0
    mail_e2e() {
      compose run --rm -T $(e2e) -v "$DIR/ca:/ca:ro" -v "$DIR/secrets/pw.txt:/pw.txt:ro" -v "$DIR/mail:/seen" -e SSL_CERT_FILE=/ca/root.crt \
        -e "E2E_BASE=https://caddy:$HTTPS_PORT/api/" -e MAILPIT=http://rh-mail:8025 cli python e2e/email_e2e.py /pw.txt "$1" || status=1
    }
    mail_e2e main
    compose --profile mail stop mail >/dev/null 2>&1
    mail_e2e down  # a recovery asked for while nothing can be sent
    [ -z "$(docker ps -q -f "name=^${COMPOSE_PROJECT_NAME}-mail-1$")" ] || { echo "the mail worker ran while it should be stopped" >&2; status=1; }
    compose --profile mail start mail >/dev/null 2>&1
    mail_e2e up
    echo "worker memory: $(docker stats --no-stream --format '{{.MemUsage}}' "${COMPOSE_PROJECT_NAME}-mail-1")"
    logs=$(for c in web mail caddy db; do docker logs "${COMPOSE_PROJECT_NAME}-$c-1" 2>&1; done)
    [ -s "$DIR/mail/seen.txt" ] || { echo "nothing to search the logs for: the checks did not run" >&2; exit 1; }
    found=0; while read -r secret; do found=$((found + $(grep -c -F -- "$secret" <<<"$logs" || true))); done < "$DIR/mail/seen.txt"
    echo "emailed codes, request ids and addresses checked: $(wc -l < "$DIR/mail/seen.txt" | tr -d ' '); log lines holding one: $found"
    echo "worker log lines about an email: $(docker logs "${COMPOSE_PROJECT_NAME}-mail-1" 2>&1 | grep -c -F ' dastkar.mail ')"
    [ "$found" = 0 ] || status=1
    rm -rf -- "${DIR:?}/mail"
    exit $status ;;
  memory)
    # Picture memory under load (e2e/memory_probe.py): each container's peak and the processes the kernel killed, with
    # 2 and 3 workers, the mail and push workers on and the expiry job running. Web gets 2 CPUs, as on the smallest
    # server considered, and a container with a limit may not swap. `memory formats` compares the picture formats.
    load; guard
    probe() {
      compose run --rm -T $(e2e) -v "$DIR/ca:/ca:ro" -v "$DIR/secrets/pw.txt:/pw.txt:ro" -e SSL_CERT_FILE=/ca/root.crt \
        -e "E2E_BASE=https://caddy:$HTTPS_PORT/api/" -e MEMORY_PUSH=1 cli python e2e/memory_probe.py /pw.txt "$@"
    }
    export CLI_MEM_LIMIT=1g  # the probe itself draws 4096 px pictures; the jobs' own peak is measured below
    if [ "${2:-}" = formats ]; then probe formats; exit; fi
    sqla() { docker exec "${COMPOSE_PROJECT_NAME}-db-1" psql -U "$PG_ADMIN_USER" -d "$POSTGRES_DB" -qAt -c "$1"; }
    # A backup must never carry these: the restore's role cannot create the extension.
    no_ballast() { sqla "drop table if exists memory_ballast; drop extension if exists pg_prewarm" >/dev/null; }
    trap 'no_ballast || true; mail_off; push_off' EXIT
    mail_on; push_on
    dk up >/dev/null
    compose cp caddy:/data/caddy/pki/authorities/local/root.crt "$DIR/ca/root.crt" >/dev/null 2>&1
    dk manage prune_throttles --all | tail -1
    probe setup "${2:-webp-alpha}"
    # The database's peak must include a full shared_buffers, which little data never fills: a table to prewarm.
    sqla "create extension if not exists pg_prewarm; drop table if exists memory_ballast; create table memory_ballast as select i, repeat(md5(i::text), 20) as filler from generate_series(1, 250000) i" >/dev/null
    fresh() { # new containers, so that peaks start again
      compose up -d --force-recreate --wait db web caddy mail push >/dev/null 2>&1
      docker update --cpus 2 "${COMPOSE_PROJECT_NAME}-web-1" >/dev/null
      for c in db web caddy mail push; do
        limit=$(docker inspect -f '{{.HostConfig.Memory}}' "${COMPOSE_PROJECT_NAME}-$c-1")
        [ "$limit" = 0 ] || docker update --memory "$limit" --memory-swap "$limit" "${COMPOSE_PROJECT_NAME}-$c-1" >/dev/null
      done
      sqla "select pg_prewarm('memory_ballast')" >/dev/null
      dk manage prune_throttles --all | tail -1
    }
    peaks() {
      for c in web db caddy mail push; do
        docker exec "${COMPOSE_PROJECT_NAME}-$c-1" sh -c 'cd /sys/fs/cgroup; echo "$(cat memory.peak) $(cat memory.max) $(grep "^oom_kill " memory.events | cut -d" " -f2)"' |
          awk -v c="$c" '{printf "  %-5s peak %4d MiB, limit %s, processes killed %s\n", c, $1/1048576, ($2 == "max" ? "none" : int($2/1048576) " MiB"), $3}'
        docker inspect -f '        restarts {{.RestartCount}}, container OOM-killed: {{.State.OOMKilled}}' "${COMPOSE_PROJECT_NAME}-$c-1"
      done
    }
    status=0
    for workers in 2 3; do
      export GUNICORN_WORKERS=$workers WEB_MEM_LIMIT=$([ $workers = 2 ] && echo 800m || echo 1000m)
      echo "== $workers workers: three 2048 px uploads and a 4096 px publish at once"
      fresh
      ( sleep 3; dk job expire > "$DIR/memory-job.txt" 2>&1 ) &
      probe mix 8 || status=1
      wait
      grep -c -E 'Expired [0-9]+ order|Expired [0-9]+ custom|Pruned [0-9]+ rate' "$DIR/memory-job.txt" | sed 's/^/  expiry job commands that ran: /'
      peaks
      echo "== $workers workers: a 4096 px publish for every worker at once, and three transparent WebP uploads"
      fresh
      probe burst "$workers" 6 || status=1
      peaks
    done
    no_ballast
    echo "== the five-minute job's commands, and a backup, each in one container"
    compose run --rm -T cli sh -c 'for c in expire_orders expire_custom_requests prune_throttles prune_push prune_email prune_sessions; do python manage.py $c >/dev/null || exit 1; done; cat /sys/fs/cgroup/memory.peak' |
      awk '{printf "  job peak %d MiB\n", $1/1048576}'
    compose run --rm -T tools sh -c 'backup-set.sh >/dev/null && cat /sys/fs/cgroup/memory.peak' | tail -1 |
      awk '{printf "  backup peak %d MiB\n", $1/1048576}'
    exit $status ;;
  logs)
    # What reaches the logs: a 500 and a database outage are recorded, and no secret that came with a request is.
    load; guard
    S=$(( RANDOM * RANDOM )); PWM="PWMARK$S"; QM="QMARK$S"; AM="AMARK$S"; RM="RMARK$S"
    NULL=/dev/null; command -v cygpath >/dev/null && NULL=NUL  # curl.exe does not know /dev/null
    curl_() { curl -sS --ssl-no-revoke --cacert "$DIR/ca/root.crt" "$@"; }
    BASE="https://localhost:$HTTPS_PORT"
    admin_sql() { docker exec "${COMPOSE_PROJECT_NAME}-db-1" psql -U "$PG_ADMIN_USER" -d "$POSTGRES_DB" -qAt -c "$1"; }
    since=$(date -u +%Y-%m-%dT%H:%M:%SZ)
    echo "-- requests carrying a password, a query, a bearer token and a refresh token"
    curl_ -o "$NULL" -w "login %{http_code}\n" -X POST -H 'Content-Type: application/json' -d "{\"email\":\"nobody@example.test\",\"password\":\"$PWM\"}" "$BASE/api/auth/login/"
    curl_ -o "$NULL" -w "refresh %{http_code}\n" -X POST -H 'Content-Type: application/json' -d "{\"refresh\":\"$RM\"}" "$BASE/api/auth/refresh/"
    curl_ -o "$NULL" -w "search %{http_code}\n" -H "Authorization: Bearer $AM" "$BASE/api/products/?search=$QM"
    echo "-- a server error: the server's role loses the right to read one table"
    admin_sql "REVOKE SELECT ON catalog_category FROM dastkar_app"
    curl_ -i -H "Authorization: Bearer $AM" "$BASE/api/catalog/categories/?q=$QM" > "$DIR/last-500.txt" || true
    head -1 "$DIR/last-500.txt"; tail -1 "$DIR/last-500.txt"; echo
    dk roles   # the rights come back
    echo "-- the database is down"
    docker compose -p "$COMPOSE_PROJECT_NAME" --env-file "$ENV_FILE" -f "$(win "$here")/compose.yml" stop db > /dev/null 2>&1
    curl_ -o "$NULL" -w "health %{http_code}\n" "$BASE/api/health/"
    curl_ -o "$NULL" -w "login %{http_code}\n" -X POST -H 'Content-Type: application/json' -d "{\"email\":\"x@example.test\",\"password\":\"$PWM\"}" "$BASE/api/auth/login/"
    docker compose -p "$COMPOSE_PROJECT_NAME" --env-file "$ENV_FILE" -f "$(win "$here")/compose.yml" up -d --wait db > /dev/null 2>&1
    sleep 2; curl_ -o "$NULL" -w "health after it returns %{http_code}\n" "$BASE/api/health/"
    echo "-- the application is down (what a backup does for a while)"
    docker stop "${COMPOSE_PROJECT_NAME}-web-1" > /dev/null
    curl_ -i "$BASE/api/health/" | grep -i -E "^HTTP|retry-after|code" ; echo
    docker start "${COMPOSE_PROJECT_NAME}-web-1" > /dev/null; sleep 12
    curl_ -o "$NULL" -w "health after it returns %{http_code}\n" "$BASE/api/health/"
    echo "-- what the logs hold (since $since)"
    all="$DIR/logs-check.txt"
    for c in web caddy db; do docker logs --since "$since" "${COMPOSE_PROJECT_NAME}-$c-1" 2>&1; done > "$all"
    for m in "$PWM" "$QM" "$AM" "$RM"; do echo "marker $m found in logs: $(grep -c "$m" "$all")"; done
    echo "tracebacks: $(grep -c '^Traceback' "$all"); django.request errors: $(grep -c 'ERROR django.request' "$all"); 'could not be reached': $(grep -c 'could not be reached' "$all"); statements echoed by the database: $(grep -c 'STATEMENT:' "$all")"
    grep -m1 "permission denied for table catalog_category" "$all" | cut -c1-160 || true
    rm -f "$all" ;;
  e2e)
    # One of the existing end-to-end scripts, through the proxy, as the restricted database role.
    load; guard
    script=${2:?e2e script, e.g. security_e2e.py}
    dk manage prune_throttles --all | tail -1
    compose run --rm -T $(e2e) -v "$DIR/ca:/ca:ro" -v "$DIR/secrets/pw.txt:/pw.txt:ro" -e SSL_CERT_FILE=/ca/root.crt \
      -e "E2E_BASE=https://caddy:$HTTPS_PORT/api/" cli python "e2e/$script" /pw.txt ;;
  proxy)
    # Four containers alive at once, so each has an address of its own, trusting only the rehearsal's certificate authority.
    load; guard
    probes=(rh-probe-a rh-probe-b rh-probe-c rh-probe-d)
    trap 'docker rm -f "${probes[@]}" >/dev/null 2>&1' EXIT
    for name in "${probes[@]}"; do
      compose run -d --no-deps -T $(e2e) --name "$name" -v "$DIR/ca:/ca:ro" -e SSL_CERT_FILE=/ca/root.crt -e HTTPS_PORT -e HTTP_PORT cli sleep 1800 >/dev/null
    done
    docker inspect -f '{{.Name}} {{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' "${probes[@]}"
    dk manage prune_throttles --all | tail -1  # an address may have been used by an earlier run (limits last an hour)
    status=0
    docker exec rh-probe-a python e2e/proxy_e2e.py main || status=1
    docker exec rh-probe-b python e2e/proxy_e2e.py sizes || status=1
    docker exec rh-probe-c python e2e/proxy_e2e.py fresh || status=1
    docker exec rh-probe-d python e2e/proxy_e2e.py parallel || status=1
    exit $status ;;
  *) echo "unknown command" >&2; exit 1 ;;
esac
