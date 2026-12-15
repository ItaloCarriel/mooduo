# Contribuindo com vários agentes no Mooduo

Quatro agentes trabalham no mesmo repositório e no mesmo computador (Comercial): **Sistema Mooduo**, **Claude**, **Cursor** e **ChatGPT/Codex**. Este documento evita os problemas que já aconteceram: trabalho grande sem commit na pasta principal, correções aplicadas por cima do trabalho de outro agente, branches divergindo do `main` e migrações com o mesmo número.

O resumo de uma página está em [`AGENTS.md`](../AGENTS.md).

## 1. Pastas

| Pasta | Para quê | Quem mexe |
|---|---|---|
| `C:\PROJETOS\mooduo` | pasta de execução: o Docker de produção é construído daqui | ninguém edita; fica em `main` |
| `C:\PROJETOS\mooduo-wt\<agente>-<tema>` | worktree de cada tarefa | só o agente dono |

A pasta principal fica sempre limpa (`git status` vazio) e em `main`. Para atualizar: `git -C C:\PROJETOS\mooduo pull --ff-only`.

## 2. Começar uma tarefa

```powershell
git -C C:\PROJETOS\mooduo fetch origin
git -C C:\PROJETOS\mooduo worktree add -b agente/<agente>/<tema> C:\PROJETOS\mooduo-wt\<agente>-<tema> origin/main
cd C:\PROJETOS\mooduo-wt\<agente>-<tema>
```

Nomes de agente: `sistema`, `claude`, `cursor`, `codex`. Exemplo: `agente/claude/pdv-caixa`.

## 3. Durante a tarefa

- Commits pequenos, com mensagem em pt-BR dizendo o que muda para o usuário.
- `git push -u origin agente/<agente>/<tema>` no fim de cada etapa. Trabalho só local se perde.
- Para trazer o `main`: na **sua** branch, ainda não compartilhada, use `git pull --rebase origin main`. Se outra pessoa já usa a branch, use `git merge origin/main`.
- Precisa corrigir um arquivo em que outro agente está trabalhando? Não edite o worktree dele. Faça a correção na sua branch e avise no PR; quem integrar resolve o conflito mantendo as duas mudanças.

## 4. Migrações

- Sempre crie um arquivo novo `NNNN_descricao.sql`. Nunca edite uma migração que já está no `main` (ela já rodou em produção).
- Antes de criar, confira o próximo número no `origin/main`:
  `python scripts/proxima_migracao.py mooduo_fatura`
- Se dois agentes criarem o mesmo número, quem fizer o merge depois renumera a sua (antes de ir para produção).

## 5. Levar para o `main`

1. `git fetch origin && git merge origin/main` na sua branch e resolva conflitos.
2. Rode os testes relacionados num banco isolado (abaixo) e compare com a linha de base.
3. Abra um PR para `main` com o resumo do que muda e dos testes.
4. Merge do PR (merge commit; sem `push --force` em `main`).
5. Apague a branch e o worktree: `git worktree remove C:\PROJETOS\mooduo-wt\<agente>-<tema>`.

## 6. Testes

Use um banco de teste com o nome do agente, nunca o banco de produção:

```powershell
docker run --rm --network mooduo_default -v ${PWD}:/app -w /app `
  -e MOODUO_TEST_ADMIN_DATABASE_URL -e MOODUO_TEST_DB_NAME=mooduo_test_<agente> `
  -e MOODUO_TEST_DB_USER -e MOODUO_TEST_DB_PASSWORD `
  -e MOODUO_SECRET_KEY=chave-so-do-teste <imagem-com-pytest> python -m pytest -q tests/test_xxx.py
