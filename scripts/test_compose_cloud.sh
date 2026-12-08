#!/usr/bin/env bash
# Etapa 1 do plano do cloud: confere a pilha deploy/compose.cloud.yml localmente, sem túnel.
#   - nenhum serviço publica porta (docker compose config);
#   - sobe db + app com MOODUO_AMBIENTE=producao e confere /health = 200 (de dentro do container);
#   - grava uma imagem do Site no volume, recria o container do app e confere que a imagem continua lá.
# Usa um projeto e um arquivo .env descartáveis (senhas aleatórias, nunca impressas). Não toca a pilha de desenvolvimento.
set -euo pipefail
cd "$(dirname "$0")/.."
PROJETO="mooduo-cloud-teste-$$"
ENVF="$(mktemp)"
trap 'docker compose -p "$PROJETO" -f deploy/compose.cloud.yml --env-file "$ENVF" down -v --remove-orphans >/dev/null 2>&1 || true; rm -f "$ENVF"' EXIT
aleatorio() { python -c "import secrets;print(secrets.token_urlsafe(24))"; }
{
  echo "POSTGRES_PASSWORD=$(aleatorio)"
  echo "MOODUO_DB_PASSWORD=$(aleatorio)"
  echo "MOODUO_SECRET_KEY=$(aleatorio)"
  echo "MOODUO_ADMIN_PASSWORD=$(aleatorio)"
  echo "TUNNEL_TOKEN=descartavel-sem-valor-real"
} > "$ENVF"
DC=(docker compose -p "$PROJETO" -f deploy/compose.cloud.yml --env-file "$ENVF")

echo "1/4 config: nenhum ports:"
CFG="$("${DC[@]}" config)"
if printf '%s\n' "$CFG" | grep -qE '^\s*ports:'; then echo "FALHOU: há ports: no compose cloud"; exit 1; fi

echo "2/4 subindo db + app (sem cloudflared)"
"${DC[@]}" up -d --build db app >/dev/null

echo "3/4 /health"
ok=0
for _ in $(seq 1 40); do
  if "${DC[@]}" exec -T app python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8080/health', timeout=2).status == 200 else 1)" 2>/dev/null; then ok=1; break; fi
  sleep 3
done
[ "$ok" = 1 ] || { echo "FALHOU: /health não respondeu 200"; "${DC[@]}" logs app | tail -30; exit 1; }
amb="$("${DC[@]}" exec -T app printenv MOODUO_AMBIENTE | tr -d '\r')"
[ "$amb" = "producao" ] || { echo "FALHOU: MOODUO_AMBIENTE=$amb"; exit 1; }

echo "4/4 mídia do Site sobrevive a recriar o container"
marca="teste-$$.jpg"
"${DC[@]}" exec -T app sh -c 'mkdir -p "$MOODUO_SITE_MEDIA_DIR" && echo conteudo > "$MOODUO_SITE_MEDIA_DIR/'"$marca"'"'
"${DC[@]}" up -d --force-recreate --no-deps app >/dev/null
for _ in $(seq 1 40); do
  if "${DC[@]}" exec -T app true 2>/dev/null; then break; fi; sleep 2
done
"${DC[@]}" exec -T app sh -c 'test -f "$MOODUO_SITE_MEDIA_DIR/'"$marca"'"' || { echo "FALHOU: a mídia do Site sumiu ao recriar o container"; exit 1; }

echo "OK: sem ports:, /health 200 em produção, mídia do Site preservada"