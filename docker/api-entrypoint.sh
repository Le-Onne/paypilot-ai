#!/bin/sh
# Start-up for the API container: load the data and build the docs index the
# first time (both are skipped when already done), then start the server.
set -e
cd /app

retry() {
  # retry <what> <command...>: the database and ChromaDB may still be starting.
  what="$1"; shift
  n=1
  until "$@"; do
    if [ "$n" -ge 20 ]; then
      echo "Giving up: $what failed 20 times." >&2
      exit 1
    fi
    echo "$what not ready yet (attempt $n), retrying in 3s..."
    n=$((n + 1))
    sleep 3
  done
}

if [ "${AUTO_SETUP:-true}" = "true" ]; then
  retry "Database seed" python scripts/seed_db.py --if-empty
  retry "Docs index" python scripts/build_index.py --if-empty
fi

exec "$@"
