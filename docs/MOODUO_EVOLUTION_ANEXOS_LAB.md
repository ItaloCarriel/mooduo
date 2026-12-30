# Evolution Chat: contrato de anexos em laboratório

**Não é uma função disponível ao usuário, não registra rota, não altera SQL, não
envia chamadas HTTP e não modifica a homologação.** Base auditada:
f7d4b1fc95c583aeea04776bd73ad0c35c359f72. O trabalho de recepção de mídia
(#477) é independente e não é reaproveitado como envio.

## Contrato exato Evolution 2.3.8 (Baileys)

Fontes primárias: tag `2.3.8` do repositório oficial
https://github.com/evolution-foundation/evolution-api/tree/2.3.8.

- [Router](https://github.com/evolution-foundation/evolution-api/blob/2.3.8/src/api/routes/sendMessage.router.ts)
  blob cd073dba3dfd56311dc21d9ca78514eb0cbb264a: as duas rotas retornam HTTP 201.
- [Controller](https://github.com/evolution-foundation/evolution-api/blob/2.3.8/src/api/controllers/sendMessage.controller.ts)
  blob 64aa1c84684a335dd96dc70fd210f335308f16a3: aceita mídia base64, documento exige fileName.
- [DTO](https://github.com/evolution-foundation/evolution-api/blob/2.3.8/src/api/dto/sendMessage.dto.ts)
  blob ba9ecf527c14abc60ed1c3e606a53233def6d39d; Metadata.encoding booleano.
- [Schema](https://github.com/evolution-foundation/evolution-api/blob/2.3.8/src/validate/message.schema.ts)
  blob d514c6199e7266f049be3f234cd83970f41d4aaa: mediatype document/image/video/audio;
  audio com number e audio; encoding não listado mas não é removido/negado.
- [RouterBroker](https://github.com/evolution-foundation/evolution-api/blob/2.3.8/src/api/abstract/abstract.router.ts)
  blob e8449a8c8a8ad253908c830576105ad30a13b942: copia o body e valida sem remover atributos.
- [Serviço Baileys](https://github.com/evolution-foundation/evolution-api/blob/2.3.8/src/api/integrations/channel/whatsapp/whatsapp.baileys.service.ts)
  blob 60e857fcc1206776575921c9060d05efdd7ff432: prepareMediaMessage linhas
  2746+, mediaMessage 2981+, processAudio 3102+, audioWhatsapp 3206+, retorno
  messageRaw 2557. Imagem é recodificada a JPEG; audioWhatsapp usa o conversor
  externo configurável por padrão, porém encoding=false contorna esse conversor
  e envia Ogg/Opus como PTT. Não enviar URL; só base64 de bytes locais.
  messageRaw inclui key e messageType; confirmação exige identificação do
  destinatário, fromMe, id e tipo exatos; não comprova entrega, leitura ou igualdade
  binária após processamento do provedor.

## Recorte offline

- JPEG/PNG (arquivo ou captura): Pillow decodifica pixels em limite de 12 MP,
  recodifica JPEG sem EXIF ou perfil, rejeita animações e invalidez. A mídia
  convertida é a amostra cujo digest fica vinculado à futura reserva; o
  Evolution também recodifica, logo não se presume igualdade de bytes.
- Ogg/Opus (arquivo/microfone): valida estrutura do contêiner, CRC, sequência de
  páginas, stream único, cabeçalho/codec e limite de 5 min. Não é decodificador
  de codec nem antivírus. Encoding=false. WebM/MP4/MP3 gravados noutros browsers
  não são aceitos até existir conversão local explicitamente revisada.
- TXT UTF-8 literal (arquivo): nome fechado, rejeita controles e markup;
  sem PDF/Office/ZIP/executáveis, arquivo no servidor ou URL arbitrária.
  PDF e outros documentos requerem política de validação/sanitização e download
  como anexo em vez de conteúdo inline. O contrato não promete suporte a todo
  formato de arquivo.
- Todos: 4 MiB por item, limite proposto de 128 MiB/conta, confirmação explícita
  da seleção. Preview/captura em UI deve depender de gesto explícito e permissão
  local do navegador; cancelar não dispara envio. Origem, tipo, SHA-256 e bytes
  normalizados serão vinculados a empresa/conta/conversa/item/nonce/autor.
  O nome canônico não transmite o nome privado do arquivo.
- A função de construção apenas monta URL/payload. Não prova a persistência,
  ACL, quota ou consentimento de primeiro contato; o dispatcher é uma pendência
  obrigatória. Não aceitar estrutura ReservaAnexo do navegador.

## Bloqueios antes de qualquer teste real/publicação

A tabela de mídia atual é de **recepção**, somente áudio/imagem, e reserva
`wa_evo_item` é texto. Não usar um placeholder de texto como nonce para mídia
nem reaproveitar a tabela receptora sem preservar origem/digest. Próximo recorte:

1. Tabela anexos de saída com FK composta (empresa, conta, conversa, item),
   associação exclusiva a item de saída, chave nonce única já existente,
   tipo/mime/origem/digest/dados, RLS/FORCE e política de isolamento. Vincular
   mesmo item ao código de despacho, sem liberar por idade/timeout.
2. ACL do chat e empresa ativa, CSRF, verificação exatamente da conta e
   destinatário, confirmação de envio manual e consentimento de primeiro
   contato antes de reservar; nenhum canal MCP/automático/bulk. Bloqueio de
   conta/conversa para quota e reserva; nonce idempotente deve comparar digest
   e todos os campos, não aceitar troca de tipo/arquivo/destinatário/autor.
3. Transação de reserva commitada antes de claim. Claim com token/estado
   persistido e commitado antes de qualquer POST. Revalidar flag de envio,
   consentimento, identidade/cadastro, digest e disponibilidade. A chamada
   será única, sem retry, com TLS à origem pinada, sem redirects/proxy.
   Timeout/ACK incorreto/falha de commit ficam incertos, sem reenvio; marca
   terminal separada conforme ledger atual. Cancelamento atomizado pré-claim,
   após claim apenas conferência manual comprovada.
4. Transporte de mídia próprio com resposta limitadamente maior que 64 KiB:
   Evolution inclui base64 em messageRaw se webhookBase64 ativo. Não logar payload,
   resposta, headers, PII. Não persistir chaves de mídia/URLs. Registrar
   origem/hash dos bytes locais, sem substituir pelo eco.
5. Verificar versão/digest e configuração do servidor da empresa: serviços
   S3/MinIO, Chatwoot e webhooks secundários podem replicar mídia, base64
   ou mensagens nos logs/armazenamento. Proibir rotas/integrações externas
   não autorizadas e comprovar retenção. O campo encoding=false sozinho não
   controla essas integrações. Nunca testar com dados reais sem autorização
   explícita e destino confirmado.
6. Testes de integração PostgreSQL para RLS, concorrência, rollback e crash
   em cada transição, licença/ACL e revogação; mock transport no entrypoint;
   teste local e ponta a ponta isolado com um único número autorizado, só
   após revisão e aprovação separadas do layout.
7. UI e endpoints de upload/preview/download ainda não implementados. Aceitar
   formato comprovado, limite de multipart antes do buffering e mensagens
   claras. Ícones não podem aparentar função pronta. Áudio/câmera dependem
   do browser permitir acesso ao dispositivo; nunca colher sem gesto.
