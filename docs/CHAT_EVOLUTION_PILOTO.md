# Piloto Chat Evolution — homologação

Escopo: texto individual novo, recebido pelo webhook dedicado, enviado manualmente pelo Chat nativo
ou observado como envio da própria conta conectada (fromMe) pelo mesmo webhook.
Não há importação do histórico, mensagens em massa, fila de disparo, automação de resposta,
sincronização de mídia, grupo ou status de leitura. Meta e Chat interno permanecem independentes.
Uma tentativa aceita é confirmação de aceitação pelo provedor, não entrega/leitura. Tentativa sem confirmação
bloqueia novo envio da conversa até análise humana (não há botão de repetir).
Evento fromMe autenticado é uma saída observada do WhatsApp, não prova de entrega ao destinatário.
Mantém autoria externa, sem inventar usuário ERP nem alterar uma tentativa incerta.
Só oculta eco duplicado se houver aceite Mooduo com o mesmo ID externo, conta e conversa exatos;
não deduz igualdade por texto, horário, DDD/nono dígito ou LID sem PN alternativo.

## Habilitação controlada

A única empresa previamente observada conectada na homologação é **Empresa A · Empório Central**,
instância **mooduo-hml-emp-a-teste**. Não confundir com outra empresa selecionada na interface.
Confirme o UUID e a origem HTTPS diretamente no banco/metadados da homologação, sem acessar segredos:

```sql
SELECT id, nome_fantasia, razao_social FROM core_company
WHERE ativo AND (nome_fantasia ILIKE '%Empório Central%' OR razao_social ILIKE '%Empório Central%');
-- Execute somente com o UUID encontrado, no contexto RLS dessa empresa:
SELECT key, value #>> '{}' AS valor FROM settings_value
WHERE company_id = :uuid_empresa AND deleted_at IS NULL
AND key IN ('servicos.wa_provedor','servicos.wa_url','servicos.wa_instancia');
```

Exija resposta única e valores próprios da empresa; nenhum fallback de matriz nem credencial nas consultas acima.
O host exato da Evolution deve ser conferido antes de habilitar; não adivinhar nem aceitar URL fornecida pelo navegador.
Em ambiente isolado, com CI PostgreSQL/HTTP verdes e revisão do piloto:

```dotenv
MOODUO_WA_EVOLUTION_CHAT_COMPANY=<UUID da Empresa A · Empório Central confirmado>
MOODUO_WA_EVOLUTION_CHAT_ORIGIN=<origem HTTPS exata da Evolution, sem barra final>
MOODUO_WA_EVOLUTION_CHAT_INSTANCE=mooduo-hml-emp-a-teste
MOODUO_WA_EVOLUTION_CHAT_CALLBACK_ORIGIN=https://homologacao.mooduo.com.br
MOODUO_WHATSAPP_ENVIO_REAL=1
MOODUO_WA_CENTRAL=0
MOODUO_WA_CHAT_ENVIO_REAL=0
```

A credencial Evolution continua cifrada exclusivamente no cadastro próprio da empresa. Não definir chave em URL,
log, formulário Chat, código ou variável documentada. A origem, a instância e a empresa devem ser os três pins;
não publicar configuração compartilhada/multi-cliente. Evolution v2.3.7 possui relatos de isolamento de fetchInstances:
não usar credencial global para o piloto em servidores compartilhados. O binding só é aceito se o fetch filtrado
responder com exatamente uma instância aberta e identidade verificável. Não re-parear durante envios.

## Teste pelo administrador

1. Na empresa correta, conecte o dispositivo QR pelo WhatsApp Evolution instalado; aguarde estado conectado.
2. Abra Chat pelo cabeçalho. No menu de nova mensagem, escolha WhatsApp Evolution; confirme Vincular WhatsApp.
   Isso confirma primeiro o vínculo no banco; uma segunda etapa configura automaticamente o webhook
   da instância para apenas MESSAGES_UPSERT. O endpoint é fixado pela origem de homologação, empresa
   e conta; segredo exclusivo no cabeçalho, gerado pelo servidor. Nenhum segredo é exibido.
3. O servidor lê a configuração existente pelo endpoint filtrado e não sobrescreve webhook de outro destino,
   mesmo desabilitado. Se outro hook existir, a tela apresenta rejeição acionável: revisar a instância
   com o operador antes de mudar a configuração. O menu do Chat permite reaplicar somente se a configuração
   estiver vazia ou já corresponder exatamente. Nenhuma alteração automática no webhook legado.
4. Abra **Nova mensagem**. Escolha **Cliente cadastrado** (busque o nome; selecione um dos telefones válidos
   do próprio cadastro, explicitamente se houver mais de um), ou **Número de telefone** (DDD brasileiro ou
   +código do país). Não exige cadastro ERP nem cria clientes automaticamente. Confirme a autorização do
   destinatário antes do primeiro envio. Mensagem interna e Criar canal continuam como opções secundárias.
5. Use um telefone de teste próprio, autorizado. A mensagem recebida deve aparecer na lista e nos balões
   automaticamente via polling a cada 6 s enquanto a aba está visível. Teste repetição de webhook e rejeição
   de mensagens antigas, segredo errado ou conta divergente somente com dados sintéticos no CI.
   Envie também um texto individual pelo próprio celular/WhatsApp Web: deve aparecer como saída,
   sem status de entrega/lida presumido. Um eco de ID já aceito pelo Mooduo não gera outra bolha.
