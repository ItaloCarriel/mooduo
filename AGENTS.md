# AGENTS.md — regras para agentes no Mooduo

Lido por Cursor, Claude (via CLAUDE.md), ChatGPT/Codex e Sistema Mooduo. Detalhes em [docs/CONTRIBUINDO-AGENTES.md](docs/CONTRIBUINDO-AGENTES.md).

1. **Uma branch e uma pasta por agente e por tarefa.** Branch `agente/<nome>/<tema>` (ex.: `agente/claude/pdv-caixa`), worktree em `C:\PROJETOS\mooduo-wt\<nome>-<tema>`:
   `git fetch origin && git worktree add -b agente/<nome>/<tema> C:\PROJETOS\mooduo-wt\<nome>-<tema> origin/main`
2. **`C:\PROJETOS\mooduo` é a pasta de execução**, fica em `main` e ninguém edita nela. Não commite, não faça stash, checkout, reset nem clean no worktree de outro agente.
3. **`main` só recebe por PR ou merge depois dos testes.** Nada de `push --force` em `main` nem em branch compartilhada. `git pull --rebase` só na sua própria branch, antes de publicá-la.
4. **Commits pequenos e frequentes**, com push da sua branch no fim de cada tarefa (trabalho só local se perde).
5. **Migrações:** sempre um arquivo novo, nunca edite uma antiga. Antes de criar, rode `python scripts/proxima_migracao.py <modulo>` (confere o `origin/main`) para não duplicar número com outro agente.
6. **Rebuild do Docker** da produção só a partir de `main` ou da sua branch, com backup do banco antes e `/health` depois, e sempre numa tag de release fixa (`MOODUO_IMAGEM=mooduo:prod-AAAAMMDD`, roteiro em `deploy/README.md`, seção "Tag da imagem"). Nunca dê build com a tag padrão `mooduo:dev`.
7. **Testes** em banco isolado (`MOODUO_TEST_DB_NAME=mooduo_test_<nome>`), nunca no banco de produção, e numa imagem própria (`MOODUO_IMAGEM=mooduo:teste-<tema>`; os `scripts/test.*` já definem). Compose à mão: `docker compose --env-file C:\PROJETOS\mooduo\.env run -T --rm --no-deps ...`, com segredos só pelo `--env-file`.
8. **UI segue os padrões do Claude:** views XML no estilo Odoo, `o-grid`, `o-inner-group`, `o-alert`, listas com `?f=`. Não altere `base.html`, CSS, `_arch.html` ou `_ui.html` sem combinar.
9. **Segredos** só no `.env` (fora do git). Nunca em código, commit, log ou chat.
