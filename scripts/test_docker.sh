#!/bin/sh
# Roda o pytest no Docker usando o código do diretório atual (sem rebuild da imagem), em um banco de teste
# próprio (mooduo_test_qa) para não colidir com outra execução da suíte no mesmo Postgres.
# Uso: sh scripts/test_docker.sh [args do pytest]
MSYS_NO_PATHCONV=1 docker compose run --rm --no-deps -v "$(pwd -W 2>/dev/null || pwd):/app" \
  -e MOODUO_TEST_DB_NAME=${QA_DB:-mooduo_test_qa} \
  app \
  sh -c 'pip install -q pytest-cov >/dev/null 2>&1; MOODUO_TEST_ADMIN_DATABASE_URL="$MOODUO_ADMIN_DATABASE_URL" exec python -m pytest -p no:cacheprovider "$@"' sh "$@"
