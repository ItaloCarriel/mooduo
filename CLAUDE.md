# CLAUDE.md

Siga as regras de [AGENTS.md](AGENTS.md) (branch e worktree próprios, `main` só por PR, migrações com número conferido no `origin/main`).

## Revisão de código

- Antes de cada commit, e antes de dar uma tarefa de código por concluída, rode a skill `code-review` sobre o diff (nível padrão; não use `max` nem `ultra` sem pedido explícito).
- Corrija os problemas reais que ela apontar e rode-a de novo se houve mudanças relevantes.
- Não abra PR sem essa revisão.

## Docker

- Ao mexer em `Dockerfile`, `docker-compose.yml`, `Makefile` ou `docker/`, use a skill `docker-compose-patterns` (e `docker-build-strategies` para build).
- Antes de qualquer comando destrutivo do Docker (`down -v`, `system prune`, remover volumes ou imagens), use a skill `docker-destructive-guardrails` e confirme com o usuário.
- Rebuild do ambiente segue a regra 6 do `AGENTS.md`: só a partir de `main` ou da sua branch, com backup do banco antes e `/health` depois.