6. Não liberar outro cliente ou produção antes da revisão do isolamento, configuração exclusiva,
   verificação da versão instalada e teste manual pelo administrador. Grupos e histórico permanecem fora do piloto. A conversa mostra texto individual novo recebido e saídas próprias observadas depois
   do vínculo; nenhum histórico existente é lido. Eventos novos ordenam pelo horário validado do provedor,
   com desempate pela ordem local de registro dentro do segundo.

O provedor pode variar formato de webhook/retorno conforme versão. O contrato fechado não aceita resultado ambíguo,
não deduz que o envio/recebimento foi entregue e não repete POST desconhecido. Não relaxar a identidade nem
utilizar o endpoint central legado como atalho.

### Recebimento de imagens e áudios (opcional, desativado por padrão)

Após revisão e autorização específica do laboratório, `MOODUO_WA_EVOLUTION_CHAT_MEDIA=1` permite
receber JPEG/PNG/WebP e Ogg/Opus, MP3, M4A e WebM/Opus em mensagens individuais novas.
O administrador deve clicar em **Ativar recebimento WhatsApp** para habilitar `webhookBase64`
apenas no webhook próprio exatamente identificado; não substitui outro recebimento. A versão
Evolution 2.3.8 emite `message.base64` no MESSAGES_UPSERT quando essa opção está habilitada.
O Mooduo nunca consulta URLs de mídia, chaves de terceiros ou histórico; conteúdo ausente ou
rejeitado aparece como placeholder. Arquivos limitados a 4 MiB, envelope a 8 MiB e 128 MiB
de armazenamento por conta, com isolamento por empresa/conta/conversa. Não há remoção automática.
A URL local exige permissão e vínculo vigente em cada solicitação, também para HEAD e Range.
Sem cache compartilhado; tipos ativos e documentos não são suportados. O desativar da flag
interrompe acesso aos bytes, não apaga os dados nem altera automaticamente o webhook.
Áudio recebido e observado do próprio WhatsApp usa player nativo, sem autoplay.
Somente recebimento/espelho, não envio de anexos. A entrega efetiva depende de o provedor
emitir a mídia no evento e deve ser comprovada em teste autorizado; nenhum acesso real
ao provedor nem configuração do servidor foi realizado por este recorte.

### Nome e foto na conversa

O cliente cadastrado e explicitamente vinculado, ativo e ainda titular de um telefone compatível,
tem prioridade. Caso contrário, o nome opcional observado no campo `pushName` de novas
mensagens individuais recebidas passa a ser exibido como texto (máximo 80 caracteres, sem
controles). Eventos do próprio número conectado, duplicatas e eventos com horário anterior
não substituem este nome. Nenhuma agenda, histórico ou cadastro é importado ou alterado.
Apenas a foto já existente no cadastro Mooduo, quando o vínculo atual é válido e o usuário
possui acesso, é apresentada pela rota local protegida e sem cache público. Para outros números,
fica o avatar nativo com iniciais (ou W) e telefone se faltar nome.
A Evolution 2.3.8 (`profilePicture` do handler Baileys) devolve apenas `wuid` e
`profilePictureUrl`/null; não entrega bytes nem um contrato de origem fixa.
Portanto nenhuma foto externa/URL assinada é consultada ou repassada ao navegador. O suporte
à foto externa fica condicionado a uma fonte de bytes autenticada, isolada e verificável;
não há scraping ou busca de agenda.

### Conferência manual de saída incerta

O administrador de uma conta vinculada pode registrar a declaração explícita de que uma
mensagem específica foi recebida. Só fica disponível para uma tentativa nova cujo processo
gravou, com o token de claim exclusivo, o encerramento da chamada única ao provedor.
A reserva antiga continua `incerto`, sem ID externo inventado. O estado efetivo é
`resolvido_manual` (“Conferida manualmente”), não entrega/lida/aceite pela API.
O botão de ação contextual aparece somente se houver prova terminal válida. A interface
requer checkbox deliberado e mostra data/trecho, motivo, ator e horário registrados em
ledger append-only com chave exata empresa/conta/conversa/item/token. O mesmo item
e operador são idempotentes; conflito rejeitado. Nova mensagem usa outro nonce.
A tentativa original jamais é reenviada, nem manualmente por esta ação nem por automação.
Se surgir confirmação exata da API posteriormente, o fato aceito pela API prevalece
na exibição, sem apagar a declaração humana.
Uma tentativa histórica sem token/registro terminal nunca se torna elegível por idade,
reinício presumido ou testemunho isolado. Não há backfill, endpoint de forçar liberação,
ou inferência item→worker por horário. Mesmo para uma tentativa antiga confirmada pelo
destinatário, permanece bloqueada até procedimento operacional separado que comprove
o vínculo daquela tentativa ao processo efetivamente encerrado; o piloto não oferece
esse procedimento administrativo genérico. Crash antes do commit terminal mantém o
bloqueio. O middleware CSRF, o escopo de administrador e RLS FORCE continuam obrigatórios.

### Contrato de ativação de mídia (Evolution 2.3.8)

- `POST /webhook/set/{instancia}` recebe envelope `webhook` com `byEvents: false` e `base64: true` para mídia.
- `GET /webhook/find/{instancia}` devolve `webhookByEvents` e `webhookBase64`. Não usar os nomes da resposta no POST.
- O administrador precisa confirmar no chat. O serviço só modifica o webhook próprio exatamente reconhecido e só considera concluída a ativação após conferir a resposta GET; não altera destino, evento ou segredo.
- Referência da versão: https://github.com/evolution-foundation/evolution-api/blob/2.3.8/src/api/integrations/event/webhook/webhook.controller.ts#L32-L47
- A confirmação de configuração não comprova entrega de mídia; testar áudio/imagem novos. Não recupera histórico.
