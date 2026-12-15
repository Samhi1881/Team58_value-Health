#!/usr/bin/env bash
# One-command local setup for ValueHealth Track A (macOS / Linux).
# Same steps as scripts/setup.ps1. Run from the repository root:  ./scripts/setup.sh
# Add --app to also build and start the API and UI containers. Does not delete the Docker volume.
set -euo pipefail

cd "$(dirname "$0")/.."
PY="${PYTHON:-python3}"

step() { printf '\n== %s ==\n' "$1"; }

command -v docker >/dev/null || { echo "Docker CLI not found. Install and start Docker first." >&2; exit 1; }
command -v "$PY" >/dev/null || { echo "$PY not found. Install Python 3.11+ (or set PYTHON=...)." >&2; exit 1; }

step "Start PostgreSQL"
docker compose up -d db

echo "Waiting for PostgreSQL health..."
for attempt in $(seq 1 30); do
  status="$(docker inspect --format='{{.State.Health.Status}}' valuehealth-postgres 2>/dev/null || true)"
  [ "$status" = "healthy" ] && break
  if [ "$attempt" -eq 30 ]; then
    docker compose logs db
    echo "PostgreSQL did not become healthy within 60 seconds." >&2
    exit 1
  fi
  sleep 2
done

# Idempotent schema, additive migrations and indexes, on fresh and existing volumes.
for file in sql/schema.sql \
            sql/migrations/001_add_bill_manager_note.sql \
            sql/migrations/002_seed_kickoff_policy_rules.sql \
            sql/indexes.sql; do
  step "Apply $file"
  docker compose exec -T db psql -v ON_ERROR_STOP=1 -U valuehealth -d valuehealth < "$file"
done

step "Generate deterministic synthetic seed data"
"$PY" scripts/generate_data.py
step "Create employee-grouped development/test split"
"$PY" scripts/split_data.py
step "Load seed data into PostgreSQL"
"$PY" scripts/load_data.py

if [ "${1:-}" = "--app" ]; then
  step "Build and start API and UI"
  GIT_COMMIT="$(git rev-parse --short HEAD 2>/dev/null || echo unknown)" docker compose up --build -d
fi

printf '\nSETUP COMPLETE\n'
echo "Start the app (if not started with --app): GIT_COMMIT=\$(git rev-parse --short HEAD) docker compose up --build -d"
echo "API docs: http://localhost:8000/docs   Version: http://localhost:8000/version   UI: http://localhost:8501"
