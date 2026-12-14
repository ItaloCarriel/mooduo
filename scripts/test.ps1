# Roda a suíte de testes do Mooduo dentro do Docker (Windows PowerShell)
#   PS C:\PROJETOS\mooduo> .\scripts\test.ps1
$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..")

# Papel só de teste (nunca mooduo_app): MOODUO_TEST_DB_USER/MOODUO_TEST_DB_PASSWORD do ambiente ou do .env.
# Passam ao container pelo nome (-e VAR), sem o valor na linha de comando.
foreach ($var in "MOODUO_TEST_DB_USER", "MOODUO_TEST_DB_PASSWORD") {
  if (-not [Environment]::GetEnvironmentVariable($var) -and (Test-Path .env)) {
    $linha = Get-Content -Encoding UTF8 .env | Where-Object { $_ -match "^$var=" } | Select-Object -Last 1
    if ($linha) { [Environment]::SetEnvironmentVariable($var, (($linha -split "=", 2)[1] -replace '^"(.*)"$', '$1' -replace "^'(.*)'$", '$1')) }
  }
  if (-not [Environment]::GetEnvironmentVariable($var)) {
    Write-Error "Defina $var no .env (papel de teste, ex.: mooduo_test). Os testes nao usam o papel de producao."
  }
}

# Tag própria dos testes (mooduo:teste-<pasta>): o --build daqui nunca reescreve a imagem da produção
# (mooduo:dev ou mooduo:prod-*). Para escolher outra: $env:MOODUO_IMAGEM = "mooduo:teste-<tema>".
if (-not $env:MOODUO_IMAGEM) {
  $tema = ((Split-Path -Leaf (Get-Location)) -replace '[^A-Za-z0-9_.-]', '-').ToLower()
  $env:MOODUO_IMAGEM = "mooduo:teste-$tema"
}
if ($env:MOODUO_IMAGEM -notmatch '^mooduo:teste-[a-z0-9_.-]+if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

# A senha do Postgres vem do .env (o container já recebe MOODUO_ADMIN_DATABASE_URL pelo docker-compose).
docker compose run --rm --no-deps --build -e MOODUO_TEST_DB_USER -e MOODUO_TEST_DB_PASSWORD `
  app sh -c 'MOODUO_TEST_ADMIN_DATABASE_URL="$MOODUO_ADMIN_DATABASE_URL" exec python -m pytest -q "$@"' sh @args
exit $LASTEXITCODE
) {
  Write-Error "MOODUO_IMAGEM=$($env:MOODUO_IMAGEM): os testes so usam tags mooduo:teste-<tema>, nunca a da producao."
}
Write-Host "Imagem dos testes: $($env:MOODUO_IMAGEM)"

docker compose up -d db
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

# A senha do Postgres vem do .env (o container já recebe MOODUO_ADMIN_DATABASE_URL pelo docker-compose).
docker compose run --rm --no-deps --build -e MOODUO_TEST_DB_USER -e MOODUO_TEST_DB_PASSWORD `
  app sh -c 'MOODUO_TEST_ADMIN_DATABASE_URL="$MOODUO_ADMIN_DATABASE_URL" exec python -m pytest -q "$@"' sh @args
exit $LASTEXITCODE
