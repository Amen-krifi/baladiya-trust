#!/usr/bin/env sh
set -eu

if [ "${USE_SQLITE_FOR_TESTS:-False}" != "True" ]; then
    echo "Waiting for PostgreSQL at ${POSTGRES_HOST:-postgres}:${POSTGRES_PORT:-5432}..."
    python - <<'PY'
import os
import sys
import time
import psycopg

host = os.environ.get("POSTGRES_HOST", "postgres")
port = int(os.environ.get("POSTGRES_PORT", "5432"))
dbname = os.environ.get("POSTGRES_DB", "baladiya_trust")
user = os.environ.get("POSTGRES_USER", "baladiya_user")
password = os.environ.get("POSTGRES_PASSWORD", "")

for attempt in range(1, 31):
    try:
        with psycopg.connect(
            host=host,
            port=port,
            dbname=dbname,
            user=user,
            password=password,
            connect_timeout=3,
        ):
            print("PostgreSQL is ready.")
            sys.exit(0)
    except Exception as exc:
        print(f"Attempt {attempt}/30: waiting for PostgreSQL ({exc})")
        time.sleep(2)

print("PostgreSQL did not become ready in time.", file=sys.stderr)
sys.exit(1)
PY
fi

echo "Applying database migrations..."
python manage.py migrate --noinput

exec "$@"
