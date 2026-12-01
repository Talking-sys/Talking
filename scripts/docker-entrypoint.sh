#!/bin/sh
# Run Alembic then the given command (default: python main.py serve).
# SKIP_MIGRATIONS=1 skips the schema step. Empty DATABASE_URL also skips.
set -e
cd /app

run_migrations() {
    if [ "${SKIP_MIGRATIONS:-0}" = "1" ]; then
        echo "[entrypoint] SKIP_MIGRATIONS=1 — not running alembic"
        return 0
    fi
    if [ -z "${DATABASE_URL:-}" ]; then
        echo "[entrypoint] DATABASE_URL empty — not running alembic"
        return 0
    fi
    echo "[entrypoint] alembic upgrade head"
    python -m alembic upgrade head
}

case "${1:-}" in
    python|python3|/usr/local/bin/python|/usr/local/bin/python3|"")
        run_migrations
        ;;
esac

if [ "$#" -eq 0 ]; then
    exec python main.py serve
fi
exec "$@"
