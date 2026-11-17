# Roda a suíte de testes do Mooduo dentro do Docker (Windows PowerShell)
#   PS C:\PROJETOS\mooduo> .\scripts\test.ps1
$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..")

docker compose up -d db
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

docker compose run --rm --no-deps --build `
  -e MOODUO_TEST_ADMIN_DATABASE_URL=postgresql://postgres:postgres@db:5432/postgres `
  app python -m pytest -q @args
exit $LASTEXITCODE
