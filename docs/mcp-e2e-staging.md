# MCP: teste ponta a ponta em staging (ChatGPT, Claude e Cursor)

Sempre em **staging**, nunca em produção. O servidor de staging precisa de:
- `MOODUO_MCP_ISSUER=https://<staging>` (PRM, `iss`, `WWW-Authenticate` e o Host conferido usam este valor);
- relay desligado ou `MOODUO_PAPEL_INSTALACAO=central` (`cloud_only`: fora da central o `/mcp` responde 404);
- `MOODUO_MCP_OAUTH_CALLBACKS`: por enquanto **só** o callback do ChatGPT, que já é embutido. Os callbacks do Claude e
  do Cursor ficam fora até o Italo decidir (Integrações I7). Para testá-los em staging, inclua-os nesta variável lá.

## 1. Script automático (chave manual)
1. Em Integrações › Conexões MCP › Nova, emita uma chave com perfil **Operacional**, leitura de Clientes e Catálogo,
   escrita de Catálogo e validade de 7 dias.
2. Rode:
   `MOODUO_MCP_E2E_URL=https://<staging>/mcp MOODUO_MCP_E2E_CHAVE=<chave> python scripts/mcp_e2e_staging.py`
3. Esperado: todas as linhas com OK. Depois, revogue a chave.

## 2. ChatGPT (OAuth)
1. Em Conectores › Adicionar, use a URL `https://<staging>/mcp`. O ChatGPT descobre o PRM e faz o OAuth com PKCE.
2. Faça login no ERP de staging e conceda. Confira na lista de conexões que a conexão OAuth foi criada.
3. Peça: "liste 3 clientes" (leitura) e "crie o produto E2E-1, só simule" (escrita com `simular`).
4. Peça para cancelar um pedido confirmado. Esperado: vem uma **proposta**, com o link `/integracoes/mcp/acoes/<id>`,
   e outro usuário aprova.

## 3. Claude (pendente da decisão do Italo)
Faça o mesmo fluxo do ChatGPT, com o callback do Claude incluído em `MOODUO_MCP_OAUTH_CALLBACKS` do staging.
Sem OAuth, use a chave manual com cabeçalho Bearer.

## 4. Cursor
Use `.cursor/mcp.json` com `{"url": "https://<staging>/mcp", "headers": {"Authorization": "Bearer <chave>"}}`. O OAuth
do Cursor espera a mesma decisão.

## Conferências comuns
- Em Requisições, toda chamada aparece com a ferramenta, o resultado e a duração, **sem valores**.
- Ferramentas fiscal, DF-e e configurações não aparecem.
- Excluir não existe: só arquivar.
