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

## Tag da imagem (produção x testes)
O `docker-compose.yml` usa `image: ${MOODUO_IMAGEM:-mooduo:dev}` nos serviços `app` e `cloud`. Como todo worktree roda
o compose no mesmo projeto (`mooduo`), um `docker compose run --build` de teste com a tag padrão reescrevia
`mooduo:dev`, a mesma tag da produção local. Em 14/12/2026 um build de teste trocou `mooduo:dev` por uma imagem com
código que não estava em produção. A partir de agora:

- **Testes:** sempre com uma tag `mooduo:teste-<tema>`. `scripts/test.ps1`, `scripts/test.sh`, `scripts/test_docker.sh`
  e `make test` já definem `MOODUO_IMAGEM=mooduo:teste-<pasta>` e recusam qualquer outra tag. Rodando o compose à mão:
  ```
  $env:MOODUO_IMAGEM = "mooduo:teste-<tema>"
  docker compose --env-file C:\PROJETOS\mooduo\.env run -T --rm --no-deps --build -e MOODUO_TEST_DB_NAME=mooduo_test_<tema> -e MOODUO_TEST_DB_USER -e MOODUO_TEST_DB_PASSWORD app python -m pytest -q <testes>
  ```
  Sem `MOODUO_IMAGEM`, não use `--build` nem `build`.
- **Produção (instalação local):** roda sempre com uma tag de release fixa, `mooduo:prod-AAAAMMDD` (com sufixo `-2`, `-3`
  se houver mais de um deploy no dia). `mooduo:dev` deixa de ser a tag da produção. Roteiro:
  ```
  cd C:\PROJETOS\mooduo-wt\sistema-deploy-main          # worktree em main, atualizado
  $env:MOODUO_IMAGEM = "mooduo:candidato-<tema>"
  $env:MOODUO_INSTALL_DEV = "0"
  docker compose --env-file C:\PROJETOS\mooduo\.env build app
  powershell -ExecutionPolicy Bypass -File scripts\checar_fiscal_antes_do_deploy.ps1   # usa a mesma MOODUO_IMAGEM
  if ($LASTEXITCODE -ne 0) { throw "deploy cancelado" }
  docker tag mooduo:candidato-<tema> mooduo:prod-AAAAMMDD
  $env:MOODUO_IMAGEM = "mooduo:prod-AAAAMMDD"
  $env:MOODUO_LOG_HOST_DIR = "C:\PROJETOS\mooduo\logs"   # logs da produção (ver "Logs da produção")
  docker compose --env-file C:\PROJETOS\mooduo\.env up -d --no-deps app
  ```
  Para o rollback, use a tag `prod-` anterior com o mesmo `up -d --no-deps app`, sem build. A variável do shell
  tem prioridade sobre o `.env`. Para um `up` sem a variável não voltar a `mooduo:dev`, grave a tag atual no `.env` de
  produção (`MOODUO_IMAGEM=mooduo:prod-AAAAMMDD`) a cada deploy. Essa mudança no `.env` é decisão do responsável pela produção.

### Checagem do Ponto depois da subida

Em instalações que devem oferecer Ponto, confira a origem local e depois a origem pública. Use a porta da instalação:

```powershell
python scripts/checar_ponto_deploy.py http://localhost:8180
```

A checagem exige `/health` saudável e redirecionamento ao login nas quatro rotas de Ponto. Ela não envia
credenciais nem registra ponto. Um 404 indica que a rota não está disponível na origem testada, mesmo
que o serviço esteja saudável. Não conclua a publicação do Ponto sem essa checagem e um teste autenticado
com usuário de teste; a checagem não confirma o build ativo, permissões, migrações ou dados de uma empresa.

### Logs da produção
O compose monta `${MOODUO_LOG_HOST_DIR:-./logs}` em `/app/logs`. O `./logs` é relativo à pasta de onde o `docker compose`
roda, então um deploy feito de um worktree gravava `app.log`/`errors.log` na pasta **desse worktree**: em 16/12/2026 os
logs da produção estavam espalhados por `sistema-deploy-main`, `claude-mcp-localhost` e outros, e sumiam junto com o
worktree removido depois do merge. Defina `MOODUO_LOG_HOST_DIR=C:\PROJETOS\mooduo\logs` na linha do roteiro acima para o
container de produção sempre gravar na mesma pasta. **Não ponha a variável no `.env`**: os testes rodam com esse mesmo
`--env-file` e passariam a escrever na pasta de logs da produção. Teste e desenvolvimento seguem com o `./logs` padrão;
um `up` de produção sem a variável volta a gravar na pasta do worktree, então confira o mount depois de cada deploy.
Para conferir: `docker inspect mooduo-app-1 --format '{{range .Mounts}}{{.Source}} -> {{.Destination}}{{println}}{{end}}'`
precisa mostrar `.../mooduo/logs -> /app/logs`.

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
