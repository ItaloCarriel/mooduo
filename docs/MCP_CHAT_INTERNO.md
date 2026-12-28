# MCP: Chat interno e inventário de contratos

Base auditada: 7fbbe7181cbc8b21bd61a3483610abeba1c2f37e.

## Configuração do Chat

No Servidor MCP, escolha **Mensagens e Chat** e gere Somente leitura ou Todas. A geração registra três contratos revisados, não acesso SQL genérico. Somente o administrador que gerou é marcado inicialmente; a administração das ferramentas mantém os campos e usuários liberados. Na autorização OAuth com escopo `mcp:read`, buscar e ler exigem participação na conversa da empresa ativa, incluindo canais públicos; o texto das mensagens não é liberado por padrão. Se necessário, habilite Conteúdo da mensagem na ferramenta de leitura e reconecte. Para enviar mensagem interna, use o modo Todas e autorize `mcp:write`. O envio não chama Meta, Evolution ou WAHA, não cria canais, não modifica mensagens e não envia anexos. O mesmo UUID `nonce` deve ser reenviado em uma repetição do mesmo envio; outro corpo ou conversa com o mesmo UUID é recusado. Não há ampliação automática de conexões antigas, e alterações de configuração exigem novo consentimento. Revogar acesso ou sair da conversa impede novas chamadas, inclusive repetições.

## Inventário do código (não representa instalação nem permissão de empresa)

O mapa estático contém **39 módulos com projeções fixas de consulta**, distribuídos assim:

- Projeções ORM (31): mooduo_clientes, mooduo_fatura, mooduo_estoque, mooduo_locacao, mooduo_financeiro, mooduo_settings, mooduo_email, mooduo_frete, mooduo_pos_restaurant, mooduo_core, mooduo_dfe, mooduo_entrada, mooduo_escrituracao, mooduo_fiscal_br, mooduo_infinitepay, mooduo_loja_roupas, mooduo_mensagens, mooduo_oficina, mooduo_petshop, mooduo_pos_base, mooduo_pos_retail, mooduo_service, mooduo_sync, mooduo_website, mooduo_whatsapp, mooduo_barbearia, mooduo_salao, mooduo_refrigeracao, mooduo_food99, mooduo_3d, mooduo_entregas.
- Projeções técnicas limitadas (5): mooduo_mcp, mooduo_studio, mooduo_sync_receptor, mooduo_ecommerce, mooduo_whatsapp_evolution.
- Status de entrega (3): mooduo_entrega_99, mooduo_entrega_correios, mooduo_entrega_uber.

O Catálogo de Produtos tem operações próprias além dessas projeções (total de 40 códigos de módulo conhecidos pelo gerador), com propostas de criação/edição, importação e foto. Etiquetas e publicação da vitrine também têm propostas. Os contratos diretos registrados existentes são Clientes/contatos, Etiquetas gerenciais e Conhecimento compartilhado. O novo contrato direto de Chat é especializado e limitado ao conteúdo interno, com busca/leitura e postagem. A configuração de cada empresa, modelo, ACL, usuário, conexão, campo e operação ainda precisa permitir o acesso. Os outros módulos não ganharam escrita por este PR. As projeções de consulta tampouco equivalem a todos os campos/cadastros de cada módulo.

## Próximos lotes

1. Inventário dos modelos e operações nativas de cada manifesto instalado. Primeiro clientes, CRM, catálogo, compras, vendas, estoque e serviço; validar ACL/RLS, campos comerciais/pessoais e efeitos transacionais. Não confundir cadastro de propostas com aprovação.
2. Módulos especializados (locação, petshop, salão/barbearia, personalizador, site, frete, ponto, jornadas), com operações de domínio e testes de estados/isolamento. Não escrever tabelas brutas.
3. Operações fiscais, financeiras, PDV e pagamentos: máquinas de estado e registros idempotentes, validação e aprovações explícitas, sem disparos reais por testes. Não expor credenciais/certificados, chaves ou logs brutos.
4. WhatsApp Meta/Evolution/WAHA: contrato separado, ledger de envio, identidade/tenant/instância verificados, consentimento e deduplicação. Nenhum envio externo neste lote.

## Validação

8 testes de laboratório passaram localmente, Ruff verde. Os testes HTTP/PostgreSQL sintéticos usam o gerador administrativo real, OAuth PKCE e `/mcp`: descoberta, modo leitura, escopos, alteração de campo e novo consentimento, repetição idempotente, exclusão de não membros, isolamento entre empresas, revogação da conexão. A CI deve verificar esses testes; não houve acesso a mensagens reais, nenhuma chamada de WhatsApp e nenhum deploy.
