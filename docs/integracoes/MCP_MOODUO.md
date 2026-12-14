# MCP do Mooduo

O Mooduo expõe o endpoint `POST /mcp` usando o mesmo token de serviço `mdu_...`
usado pela API do aplicativo.

O catálogo é gerado automaticamente a partir dos modelos registrados dos módulos
instalados. Para cada modelo autorizado, o servidor publica ferramentas de:

- `search` e `read`;
- `create` e `write`, quando o usuário do token tem as permissões correspondentes.

As chamadas usam o ambiente do usuário do token, portanto continuam sujeitas às
ACLs, regras de registro, RLS e empresa do token. Campos secretos nunca entram no
catálogo. Exclusão física não é exposta pelo MCP; cadastros do Mooduo devem ser
arquivados pelas regras próprias do modelo.

O cliente deve chamar `initialize` e depois `tools/list`. A instalação de um
módulo e o reinício do aplicativo fazem seus modelos aparecerem automaticamente;
não é necessário cadastrar uma ferramenta por módulo.
