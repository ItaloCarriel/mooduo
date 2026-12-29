# 0018: prova canônica e reconciliação de mídia, somente laboratório

Empilhado em #485 aprovado na CI, em candidato separado que também preserva o
main dd703ed7cb21f288153e25f5a57911db0fca9fab (#477 recuperação 0015 e #480
compositor). Sem merge em main ou nos drafts anteriores. **BLOQUEADO PARA
PUBLICAÇÃO.** Nenhum envio, endpoint de upload, worker, mídia real, credencial
externa, alteração de UI ou execução em homologação.

## Semântica e limites da prova

O ledger de texto existente usa envio_estado='aceito' e id_externo após ACK.
Recibos aceitam apenas DELIVERY_ACK/READ, correspondência por ID/conta/contato
e não provam um envio originalmente incerto. Eco fromMe anterior ao ACK é uma
linha saída_externa independente; a leitura de texto pode ocultá-la apenas
quando a linha nativa é aceita e seu ID/conversa correspondem. Recuperação
0015 não fornece ACK de envio.

No experimento tipado, 0016 mantém o veto de campos de despacho antigos e
0017 permite somente claims/ACKs no banco de teste. Logo a projeção 0018
distingue reservado, claim_sem_prova, terminal_incerto, cancelado_antes_disparo
e aceite_sintetico. Estado legado continua incerto (ou nao_enviado quando
cancelado antes do claim); entrega_real é sempre null e dedup_real false.
Não deslocar recibo sintético para wa_evo_recibo nem atualizar wa_evo_item.
A tabela wa_evo_midia_obs_lab aceita apenas origem laboratorio, banco de
teste + GUC, webhook sintético sem usuário e RLS empresa ativa/permitida,
FK exato e vínculo validado com item tipado/ACK existente, tipo, conta
e identidade atual, PN/conversa, consentimento e ID do provedor.

Antes do ACK não se registra observação tipada. Um eco autenticado de
laboratório só vira candidato quando a linha saída_externa já existe
na mesma conversa, conta e ID com mesmo tipo (wa_evo_media). Se o eco é
texto ou de outro tipo/contato, a evidência é recusada; um conflito posterior
suprime a observação na projeção. Não adivinhar por corpo/horário,
não comparar bytes como requisito do eco (Evolution recodifica JPEG),
não substituir o conteúdo do anexo original, não ocultar ou apagar o eco.
Documento não tem echo persistido pelo receptor legado: a prova não promete
dedup de documentos. Recibo da fixture é monotônico separado e revalidado;
SERVER_ACK ou LID sem PN não elevam estado. Nenhum payload bruto, URL, chave
de mídia, bytes ou credencial são persistidos na tabela de observação.
Sem exposed runtime path.

Validado em PostgreSQL WASM local: schema real predecessores relevantes
(0006/0007/0008/0010/0012/0014) mais 0015/0016/0017/0018; sem GUC e eco antes
de ACK rejeitados P0001, rank regressivo P0001; RLS, duas linhas legado
preservadas, zero recibo legado, estado legado incerto/id_externo/token nulos.
A CI PostgreSQL real exercita com fixtures de webhook, imagem, documento,
ACK, receipt, conflito, RLS e read legado. Não confundir esse resultado com
entrega real para um usuário.

## Próxima entrega mínima: um candidato integrado de envio opt-in (não outra cadeia de provas)

Depois de CI/revisão de 0018, preparar **um** recorte de implementação integrado,
com testes de rede simulada e HTTP, não ativar nem publicar sem nova autorização:

1. **Canal opt-in e prova real:** manter veto 0016 inclusive em rollback de
   binário antigo. Adicionar autorização explicitamente administrativa por
   empresa/conta (default inexistente/desativada), não um bypass GUC.
   O claim/terminal tipado deve exigir essa autorização e prova de identidade
   atual, nonce, digest, autor, consentimento, conta e destino exatos. Separar
   inequivocamente origem provider/autenticada de laboratório em persistência;
   registros sintéticos nunca tornam-se reais nem são backfilled. Somente
   dispatcher real auditado pode originar ACK aceito no caminho ativo.
   Validar migração/locks/backup/rollback/retention; lidar com históricos
   tipados sem prova por fail-closed. Não relaxar os guards antes dos passos
   integrados. Se voltar binário antigo, seus campos de envio continuam
   bloqueados e sua fila conservadoramente incerta.
2. **Upload manual:** POST autenticado de anexo por conversa (CSRF, ACL
   administrador, empresa/conta ativa e política de plano), nonce UUID
   gerado por ação/arquivo, primeira autorização de contato e confirmação
   explícita de seleção. Limite de multipart antes de buffering e bytes
   (4 MiB), quota atômica por conta, sem caminho remoto/local de servidor,
   sem URL ou converter externo; normalizar MIME/tamanho/magic SHA-256.
   JPEG/PNG decodificar/recodificar seguro, Ogg/Opus apenas PTT
   encoding=false, TXT literal inicialmente, outros documentos somente
   após política de segurança. Câmera/microfone são browser com permissão
   e gesto local, cancelar/fechar sem upload/envio.
3. **Dispatcher tipado exclusivo:** reserva comitada, claim comitado em
   outra transação, revalidar identidade/consentimento/flag/token e digest
   imediatamente antes de uma única chamada, fora de transação longa.
   Transporte Evolution 2.3.8 estrito: TLS origem/instância pinadas, sem
   redirects/proxy/URL arbitrária, base64 local, limite de resposta
   suficientemente maior devido webhookBase64, sem logs de conteúdo
   ou credenciais; conferir configuração de replicação externa, converter
   remoto, logs/S3/Chatwoot antes de permitir conta ativa. Só ACK real
   fromMe+ID+PN+tipo é aceite (não entrega/leitura). Retorno desconhecido
   ou crash não libera novo envio, sem retry; atestar terminalidade apenas
   se a chamada efetivamente retornou, nunca por tempo. Token único e
   persistência do estado em transação nova com CAS, não reenviar em commit
   ambíguo. Cancelamento antes do claim e conferência humana após prova
   terminal real, auditáveis.
4. **Leitura/eco/recibo operação real:** projeção canônica deve distinguir
   prova provider de laboratorio antes de sinalizar aceito/liberar nova
   mensagem. Pelo mesmo ID prova provider+conta/PN/tipo, ocultar duplicata
   externa somente no read, guardar evidência original; erro/mismatch
   não dedup. Receipts reais de webhook já autenticado por identidade,
   monotônicos com ID e tipo/conversa corretos. Documento requer
   representação de tipo/echo de recepção sem liberar conteúdo arbitrário.
   Prévia/download exatos com ACL e RLS, MIME restrito, nosniff, bytes
   limitados e anexo para documento. Não expor URL pública. Ajustar
   texto/pendências/cancelamento para estado tipado sem fazer binário
   anterior confundir. Não alterar UI até backend/ponta-a-ponta de testes
   demonstrado e prévia aprovada.

Teste integrado obrigatório antes de qualquer utilização: HTTP multipart
e CSRF (inclusive tenant/conta/conv e cancel), limites antes de alocação,
dedup nonce e corrida, revalidação pós-claim/commit, respostas Evolution
mock corretas/inválidas/oversize/timeout, recuperação de crash sem retry,
ACK concorrente, eco/receipt antes/depois, autorização revogada, RLS e
não-replicação. Só após autorização específica testar com conta e número
de laboratório reais consentidos, nunca cliente ou dado sensível.
