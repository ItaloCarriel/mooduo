# Candidata 0017: claim e ACK de mídia exclusivamente em laboratório

Depende de #479 e #482 (head 0bee7e499e20f65eec0f185771dda3c7fb9bb1b7),
migração reservada 0017. Draft separado, **bloqueado para merge/deploy**.
Não existe rota, capture/upload, UI, serviço MCP, worker, provider GET/POST ou
envio. Nenhum dado ou credencial real. Este recorte apenas ensaia persistência
de uma tentativa tipada e o envelope sintético, sem executar transporte.

## Separar evidência tipada do dispatcher legado

0016 permanece inalterada: o banco continua proibindo os campos
disparada_em/dispatch_token/dispatch_terminado_em/id_externo e status aceito
para tipo_saida diferente de texto. 0017 adiciona campos de laboratório
midia_reserva_xid, midia_token, midia_claim_xid, midia_claim_em,
midia_terminal_em e midia_ack_id. XID do PostgreSQL (top-level, não lease temporal)
é carimbado pelo banco; reserva deve ter comitado antes do claim e claim
antes de terminal/ACK. Campos só podem mudar em banco mooduo_test* e GUC
explícita setada pelo helper de teste. Linhas tipadas anteriores a 0017
sem XID não são promovidas/retropreenchidas: permanecem bloqueadas.
A identidade da tentativa e o token/tempos/ACK são imutáveis após a transição.
O índice parcial garante token exclusivo; índice de coalesce(id_externo,
midia_ack_id) garante ID de aceite exclusivo entre texto e mídia no mesmo
account. Não equipara ID de ACK à entrega/leitura.

A tentativa de cancelamento legado após token de mídia é vetada pela CHECK
que exige envio_estado incerto se token já existe. Claim antigo continua
vetado pela CHECK de 0016. **envio_estado permanece incerto inclusive com
ACK sintético**: a versão antiga não enxerga aceitação e não pode liberar
nova tentativa. Não muda o guard de texto/cancelamento/consulta/echo.
A futura adaptação coordenada precisa expor estado canônico, reconciliação
manual prospectiva, recibos por prova e deduplicação do echo autenticado
por ID e contato sem falsificar a mídia recebida. Não liberar mídia nem
implementar simulação visual de aceite real enquanto isso falta.

## Fences do helper exclusivamente em tests

Conta/conversa sob lock, empresa ativa/RLS, usuário administrador e papel/banco
de teste, flag específica, consentimento persistido pelo recorte anterior,
vínculo atual, identidade sintética exata, nonce/autor/tipo, destinatário e
digest dos bytes. O helper revalida o mesmo binding e quota antes de claim e ACK,
monta payload de M.contrato local sem chave de API e nunca chama Evolution.
Claim commitado -> fixture de ACK em outra transação. Resposta incorreta -> terminal
incerto, sem retry. Crash antes de terminar -> token persists, terminal ausente,
sem reenvio ou prova por tempo. Não há função que realize a chamada ao provedor.

## Validação e pendências

PostgreSQL WASM local com 0006/0007/0008/0010/0014 reais + 0016/0017 candidatas
confirmou veto claim na transação da reserva, veto sem GUC, veto ACK na
transação de claim, veto claim/cancelamento legado após token, evidência
tipada separada, rejeição de ACK tardio e unicidade texto/mídia. SQLSTATE
P0001/23514/23505 conforme o caso. O teste CI PostgreSQL real cobre adicionalmente
corrida de claim, commit independente, revalidação e digest, cancelamento,
crash, ACK inválido/duplicado e ausência de chamada ao provedor.
CI precisa concluir antes de qualquer revisão operacional.

A migração não é uma proposta de liberar o envio: para isso serão necessários
o dispatcher real específico com transporte autenticado, uma única tentativa
e prova terminal segura, revalidação imediata pós-commit, limite de resposta
do Evolution sem logs/replicação externa, retenção e quota end-to-end,
anti-replay, testes de falha/concorrência e revisão de locks/rollback/volume.
A GUC/banco de teste e o veto antigo não devem ser afrouxados antes dessa
revisão e aprovação explícita. Usuário nunca deve ver controle que aparente
envio pronto com este PR.
