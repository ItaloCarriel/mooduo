# Ajuda contextual nas telas
Padrão visual aprovado em 26/12/2026. A mudança é somente de apresentação.

- Campos genéricos: o atributo help do XML ou model já resultava em title; agora é um ? separado do label. Sem JS, title continua funcionando. Não altera renderização do widget, dados, permissões ou validação.
- Formulários manuais: adicione data-context-help ao elemento descritivo somente quando o usuário possa entender e decidir com segurança sem o texto permanentemente visível. O texto original fica visível sem JS. O componente associa o botão ao rótulo, usa type=button e preserva IDs para aria-describedby.
- Configurações: lista explícita de 22 chaves com ajuda essencialmente descritiva. As demais (incluindo emissão, bloqueios, credenciais, privacidade, consequências fiscais e financeiras) ficam visíveis. Busca continua indexando o conteúdo.
- A ajuda abre por hover/foco e toque; fecha por Esc, segundo toque, clique fora ou saída de foco. Popup ajusta à viewport, inclusive dentro de dialog. Conteúdo vira texto, nunca innerHTML. O observador acompanha campos inseridos pela SPA.
- Não migrar automaticamente todo o-field-help / o-setting-help, muito menos o-muted. As 42 ocorrências auditadas foram revisadas; resultado conservador abaixo.

## Decisões por ocorrência (arquivo de origem)
Todos os 11 candidatos claros foram abrangidos; o texto de opções técnicas foi separado da restrição sobre valores existentes.
- Site: nome, slug, hierarquia, URL, redirecionamentos e descrição das imagens viram ajuda. Status atual, links, tamanho/formato do arquivo, avisos de publicação e erros continuam no formulário.
- Configurações: modo desenvolvedor, como alternar empresa e explicação da conta; identidade, usuários, módulos inativos, ambiente travado, herança e erros não mudam.
- Estoque: definições de custo médio e vencimento padrão / finalidade de motivo viram ajuda; devolução na tela correta, título a pagar, estorno de crédito e despesa continuam visíveis.
- Financeiro: sugestão de como pagar vira ajuda; residual e texto dinâmico de conta, PDF armazenado e vínculo não mudam.
- Fiscal: explicação do grupo transp vai para ajuda; obrigação de transporte e dados fiscais da nota original permanecem visíveis.
- MCP: endpoint, teste sem chamada à ferramenta, explicação de busca viram ajuda. Escopos, autorização, consentimento, gravação direta, limites de fotos e permissões por usuário continuam visíveis.
- Studio: opções e dinâmica de nova linha viram ajuda; regra de domínio vazio (vale para todos), ajuda dinâmica de checklist, campos e wizard permanecem visíveis, pois não há classificação de impacto. O detalhe expandível de código continua. Não alterar rubrica, arquivo guardado ou status de domínio.
- Chat: manter distinção privado/público, por impacto na visibilidade das mensagens.
- Os oito casos de manutenção explícita do relatório não foram convertidos. Parte dos 23 casos mistos pode ser convertida com segurança e foi separada como acima; os restantes não foram escondidos por risco de confundir estado e consequência. Nenhuma supressão de texto crítico.

## Validação
Executar a suíte CI normal e script scripts/validar_ajuda_contextual.py em ambiente com playwright/Chromium. O script renderiza o template Jinja real do estoque sobre moldura mínima, usa dados fictícios, CSS real e componente real, simula também o markup genérico e de configuração; não inicia ERP/PostgreSQL nem chama serviços. Sem dados reais.
