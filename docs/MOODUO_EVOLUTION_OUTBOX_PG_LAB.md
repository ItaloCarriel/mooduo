# Ensaio PostgreSQL do outbox tipado (somente testes)

Complementa o contrato offline de anexos. Nenhum módulo de ERP importa este
código, não há migração de runtime, flags operacionais, endpoints, workers ou
POST real. Não toca em wa_evo_item, wa_evo_media, #477 ou #478.

A tabela real wa_evo_item atualmente possui corpo de texto obrigatório; sua
função _claim devolve corpo de texto ao transporte. Registrar um marcador de
anexo no ledger real deixaria esse marcador potencialmente despachável pela
função antiga, e uma tabela de saída independente criaria duas restrições de
nonce e quota concorrentes. Por isso o ensaio usa um **único outbox tipado
sintético**, com texto e anexo no mesmo namespace, não duas filas. A futura
migração de produção deve converter a tipagem e o claim da fila em conjunto,
numa revisão separada, sem coexistência de um dispatcher legado que ignore
tipo. Não há compatibilidade de migração em tempo de execução presumida.

O SQL está em tests/fixtures, não na sequência de migrações. Cria schema
wa_evo_outbox_lab, restrito a um banco de teste. A fixture verifica nome
efetivo do banco e o papel protegido da suíte; só inaugura o schema após o
bootstrap de teste. O helper exige ainda a flag exclusiva dos testes, papel
sintético, empresa ativa e _admin do ERP. O schema tem RLS/FORCE com empresa
permitida e ativa, FK composta inclusive destinatário fixo, checks de tipo,
origem, MIME, SHA-256, tamanho e estado, unicidade de nonce e id externo.
Quota somada sob lock de conta; não libera armazenamento por timeout ou
cancelamento. Todos os efeitos gravados apenas em tabelas sintéticas.

O teste modela reserva e claim em transações distintas, duplicatas de tipo ou
bytes/autor/conversa, bloqueio de estado incerto, cancelamento inequívoco antes
do claim e ACK sintético estrito após claim. O encerramento sem confirmação
não libera uma tentativa; não há prova temporal e não há retry. O ensaio
não contém um mecanismo de despacho. Integração real exige também decisão
manual auditável/imutável e revalidação de identidade, ACL, flags, consentimento,
quota e estado ao despachar, sem alterar a decisão já persistida.

Validação local: o servidor pgserver não abriu socket AF_UNIX em sandbox.
O PostgreSQL WASM (PGlite) foi executado em banco local isolado, com o SQL
exato, guard de nome e papel não-superuser; rejeitou hash, destino e nonce
inválidos (23514/23503/23505) e ocultou linha de empresa diversa por RLS.
Isso valida o DDL/constraints/RLS, não concorrência multi-sessão.
A suíte CI PostgreSQL cobre ainda ACL real de administrador, idempotência,
cancelamento, rollback e corridas de reserve/claim e quota em sessões
diferentes. Requer CI verde; não autoriza publicação.

Os controles de câmera/microfone continuam dependendo de gesto e permissão
explícita no browser e deverão permanecer desabilitados até integração
real auditada e aprovação visual. Nenhum dado real foi selecionado, recebido,
persistido ou enviado.
