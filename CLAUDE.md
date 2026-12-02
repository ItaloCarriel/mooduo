# CLAUDE.md

Siga as regras de [AGENTS.md](AGENTS.md) (branch e worktree próprios, `main` só por PR, migrações com número conferido no `origin/main`).

## Revisão de código

- Antes de cada commit, e antes de dar uma tarefa de código por concluída, rode a skill `code-review` sobre o diff (nível padrão; não use `max` nem `ultra` sem pedido explícito).
- Corrija os problemas reais que ela apontar e rode-a de novo se houve mudanças relevantes.
- Não abra PR sem essa revisão.
