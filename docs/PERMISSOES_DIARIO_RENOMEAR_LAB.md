# Renomear diário existente (laboratório isolado)

Escopo deliberadamente estreito: `financeiro.renomear_diario` é direito
proposto, preparado por helper de laboratório, sem atribuição automática e
fora do catálogo de liberações funcionais. Não habilita
`financeiro.configurar_contas`. A leitura, criação e inexistência de
arquivamento físico de diário conservam o contrato nativo.

Sob o bloqueio da linha e ACL/RLS existentes, a mutação interativa é
limitada ao nome de diário da empresa ativa. Código, tipo, conta padrão,
conta bancária, empresa, lotes mistos, reenvio do Studio e uso genérico de
`acesso.sistema()` não são autorizados por esse direito, inclusive nos
caminhos diretos do ORM. O direito é reavaliado antes do SQL após os
ganchos. Nenhum direito de criar ou apagar é implícito.

O processo técnico `mooduo_fatura.sincronizacao.garantir` republica apenas
o registro legado sem HLC num escopo privado associado ao ambiente e ID,
sem campos de negócio; o HLC vazio e empresa permitida são relidos sob
lock. Um write vazio genérico, sem escopo, é recusado no lab. A criação
sob demanda pelos serviços de fatura, pagamentos, PDV e módulos
relacionados permanece regida pela ACL nativa sem novas exigências.
O teste integrado usa a criação real de diário de venda e a garantia
legada, além de ACL, importação, empresa ativa, lote misto e ausência de
direito. Não declara segurança da criação humana nem da sincronização
SQL externa, revogação concorrente ou de todos os ganchos de automação.

Contas e grupos precisam de recorte separado: a reclassificação altera
registros derivados e o catálogo compartilhado, a semente e vários
serviços ainda criam contas. Não se concede liberação de manutenção
nesses modelos antes dessa revisão. Nenhuma alteração de layout, dados
reais ou ativação fora de banco descartável.
