# Saldos de crédito: inventário e guarda parcial em laboratório

Base examinada integralmente: `b678304376f410b7c5ffd2a31139ad3cec34c74c`
(2.467 caminhos rastreados). Pesquisa por nome literal dos cinco campos, sem
dados de cliente ou consultas a produção.

- `mooduo_clientes/models.py`: cinco campos Monetary persistidos; inicialização
  em zero. `credito_restante` subtrai duplicata aberta e débito em cheque;
  `situacao_credito` considera dívidas vencidas e cheques sem saldo.
- `migrations/0001_clientes.sql`: cinco colunas NOT NULL DEFAULT 0.
- `clientes_views.xml`: indicadores no topo e campos de saldo somente leitura.
  Essa restrição de interface não torna os campos readonly no ORM.
- Busca no código rastreado encontrou os nomes literais somente em definição,
  derivação, apresentação e fixtures; não encontrou um produtor financeiro
  explícito que mantenha essas colunas. Não prova ausência de escritor dinâmico,
  integração legada ou sincronização externa. A sincronização usa eventos e
  payloads genéricos, por isso não faz parte desta guarda.
- O direito `clientes.credito` não deve permitir editar dívida ou ocultar
  vencimento. A guarda opt-in, exclusivamente em `mooduo_test*`, preserva
  saldo inicial zero e valores idênticos; recusa alteração direta, inclusive
  por grupo de crédito ou contexto de sistema, e transferência de empresa
  com saldo não-zero. A comparação ocorre antes e depois dos hooks, sob ACL,
  regra de registro, RLS e releitura bloqueada do ORM existente. Sem direito
  novo, sem migração, sem baixa, sem cálculo de dívida, sem mudança visual.
- Campos de condição comercial: `pagamento_avista` é usado no cadastro rápido
  (preservar true). `tipo_preco` e `exigir_placa_venda` aparecem na projeção
  de consulta. Dias, acréscimos, requisição, documento padrão e emissor aparecem
  na ficha/definições. Não agrupar em crédito nem bloquear junto com saldos:
  validar efeitos reais e propósito comercial primeiro.

Antes de liberar: provar a fonte canônica das duplicatas, cheques e documentos
de crédito, reconciliação por empresa, estornos, importação histórica, trilha
de auditoria e sincronização/offline (inclusive SQL que não passa no ORM).
Não supor que o saldo hoje esteja correto ou completo. Nenhum dado existente
foi alterado; a guarda é deliberadamente parcial, não pronta para produção.
