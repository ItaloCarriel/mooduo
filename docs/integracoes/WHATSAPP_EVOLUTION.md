# WhatsApp pela Evolution API

O aplicativo **WhatsApp (Evolution API)** (`mooduo_whatsapp_evolution`) é opcional e não instala o módulo da Meta.
Usa a mesma fila `svc.notificacao` de Serviços, incluindo avisos de OS e agendamentos.

1. Em Aplicativos, instale **WhatsApp (Evolution API)**.
2. Na empresa desejada, abra **Configurações › WhatsApp (Evolution API)**.
3. Confira endereço, instância e chave. Os valores antigos são reaproveitados; a instância deve estar conectada no gerenciador da Evolution.
4. Ligue **Usar a Evolution para enviar WhatsApp**. O padrão é desligado.
5. A instalação precisa de `MOODUO_WHATSAPP_ENVIO_REAL=1` no `.env` para transmitir. Sem isso, a mensagem fica pendente, sem consumir tentativas.

Quando selecionada, somente a Evolution envia: falha, módulo ausente ou configuração incompleta não transferem o envio para a Meta.
Desligar a seleção volta ao comportamento da Meta, se ela estiver instalada e configurada, ou ao link manual `wa.me`.
A Evolution pode rodar no servidor local; não exige `MOODUO_WA_CENTRAL`.

A chave fica cifrada por empresa em `wa_credencial_arquivo`, fora da sincronização. Preencher a chave substitui o valor antigo; deixar em branco mantém; limpar remove.
A instalação não conecta aparelhos, não envia testes reais e não ativa automaticamente mensagens pendentes.

O transporte usa `POST /message/sendText/{instance}`, cabeçalho `apikey` e corpo com `number` e `text`, conforme a [referência da API](https://skmtc.dev/evolution-foundation/apis/evolution-api-3/docs/message/sendText/%3Ainstance/post).
Uma resposta com `key.id` confirma o envio para a fila. Confirmação de entrega/leitura e recebimento por webhook não fazem parte deste módulo.
