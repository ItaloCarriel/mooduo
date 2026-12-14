#!/usr/bin/env bash
# Roda a suíte de testes dentro do Docker (Linux/macOS/WSL)
set -euo pipefail
cd "$(dirname "$0")/.."
# Papel só de teste (nunca mooduo_app): MOODUO_TEST_DB_USER/MOODUO_TEST_DB_PASSWORD do ambiente ou do .env.
# Passam ao container pelo nome (-e VAR), sem o valor na linha de comando.
. scripts/_papel_teste.sh
# Tag própria dos testes (mooduo:teste-<pasta>): o --build abaixo não reescreve a imagem da produção.
. scripts/_imagem_teste.sh
docker compose up -d db
# A senha do Postgres vem do .env (o container já recebe MOODUO_ADMIN_DATABASE_URL pelo docker-compose).
docker compose run --rm --no-deps --build -e MOODUO_TEST_DB_USER -e MOODUO_TEST_DB_PASSWORD \
  app sh -c 'MOODUO_TEST_ADMIN_DATABASE_URL="$MOODUO_ADMIN_DATABASE_URL" exec python -m pytest -q "$@"' sh "$@"
