# Roda a suíte de testes do Mooduo dentro do Docker (Windows PowerShell)
#   PS C:\PROJETOS\mooduo> .\scripts\test.ps1
$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..")

docker compose up -d db
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

# A senha do Postgres vem do .env (o container já recebe MOODUO_ADMIN_DATABASE_URL pelo docker-compose).
docker compose run --rm --no-deps --build `
  app sh -c 'MOODUO_TEST_ADMIN_DATABASE_URL="$MOODUO_ADMIN_DATABASE_URL" exec python -m pytest -q "$@"' sh @args
exit $LASTEXITCODE
