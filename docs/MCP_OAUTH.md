# Conectar uma IA ao MCP do Mooduo

1. Em **Configurações → Usuários e Empresas → Módulos por empresa**, confirme que **Conexões MCP** está habilitado na empresa.
2. No criador de plugins do ChatGPT, informe a origem HTTPS da instalação seguida de `/mcp` (por exemplo, `https://homologacao.mooduo.com.br/mcp`) e selecione **OAuth**. Use a descoberta automática e o registro dinâmico.
3. Se a tela pedir login, entre no Mooduo na nova aba, confirme a empresa ativa, volte e clique em **Continuar**. Confira o domínio de destino e o nome da empresa antes de autorizar.
4. A ferramenta **buscar_produtos** consulta nomes e SKUs de produtos ativos da empresa autorizada, de acordo com a permissão do usuário. Não há escrita ou acesso automático a outras empresas.
5. Para cancelar, remova a conexão no cliente ou peça a um administrador para revogar a conexão OAuth em **Conexões MCP → Operação → Conexões**.

A integração preserva as chaves manuais existentes. O fluxo usa PKCE S256 e retorna o emissor na resposta OAuth (RFC 9207). O prazo do código é de cinco minutos; cada código é de uso único. O token de acesso dura uma hora. O token de renovação é rotacionado e o vínculo dura até 30 dias. A revogação impede próximas chamadas e renovações.

O padrão aceita apenas o callback estável publicado pelo ChatGPT. Para outro cliente, o operador pode informar a URL HTTPS exata, separada por vírgula em `MOODUO_MCP_OAUTH_CALLBACKS`, depois de confirmar seu domínio e titularidade. Sem curingas, sem baixar documentos de URLs fornecidas pelo cliente. Não acrescente um callback só para fazer o fluxo avançar. A origem pública canônica é a variável de instalação `MOODUO_MCP_OAUTH_ISSUER` (somente origem HTTPS, sem caminho, porta, credenciais ou parâmetros). Vazia mantém o domínio legado `https://app.mooduo.com.br`. Em homologação configure `MOODUO_MCP_OAUTH_ISSUER=https://homologacao.mooduo.com.br`; cada cliente deve usar seu domínio próprio. Passe a variável ao container e recrie somente o aplicativo após validar a imagem. O banco, o módulo MCP e as permissões devem pertencer à instalação indicada; o domínio jamais é inferido do cabeçalho Host.

Antes de cadastrar um novo app, confira os dois documentos `/.well-known/oauth-protected-resource/mcp` e `/.well-known/oauth-authorization-server`: recurso, emissor e URLs de autorização/token devem apontar exclusivamente para a origem do ambiente. Use um novo vínculo OAuth ao mudar de domínio, sem copiar tokens anteriores. O registro dinâmico e os tokens OAuth de outro recurso não funcionam na nova origem, mesmo se houver cópia do banco; as chaves manuais não ganham permissões nem são alteradas.

A descoberta usa os endpoints públicos padrão e não expõe dados de empresa. A integração não registra parâmetros/resultados de ferramentas, tokens de acesso ou senhas no histórico. As credenciais manuais, as permissões de Produtos e a ativação por empresa continuam valendo.
