#!/usr/bin/env bash
# Roda a suíte de testes dentro do Docker (Linux/macOS/WSL)
set -euo pipefail
cd "$(dirname "$0")/.."
docker compose up -d db
# A senha do Postgres vem do .env (o container já recebe MOODUO_ADMIN_DATABASE_URL pelo docker-compose).
docker compose run --rm --no-deps --build \
  app sh -c 'MOODUO_TEST_ADMIN_DATABASE_URL="$MOODUO_ADMIN_DATABASE_URL" exec python -m pytest -q "$@"' sh "$@"
