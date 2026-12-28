# MCP – cadastros operacionais, lote 2

Dependência: PR #456 (contrato de Chat, isolamento e consentimento versionado). Esta expansão não modifica seu head nem publica em produção.

## Escopo

| Módulo | Cadastro | Campos editáveis |
|---|---|---|
| Cadastro de Produto | Marcas | nome |
| Cadastro de Produto | Linhas | nome |
| Cadastro de Produto | Categorias | nome, sequência |
| PDV Restaurante | Áreas do salão | nome, sequência |
| Mensagens | Tipos de atividade | nome, quantidade e unidade do prazo |

Cada cadastro oferece quatro operações, buscar, ler, criar e atualizar, totalizando 20 ferramentas novas em três módulos. A ferramenta antiga de consulta a tipos de atividade não muda. Nenhuma operação arquiva registros, altera preço, custo, fiscal, pagamentos, documentos, mesas/comandas, destinatários, automações ou direitos de acesso. O cadastro de categoria utiliza o ORM e seus hooks nativos de sincronização; não altera diretamente os pratos nem seus valores. Tipos de atividade usam a função nativa salvar_tipo, preservando configurações fora do contrato.

## Uso e fronteira de segurança

No Servidor MCP, gere os contratos do módulo com Somente leitura ou Todas. A empresa deve ter o módulo instalado e ativo. A geração inicial libera somente o usuário que a acionou, com os campos revisados; alterações posteriores de campos/usuários invalidam a versão consentida. Reconecte via OAuth com mcp:read ou mcp:write, conforme as operações escolhidas. Conexões manuais e antigas não recebem automaticamente as novas ferramentas.

A autorização verifica acesso do usuário (ACL do ORM e regras dos registros), empresa ativa, campo autorizado e revisão exata no consentimento. O registro global/padrão ou compartilhado de outra empresa fica fora das ferramentas diretas. O cadastro de tipo de atividade exige ainda a permissão nativa de configurar atividades. Não se libera SQL, introspecção, identificadores de outras empresas ou campos arbitrários. O filtro por nome também fica indisponível se o campo nome não estiver autorizado. Uma segunda criação MCP do mesmo nome na mesma empresa é rejeitada sob trava transacional da empresa/modelo; não há envio externo e não se promete exclusividade diante de outros fluxos concorrentes do ERP.

## Validação e próximos passos

- 7 testes de laboratório novos, mais os 8 testes do Chat, passaram localmente; Ruff verde.
- Testes PostgreSQL/HTTP adicionados: Gerar ferramentas, modo leitura/todas, OAuth e tools/call, criação/consulta/edição dos cinco cadastros, recusa de duplicação e de preço/empresa arbitrários, registros compartilhados, empresa estrangeira, configuração revogada e token revogado.
- CI ainda necessária; não é uma liberação de produção.

O inventário de 40 códigos de módulo conhecidos do gerador continua sendo uma matriz de capacidades estreitas. Estes contratos não equivalem a liberar todas as telas ou campos dos três módulos. Próximos recortes: CRM, vendas/compras/estoque e serviços por API de domínio; em seguida os módulos setoriais, ponto eletrônico com dados sensíveis separados; fiscal/financeiro/PDV e WhatsApp exigem contratos próprios com estados, aprovações e ledger. Não liberar tabela genérica ou efeitos financeiros como atalho.
