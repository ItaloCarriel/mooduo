# Envio independente de novas mensagens
Uma tentativa sem retorno do provedor continua incerta, inclusive no histórico legado.
O escopo do bloqueio é a repetição da tentativa, não a conversa.
- A nova mensagem de texto com conteúdo distinto e nonce novo pode ser enviada por Web e MCP.
- O anexo diferente, com hash distinto, pode ser enviado pelo fluxo autorizado de anexos.
- O mesmo nonce não gera outra chamada ao provedor. Novo nonce com o mesmo texto ou os mesmos bytes de uma tentativa incerta ainda exige conferência/encerramento; não é reenviado automaticamente.
- A tentativa antiga preserva seu estado, identificador, recibos e trilha de auditoria. Não há backfill, prazo que simule confirmação, nem retirada de consentimento, isolamento de conta/empresa, validações ou flags.
- Reservas sintéticas de anexos restritas ao laboratório permanecem bloqueadas até resolução.
- Interface: balão antigo continua “Sem confirmação”; compositor fica disponível para novas mensagens. Nenhuma alteração de layout.
