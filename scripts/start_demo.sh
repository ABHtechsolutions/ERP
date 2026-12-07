#!/bin/sh
set -eu
cd "$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)"
foreground=0
if [ "${1-}" = '--foreground' ]; then
    foreground=1
    shift
fi
if [ "$#" -gt 1 ]; then
    printf '%s\n' "Usage: scripts/start_demo.sh [--foreground] [port]" >&2
    exit 2
fi
port=${1-8000}
case "$port" in
    ''|0*|*[!0-9]*|??????*) printf '%s\n' "Choose a port from 1024 to 65535." >&2; exit 2 ;;
esac
if [ "$port" -lt 1024 ] || [ "$port" -gt 65535 ]; then
    printf '%s\n' "Choose a port from 1024 to 65535." >&2
    exit 2
fi
instance=.demo/api
if [ "$port" != 8000 ]; then instance="$instance-$port"; fi
url="http://127.0.0.1:$port"
umask 077
mkdir -p .demo
if ! mkdir .demo/start.lock 2>/dev/null; then
    printf '%s\n' "Another demo start is in progress. If it was interrupted, check for a running start_demo.sh before removing .demo/start.lock." >&2
    exit 1
fi
trap 'rmdir .demo/start.lock' EXIT
trap 'exit 1' HUP INT TERM

if curl --noproxy '*' -sS --max-time 1 -o /dev/null "$url/" 2>/dev/null; then
    printf '%s\n' "Port $port already has an HTTP server. Check $url/demo or choose a different port." >&2
    exit 1
fi

if [ -f "$instance.pid" ]; then
    read -r pid < "$instance.pid"
    case "$pid" in
        ''|0|*[!0-9]*) printf '%s\n' "Invalid $instance.pid. Inspect it before restarting." >&2; exit 1 ;;
    esac
    if kill -0 "$pid" 2>/dev/null; then
        printf '%s\n' "A process is already recorded. Check $url/demo or run scripts/stop_demo.sh $port first."
        exit 1
    fi
    rm -f "$instance.pid"
fi

if [ ! -f .env ] && { [ -z "${PORTAL_DATABASE_URL:-}" ] || [ -z "${PORTAL_MIGRATION_DATABASE_URL:-}" ] || [ -z "${PORTAL_JWT_SECRET:-}" ]; }; then
    if [ -n "${PORTAL_DATABASE_URL:-}${PORTAL_MIGRATION_DATABASE_URL:-}${PORTAL_JWT_SECRET:-}" ]; then
        printf '%s\n' "Set all three portal environment variables or configure them in .env." >&2
        exit 1
    fi
    python3 -m scripts.bootstrap_local_postgres
fi

if ! .venv/bin/python -c 'import fastapi, uvicorn, alembic, psycopg, sqlalchemy, dotenv, argon2, jwt, pydantic' >/dev/null 2>&1; then
    python3 -m venv .venv
    .venv/bin/python -m pip install -e '.[test]'
fi
export PORTAL_ENV=development PORTAL_DEMO_ENABLED=1
.venv/bin/python - <<'PY'
import os
from dotenv import load_dotenv
from sqlalchemy import create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.exc import OperationalError

load_dotenv(".env")
keys = ("PORTAL_DATABASE_URL", "PORTAL_MIGRATION_DATABASE_URL")
for key in keys:
    if not os.getenv(key):
        raise SystemExit(f"Set {key} in .env using the README.")
runtime, owner = (make_url(os.environ[key]) for key in keys)
for url in (runtime, owner):
    if url.drivername != "postgresql+psycopg" or url.host not in {"127.0.0.1", "localhost", "::1"} or url.database != "student_portal" or url.query:
        raise SystemExit("Use local student_portal PostgreSQL URLs without query parameters for the demo.")
if (runtime.host, runtime.port or 5432) != (owner.host, owner.port or 5432):
    raise SystemExit("Both database URLs must use the same PostgreSQL host and port.")
if runtime.username != "portal_app" or not owner.username or runtime.username == owner.username:
    raise SystemExit("Use portal_app at runtime and a different database owner for migrations.")
if len(os.getenv("PORTAL_JWT_SECRET", "").encode()) < 32:
    raise SystemExit("Set PORTAL_JWT_SECRET to a high-entropy value of at least 32 bytes in .env.")
for key, url in zip(keys, (runtime, owner)):
    engine = create_engine(url, connect_args={"connect_timeout": 3})
    try:
        with engine.connect():
            pass
    except OperationalError:
        raise SystemExit(f"Cannot connect using {key}. Start PostgreSQL and check the database, port and credentials in .env.") from None
    finally:
        engine.dispose()
PY

.venv/bin/python -m alembic upgrade head
.venv/bin/python -m scripts.seed_demo

set -- .venv/bin/python -m uvicorn app.main:create_app --factory --app-dir "$PWD" \
    --host 127.0.0.1 --port "$port" --no-proxy-headers

if [ "$foreground" -eq 1 ]; then
    printf '%s\n' "$$" > "$instance.pid"
    printf '%s\n' "Starting $url/demo. Keep this Terminal window open."
    rmdir .demo/start.lock
    trap - EXIT HUP INT TERM
    exec "$@"
fi

nohup "$@" </dev/null >"$instance.log" 2>&1 &
pid=$!
printf '%s\n' "$pid" > "$instance.pid"
attempt=0
until curl --noproxy '*' -fsS --max-time 2 "$url/health" >/dev/null 2>&1 &&
      curl --noproxy '*' -fsS --max-time 2 "$url/demo" >/dev/null 2>&1; do
    attempt=$((attempt + 1))
    if [ "$attempt" -ge 40 ] || ! kill -0 "$pid" 2>/dev/null; then
        kill "$pid" 2>/dev/null || true
        rm -f "$instance.pid"
        printf '%s\n' "The demo failed its startup checks. See $instance.log." >&2
        exit 1
    fi
    sleep 1
done
printf '%s\n' "Demo ready at $url/demo" "The initial demo password is in .demo/student-password."
