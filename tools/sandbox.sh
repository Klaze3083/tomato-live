#!/usr/bin/env bash
# One isolated, disposable run. No local or hosted .env files are needed.
set -euo pipefail
cd "$(dirname "$0")/.."
mode=${1:-test}
if (($#)); then shift; fi
case "$mode" in test|probe|demo|load|serve) ;; *) echo "Use test, probe, demo, load or serve" >&2; exit 2;; esac
uv sync --locked
export PATH="$PWD/.venv/bin:$PATH"
unset OPENAI_API_KEY OPENAI_MODEL PGHOSTADDR PGSERVICE
random_value() { python -c 'import secrets; print(secrets.token_urlsafe(36))'; }
POSTGRES_PASSWORD=$(random_value)
export POSTGRES_PASSWORD
container=$(docker run --rm -d -e POSTGRES_PASSWORD -p 127.0.0.1::5432 postgis/postgis:17-3.5)
cleanup() {
    if [[ -n ${server:-} ]]; then kill "$server" 2>/dev/null || true; wait "$server" || true; fi
    docker stop "$container" >/dev/null
}
trap cleanup EXIT
port=$(docker port "$container" 5432/tcp)
export PGHOST=127.0.0.1 PGPORT="${port##*:}" PGUSER=postgres PGPASSWORD="$POSTGRES_PASSWORD"
for i in {1..60}; do
    if pg_isready -q -t 1; then break; fi
    sleep 1
done
createdb tomato_sandbox
export PGDATABASE=tomato_sandbox
export DATABASE_URL="postgresql://postgres:$PGPASSWORD@127.0.0.1:$PGPORT/$PGDATABASE"
if [[ "$mode" == test ]]; then
    TEST_DATABASE_URL="$DATABASE_URL" python -m pytest -q "$@"
    exit
fi
for f in sql/[0-9]*.sql; do psql -q -v ON_ERROR_STOP=1 -f "$f"; done
for key in JWT_SECRET PAYMENT_WEBHOOK_SECRET PROBE_TOKEN OUTBOX_RECOVERY_TOKEN; do
    export "$key=$(random_value)"
done
export EVAL_ENABLED=true DISPATCH_RADIUS_M=5000
if [[ "$mode" == serve ]]; then python -m tools.local; exit; fi
base=http://127.0.0.1:8080
python -m tools.local &
server=$!
for i in {1..30}; do
    sleep 0.5
    kill -0 "$server"
    if curl -fs "$base/health" >/dev/null; then break; fi
done
kill -0 "$server"
python tools/check_contract.py "$base"
case "$mode" in
    probe) python tools/probe.py "$base" ;;
    demo) python tools/tomato_sim.py --url "$base" --demo ;;
    load) python tools/tomato_sim.py "$@" --url "$base" ;;
esac
if [[ "$mode" != probe ]]; then psql -v ON_ERROR_STOP=1 -f sql/audit.sql; fi
