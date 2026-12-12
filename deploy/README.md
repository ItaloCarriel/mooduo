# Compose de produção/demonstração na nuvem

Arquivo: `deploy/compose.cloud.yml` (não mexe no `docker-compose.yml` de desenvolvimento). Modelo de variáveis: `deploy/env.cloud.example` (sem valores).

## O que sobe
- `db` (PostgreSQL 16), `app` (Mooduo), `proxy` (nginx de borda) e `cloudflared` (Cloudflare Tunnel). Sem `mailpit` e sem o receptor simulado `cloud`.
- **Nenhuma porta publicada no host**: o tráfego entra só pelo túnel. A rede `interna` (db + app) é `internal: true`; a rede `borda` (app + proxy + cloudflared) tem faixa fixa `172.31.250.0/28`, com o cloudflared em `.2`, o proxy em `.3` e o app em `.10`, para o app confiar no `CF-Connecting-IP` só dele (`MOODUO_PROXIES_CONFIAVEIS`).

## Página de falha (502/503/504)
Quando o app reinicia num deploy, quem responde é o `proxy`, com a página estática de `deploy/erro/502.html`
(mesmo visual das páginas de erro do app, gerada de `mooduo/web/paginas_erro.py`; recarrega sozinha a cada
10 segundos até o sistema voltar). Sem o proxy, o túnel falava direto com o app e o 502 era o padrão da
Cloudflare.

**Passo manual único no servidor/Cloudflare** (o túnel é gerenciado pelo painel, com token): no Cloudflare
Zero Trust → Networks → Tunnels → túnel do Mooduo → Public Hostname de `app.mooduo.com.br`, trocar o
Service de `http://app:8080` para `http://proxy:8080` e salvar. Antes disso, seguir o roteiro de deploy
abaixo, que roda a checagem fiscal antes de subir a pilha nova. Enquanto o Service apontar para
`app:8080`, a página de falha não aparece.

## Travas já ligadas na demo
- `MOODUO_AMBIENTE=producao`, `MOODUO_AMBIENTE_FISCAL=homologacao` (nunca fala com a SEFAZ/ADN de produção), `MOODUO_COOKIE_SECURE=1`, `MOODUO_CSRF=bloquear`, `MOODUO_2FA_OBRIGATORIO_ADMIN=1`, `MOODUO_RELAY_INTERVAL_SECONDS=0`, `MOODUO_EMAIL_ENVIO_REAL=0`.
- Imagens do Site em `/app/data/site-media`, dentro do volume `mooduo_data`: sobrevivem a recriar o container.
- `/tmp` do app em tmpfs (o PEM temporário do certificado não fica em disco).

## Antes de cada deploy: checar-fiscal (obrigatório)
Depois do build/pull da imagem nova e antes de subir o app, confira a matriz de versões fiscal e os XSD oficiais no
ambiente real: imagem nova + `.env`, inclusive `MOODUO_FISCAL_MATRIZ`, se definido. **Se não terminar com 0, o deploy
não acontece**: não suba o app (o container antigo segue no ar) e chame o Fiscal. Sem banco, sem rede, sem SEFAZ.
- Instalação local: `scripts\checar_fiscal_antes_do_deploy.ps1`, que roda o comando abaixo e sai com o mesmo código.
  ```
  docker compose --env-file C:\PROJETOS\mooduo\.env run --rm --no-deps -T app python -m mooduo checar-fiscal
  ```
- Nuvem: no bloco abaixo, o `&&` impede o `up -d` quando a checagem falha.

Detalhes: `docs/fiscal/ETAPA1_PL010I.md`, seções "Rodada 2" e "Rodada 3".

## Uso (no servidor, depois de criado)
```
cp deploy/env.cloud.example .env.cloud      # preencher só no servidor
docker compose -f deploy/compose.cloud.yml --env-file .env.cloud config    # confere: nenhum "ports:"
docker compose -f deploy/compose.cloud.yml --env-file .env.cloud run --rm --no-deps -T app python -m mooduo checar-fiscal \
  && docker compose -f deploy/compose.cloud.yml --env-file .env.cloud up -d
```
Segredos (senhas, `MOODUO_SECRET_KEY`, `TUNNEL_TOKEN`) só no `.env.cloud` do servidor, nunca no repositório.

## Ainda depende do servidor / de decisões
Servidor, túnel, DNS, Cloudflare Access, backup externo, monitoramento e deploy por CI (Etapas 5 a 10 do plano). O receptor de sincronização e a autenticação do relay são da Etapa 11 e estão com outro trabalho (branch `agente/sistema/segredos-relay`).
