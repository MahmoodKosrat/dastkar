#!/bin/bash
# Disposable database and server for live tests, e2e scripts and emulator checks (Git Bash).
#   scripts/demo-env.sh up <suffix>      create dastkar_demo_<suffix>, migrate, create root@example.test
#   scripts/demo-env.sh server <suffix>  seed the catalog and run a server on port 8001 (foreground)
#   scripts/demo-env.sh probe <suffix> [shops] [products per shop]  seed, build a temporary marketplace, print measurements
#   scripts/demo-env.sh reset-throttles <suffix>  forget rate limits (they are in the database: a restart keeps them)
#   scripts/demo-env.sh down <suffix>    drop dastkar_demo_<suffix>
# Fail closed: every step names a dastkar_demo_* database, exports it, and runs
# backend/e2e/require_disposable.py (which asks PostgreSQL which database is really connected)
# before anything is migrated, seeded or run. The real database is never a valid target.
set -euo pipefail
export MSYS_NO_PATHCONV=1 PYTHONUTF8=1
action="${1:?up|server|down}"; suffix="${2:?suffix}"
[[ "$suffix" =~ ^[a-z0-9_]+$ ]] || { echo "REFUSED: bad suffix" >&2; exit 1; }
name="dastkar_demo_$suffix"
here="$(cd "$(dirname "$0")/.." && pwd)"
dir="$(cygpath -m "${DEMO_DIR:-${TEMP:-/tmp}/dastkar-demo-$suffix}")"  # C:/... form: Windows Python cannot read /c/...
real="$(docker exec dastkar-db-1 printenv POSTGRES_DB)"
dbuser="$(docker exec dastkar-db-1 printenv POSTGRES_USER)"
[ "$name" != "$real" ] || { echo "REFUSED: $name is the real database" >&2; exit 1; }
py="$here/backend/.venv/Scripts/python"
cd "$here/backend"
export POSTGRES_DB="$name" DJANGO_MEDIA_ROOT="$dir/media" DJANGO_PRIVATE_MEDIA_ROOT="$dir/private"
guard() { "$py" e2e/require_disposable.py; }

case "$action" in
  up)
    docker exec dastkar-db-1 createdb -U "$dbuser" "$name"
    mkdir -p "$dir/media" "$dir/private"
    "$py" -c "import secrets,sys;open(sys.argv[1],'w').write('Aa1-'+secrets.token_urlsafe(18))" "$dir/pw.txt"
    guard
    "$py" manage.py migrate | tail -1
    guard
    DJANGO_SUPERUSER_PASSWORD="$(cat "$dir/pw.txt")" "$py" manage.py createsuperuser --noinput \
      --email root@example.test --full_name Root --phone_number +9647500000000 | tail -1
    echo "ready: $name, password file $dir/pw.txt" ;;
  server)
    guard
    "$py" manage.py seed_catalog | tail -1
    "$py" manage.py seed_attributes | tail -1
    guard
    exec "$py" manage.py runserver 127.0.0.1:8001 --noreload ;;
  probe)
    guard
    "$py" manage.py seed_catalog | tail -1
    "$py" manage.py seed_attributes | tail -1
    guard
    "$py" e2e/perf_probe.py "${3:-60}" "${4:-50}" ;;
  reset-throttles)
    guard
    "$py" manage.py prune_throttles --all ;;
  down)
    docker exec dastkar-db-1 dropdb -U "$dbuser" "$name" ;;
  *) echo "unknown action" >&2; exit 1 ;;
esac
