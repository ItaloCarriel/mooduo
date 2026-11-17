#!/usr/bin/env bash
# Roda a suíte de testes dentro do Docker (Linux/macOS/WSL)
set -euo pipefail
cd "$(dirname "$0")/.."
docker compose up -d db
docker compose run --rm --no-deps --build \
  -e MOODUO_TEST_ADMIN_DATABASE_URL=postgresql://postgres:postgres@db:5432/postgres \
  app python -m pytest -q "$@"
