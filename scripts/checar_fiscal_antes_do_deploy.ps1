# Passo obrigatório do deploy, DEPOIS do build e ANTES do `up -d`: confere a matriz de versões fiscal e os XSD oficiais
# no ambiente real (imagem nova + .env de produção, inclusive MOODUO_FISCAL_MATRIZ, se definido).
# Saída diferente de 0 = o deploy NÃO acontece: não rode o `up -d`; o container antigo segue no ar.
# Usa a imagem de MOODUO_IMAGEM (defina a tag candidata antes; ver deploy/README.md, seção "Tag da imagem").
# Sem banco, sem rede, sem SEFAZ, sem certificado. Não imprime segredos (o .env só é passado ao compose).
#
#   powershell -ExecutionPolicy Bypass -File scripts\checar_fiscal_antes_do_deploy.ps1
#   if ($LASTEXITCODE -ne 0) { throw "deploy cancelado" }
#   docker tag mooduo:candidato-<tema> mooduo:prod-AAAAMMDD; $env:MOODUO_IMAGEM = "mooduo:prod-AAAAMMDD"
#   docker compose --env-file C:\PROJETOS\mooduo\.env up -d --no-deps app
param([string]$EnvFile = "C:\PROJETOS\mooduo\.env")

if (-not $env:MOODUO_IMAGEM) { Write-Host "Aviso: MOODUO_IMAGEM vazia; conferindo a imagem padrao mooduo:dev." -ForegroundColor Yellow }
docker compose --env-file $EnvFile run --rm --no-deps -T app python -m mooduo checar-fiscal
$rc = $LASTEXITCODE
if ($rc -ne 0) {
    Write-Host "FISCAL: checar-fiscal terminou com $rc. Deploy CANCELADO: não rode o up -d." -ForegroundColor Red
    exit $rc
}
Write-Host "checar-fiscal ok: pode seguir com o up -d."
exit 0
