# Conexões MCP no Mooduo

1. Um administrador instala **Conexões MCP** em **Apps**. O módulo não é instalado automaticamente.
2. Em **Módulos por empresa**, habilita **Conexões MCP** só nas empresas que devem integrá-lo.
3. Na tela **Conexões MCP**, emite uma credencial rotulada por integração, escolhendo responsável e validade. A chave é exibida uma vez. Não a envie no chat ou use na URL.
4. No cliente de IA que aceita configuração manual de **Streamable HTTP**, use a URL HTTPS confiável do ERP terminada em `/mcp` e o cabeçalho `Authorization: Bearer <chave>`.
5. Para retirar acesso, revogue a conexão, desabilite o módulo na empresa ou retire o vínculo do usuário à empresa. Rotação: revogue a antiga, emita outra e troque-a no cliente.

O endpoint negocia MCP JSON-RPC 2.0 (`initialize`) nas versões `2025-03-26`, `2025-06-18` e `2025-11-25`. Oferece `ping`, `tools/list` e `tools/call` por POST, aceita notificações com HTTP 202 sem corpo e não mantém sessão MCP. GET (stream SSE) e DELETE (encerramento de sessão) retornam HTTP 405; uma versão inválida no cabeçalho de protocolo retorna 400. Não há SSE ou OAuth. Clientes que exigem OAuth ou que não permitem configurar um cabeçalho Bearer ainda não são compatíveis. Não use o domínio público de um site de cliente para configuração.

Neste pacote, a única ferramenta é `buscar_produtos`: devolve nome e SKU de produtos ativos da empresa selecionada, sem registros de empresas relacionadas, contatos, credenciais, preço, campos arbitrários ou escrita. São aplicadas as permissões de leitura e as regras de registro do usuário responsável. Use um usuário com o menor conjunto de permissões adequado.

O banco guarda apenas o digest da chave, e ela nunca aparece na listagem administrativa. Não inclua cabeçalhos de autorização em logs de proxy. O módulo recusa origens de navegador, limita tamanho dos pedidos e volume por IP/conexão, e não retorna exceções da consulta ao modelo.

## Comparação com o módulo de referência no Odoo 19

Equivalentes entregues: instalação e habilitação explícitas, painel de conexões, emissão com token mostrado uma vez, revogação, JSON-RPC no `POST /mcp`, negociação da versão e catálogo limitado pelos escopos e permissões do usuário.

O pacote do Odoo também tem OAuth/PKCE, SSE legado, registro de ferramentas configuráveis, escrita sob regras, upload de documentos, rotinas, conexões remotas e telas de teste próprias. Eles não foram reproduzidos neste primeiro pacote. Isso exclui os modos de conexão que exigem OAuth e evita expor modelos arbitrários, gatilhos, dados de outros sistemas ou escrita por IA.

Exemplo de pedido HTTP depois de negociar a versão: cabeçalhos `Content-Type: application/json`, `Accept: application/json, text/event-stream`, `MCP-Protocol-Version: 2025-11-25` e `Authorization: Bearer <chave>`. Corpo:

```json
{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"buscar_produtos","arguments":{"busca":"cabo","limite":10}}}
```

## Exportação do catálogo

Na ficha de uma conexão válida, **Exportar ferramentas** baixa o JSON das
ferramentas que a conexão pode descobrir via tools/list, com as ACLs atuais
do responsável. O arquivo não inclui chave ou registros da empresa. O
painel orienta o administrador quando o módulo está instalado mas desligado
na empresa. Nenhuma alteração de configuração é feita ao abrir o painel.

A exportação não gera ferramentas novas. A referência SM Suporte também tem
gerador por modelo, catálogo configurável, permissões por ferramenta,
teste de conexão, auditoria, OAuth, recursos, prompts, dashboards, agentes,
WhatsApp, documentos e conexões remotas. Essas funções não estão incluídas
nesta mudança. O catálogo atual continua somente leitura para Produtos.

## Operação e configuração

O menu Operação reúne conexões, emissão de chaves, validação de chave e
requisições. O teste valida a chave e o catálogo autorizado na empresa, sem
chamar ferramentas. O histórico mostra método, desfecho e data, sem
argumentos, respostas, IP ou credenciais. São exibidos até 30 dias; registros
mais antigos são removidos durante a atividade da empresa.
Em Configuração → Servidor, veja o caminho, transporte e versões suportadas.
Esta versão usa Bearer por conexão, não clientes OAuth.