```

`MOODUO_TEST_ADMIN_DATABASE_URL` é montada a partir do `.env` (não escreva a senha em lugar nenhum).
`MOODUO_TEST_DB_USER`/`MOODUO_TEST_DB_PASSWORD` (papel `mooduo_test`) ficam no `.env` de `C:\PROJETOS\mooduo`; todas
as worktrees usam o mesmo par. Os scripts (`scripts/test.ps1`, `test.sh`, `test_docker.sh`) leem o `.env` da pasta
onde rodam: numa worktree sem `.env`, exporte as duas variáveis antes (lidas do `.env` principal, sem exibir). Sem eles, ou com `mooduo_app`, o conftest para antes de conectar: o bootstrap
faz `ALTER ROLE` no papel usado e trocaria a senha do papel de produção.

**Senha do papel `mooduo_test` é uma só para todas as worktrees.** O papel existe uma vez no servidor e o bootstrap
de cada sessão faz `ALTER ROLE mooduo_test PASSWORD ...` com o `MOODUO_TEST_DB_PASSWORD` que recebeu. Use sempre o
valor do `.env` de `C:\PROJETOS\mooduo`; não invente outro na sua worktree. Trocar a senha enquanto outra worktree
roda a suíte derruba as conexões novas dela (o pool reconecta com a senha antiga e falha). A senha não pode ter espaço,
aspas, barra invertida nem quebra de linha: o conftest recusa antes de conectar.


### CI no GitHub

O workflow `.github/workflows/ci.yml` roda em todo push no `main` e em todo PR: `lint` (ruff) e `testes` (num PostgreSQL 16 descartável do runner, com valores de teste que não são senha de nada). Os testes rodam em 4 grupos paralelos (`testes 1/4` a `testes 4/4`); no PR só os afetados pelo diff (`scripts/ci_testes_afetados.py`), no push para o `main` a suíte inteira. O job `testes` junta os grupos.

- **Ele ainda é informativo** (decisão de 24/11/2026 em `docs/PADROES.md`): o `main` tem falhas herdadas, então os dois jobs ficam vermelhos até elas serem corrigidas. Isso é esperado e não é erro de configuração do CI.
- **Onde ver o que falhou:** abra a execução em *Actions* e role até o **resumo** (Summary). Ele lista cada erro do ruff e cada teste que falhou, com a mensagem. O resumo dos testes fica no job `testes`, e o relatório completo nos artefatos `pytest-junit-g1` a `pytest-junit-g4` (um por grupo). As anotações do GitHub mostram só 10 itens por job, então não se baseie nelas.
- **Seu PR não pode piorar o CI:** compare a lista de falhas do seu PR com a da última execução do `main`. Falha nova é sua.
- **Proibido esconder falha:** não marque teste como `skip`/`xfail`, não tire teste do CI nem afrouxe o `ruff.toml` para o CI passar. Corrija o código ou o teste.
- Quando `lint` e `testes` passarem inteiros no `main`, liga-se a exigência dos dois checks antes do merge.

## 7. Rebuild do Docker (produção local)

Só a partir de `main` (ou da sua branch, avisando) em `C:\PROJETOS\mooduo`:

1. Backup do banco (`pg_dump -Fc`) em `C:\Users\comer\`.
2. Confira em `pg_stat_activity` que não há operação longa e que nenhum outro `docker build` está rodando.
3. Build e subida numa tag de release fixa (`MOODUO_IMAGEM=mooduo:prod-AAAAMMDD`), com o `checar-fiscal` antes do `up -d`: roteiro em `deploy/README.md`, seção "Tag da imagem". Nunca `docker compose up --build` com a tag padrão `mooduo:dev`: os testes dos worktrees usam o mesmo projeto do compose.
4. `curl http://127.0.0.1:8180/health`

Testes no Docker: `scripts\test.ps1` (ou `scripts/test.sh`), que usam a tag `mooduo:teste-<pasta>`. Rodando o compose à mão, defina antes `$env:MOODUO_IMAGEM = "mooduo:teste-<tema>"` e use `run -T --rm --no-deps`.

## 8. Interface

Siga os padrões que o Claude padronizou: views XML no estilo Odoo, `o-grid`, `o-inner-group`, `o-alert`, listas filtradas por `?f=`. Não altere `base.html`, CSS, `_arch.html` ou `_ui.html` sem combinar com o Claude.

## 9. Proibido

- `push --force` em `main` ou em branch de outro agente.
- `reset --hard`, `git clean`, `checkout -- .` ou `stash` no worktree de outro agente.
- Commitar `.env`, certificados, senhas ou tokens.
- Emitir NF-e de produção ou mexer no banco de produção durante testes.
