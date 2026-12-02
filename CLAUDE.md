# CLAUDE.md

Siga as regras de [AGENTS.md](AGENTS.md) (branch e worktree próprios, `main` só por PR, migrações com número conferido no `origin/main`).

## Revisão de código

- Antes de cada commit, e antes de dar uma tarefa de código por concluída, rode a skill `code-review` sobre o diff (nível padrão; não use `max` nem `ultra` sem pedido explícito).
- Corrija os problemas reais que ela apontar e rode-a de novo se houve mudanças relevantes.
- Não abra PR sem essa revisão.

## Higiene de conteúdo próprio (remove-ai-marks)

- Use a skill `remove-ai-marks` (plugin `anthropic-skills`) só para limpar metadados e marcas de IA de conteúdo **do próprio time**, como imagens, PDFs e textos gerados pela empresa.
- A skill é um cliente fino: a limpeza roda num serviço HTTP separado (`WATERMARKS_SERVICE_URL`, padrão `http://127.0.0.1:8765`). Antes de usar, confira `GET /health`. Se o serviço estiver fora do ar, avise e não limpe localmente.
- Não use a skill para apresentar texto gerado por IA como produção humana (propostas, relatórios ou materiais que o cliente espera escritos à mão).
