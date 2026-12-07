# Compose de produção/demonstração na nuvem

Arquivo: `deploy/compose.cloud.yml` (não mexe no `docker-compose.yml` de desenvolvimento). Modelo de variáveis: `deploy/env.cloud.example` (sem valores).

## O que sobe
- `db` (PostgreSQL 16), `app` (Mooduo) e `cloudflared` (Cloudflare Tunnel). Sem `mailpit` e sem o receptor simulado `cloud`.
- **Nenhuma porta publicada no host**: o tráfego entra só pelo túnel. A rede `interna` (db + app) é `internal: true`; a rede `borda` (app + cloudflared) tem faixa fixa `172.31.250.0/28`, com o cloudflared em `.2` e o app em `.10`, para o app confiar no `CF-Connecting-IP` só dele (`MOODUO_PROXIES_CONFIAVEIS`).

## Travas já ligadas na demo
- `MOODUO_AMBIENTE=producao`, `MOODUO_AMBIENTE_FISCAL=homologacao` (nunca fala com a SEFAZ/ADN de produção), `MOODUO_COOKIE_SECURE=1`, `MOODUO_CSRF=bloquear`, `MOODUO_2FA_OBRIGATORIO_ADMIN=1`, `MOODUO_RELAY_INTERVAL_SECONDS=0`, `MOODUO_EMAIL_ENVIO_REAL=0`.
- Imagens do Site em `/app/data/site-media`, dentro do volume `mooduo_data`: sobrevivem a recriar o container.
- `/tmp` do app em tmpfs (o PEM temporário do certificado não fica em disco).

## Uso (no servidor, depois de criado)
```
cp deploy/env.cloud.example .env.cloud      # preencher só no servidor
docker compose -f deploy/compose.cloud.yml --env-file .env.cloud config    # confere: nenhum "ports:"
docker compose -f deploy/compose.cloud.yml --env-file .env.cloud up -d
```
Segredos (senhas, `MOODUO_SECRET_KEY`, `TUNNEL_TOKEN`) só no `.env.cloud` do servidor, nunca no repositório.

## Ainda depende do servidor / de decisões
Servidor, túnel, DNS, Cloudflare Access, backup externo, monitoramento e deploy por CI (Etapas 5 a 10 do plano). O receptor de sincronização e a autenticação do relay são da Etapa 11 e estão com outro trabalho (branch `agente/sistema/segredos-relay`).
