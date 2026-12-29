# Cancelamento/encerramento de tentativas Evolution (laboratório, opt-in)

`MOODUO_WA_EVOLUTION_CHAT_CANCELAMENTO=1` habilita uma rota administrativa específica, autenticada e com CSRF, com as ações aprovadas no menu do próprio balão. O diálogo exige confirmação explícita; o resultado inconclusivo alerta para entrega possível. O modo legado permanece indisponível com ajuda contextual. Não há reenvio automático. A decisão explícita exige o item/nonce exato, empresa, conta, conversa, usuário administrador e modo. A migração mantém tentativas, tokens, histórico e auditoria imutável.

- **Antes do disparo:** somente se disparada_em, dispatch_token e dispatch_terminado_em são NULL e não há ID externo. A inserção auditada muda estado para nao_enviado no mesmo commit, concorrendo com claim. Um nonce velho nunca é reenviado.
- **Após o disparo, com prova terminal existente:** registrar encerrado_sem_confirmacao no ledger imutável, não alterar envio_estado incerto ou id_externo NULL, nem afirmar que o destinatário confirmou. A mensagem anterior pode ter sido entregue; a ação não cancela no WhatsApp. Novas mensagens exigem outro nonce, iniciadas explicitamente por operador. O estado compatível da ficha é resolvido_manual e o motivo diferencia o encerramento.
- **Após disparo sem prova terminal (inclusive registros antigos):** recusar; não fabricar horário, token, falha ou confirmação.

## Legados inconclusivos: desenho de recuperação ainda não implementado

Não basta o tempo transcorrido, uma declaração do operador, um restart alegado, SQL manual ou verificar uma única réplica. Para voltar a enviar com garantia de que o antigo worker já não poderá emitir o POST, a operação teria de fechar um gate durável de entrada para todas as réplicas e executores capazes de enviar (HTTP, MCP, workers, scripts), identificar a geração de deployment/processos que podia disparar, parar e comprovar pelo supervisor externo que *todos* os processos foram drenados/encerrados, e obter um registro verificável e imutável de manutenção com identidade do ambiente/conta e geração. Ao voltar, somente workers da geração nova admitidos pelo gate/fencing antes do claim poderiam enviar. Condição necessária: nenhum caminho antigo desprotegido continua capaz de enviar. Se o supervisor/provider não oferece essa prova independente, manter bloqueado.

Um futuro mecanismo de recuperação deve registrar abandono inconclusivo separadamente do dispatch_terminado_em, exigir confirmação administrativa do risco, não declarar entrega/falha, não editar nem reenviar tentativa antiga e exigir ação manual nova para enviar outro nonce. Este draft não aceita esse procedimento por API/SQL, pois a prova independente ainda não está implementada.


## Visual aprovado: compatibilidade e limites

O diálogo nativo usa o mesmo formulário POST protegido por sessão/CSRF, item e modo, e confirma novamente a elegibilidade no serviço. Se o polling mudar o estado, revogar a autorização ou desligar a flag, o diálogo fecha; o backend recusa corridas/stale requests de qualquer forma. O histórico exibe "Aguardando disparo" somente antes do claim, e "Encerrada sem confirmação" somente quando o motivo auditado é correspondente, nunca um recibo verde. As ações indisponíveis ficam sem submit e com ajuda acessível por foco, hover e toque. O layout não cria novos atalhos, não muda a identidade #473 e não permite a recuperação legada.
