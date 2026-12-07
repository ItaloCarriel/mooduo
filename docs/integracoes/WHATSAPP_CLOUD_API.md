# WhatsApp pela Cloud API oficial da Meta (módulo `mooduo_whatsapp`)

Decisão do Italo em 07/12/2026: o WhatsApp automático usa a **API oficial da Meta (Cloud API)**. A Evolution API saiu.
O WhatsApp é um **módulo opcional** (`mooduo_whatsapp`, instalado em Apps). A fila continua sendo a `svc.notificacao` do
módulo de Serviços. Sem o módulo, a mensagem de WhatsApp fica pendente e é enviada à mão pelo link `wa.me`.

## Onde roda

O envio e o webhook rodam só na **central** (nuvem). O caixa local só cria a `svc.notificacao`.
O repositório não tem um papel de instalação (central ou caixa). Por isso há uma trava simples:

| Variável de ambiente | Efeito |
|---|---|
| `MOODUO_WA_CENTRAL=1` | Esta instalação é a central: envia pela Cloud API e atende o webhook. Sem ela, as mensagens de WhatsApp ficam pendentes (sem gastar tentativas) e o webhook responde 404. |
| `MOODUO_WHATSAPP_ENVIO_REAL=1` | Libera a chamada a `graph.facebook.com`. Sem ela, o envio é **simulado**: nada sai, e a mensagem recebe um id `teste-…`. |
| `MOODUO_WA_APP_SECRET` | App Secret do app da Meta. Confere a assinatura `X-Hub-Signature-256` do webhook. |
| `MOODUO_WA_VERIFY_TOKEN` | Token de verificação do webhook (escolhido por nós, igual ao cadastrado na Meta). |
| `MOODUO_WA_APP_ID` | ID do app da Meta. Reservado (assinatura do app na WABA); o código atual não usa. |

Essas variáveis ficam só no `.env` da central. Nunca vão para commit, log ou tela.

## Configuração por empresa (Configurações › WhatsApp)

| Chave | O que é |
|---|---|
| `servicos.envio_whatsapp` | Liga o envio automático por WhatsApp da empresa. |
| `servicos.wa_phone_number_id` | ID do número na Meta. O webhook descobre a empresa por ele. |
| `servicos.wa_waba_id` | ID da conta do WhatsApp Business. |
| `servicos.wa_api_versao` | Versão da Graph API. Em branco usa `v27.0` (atual em 07/12/2026: https://developers.facebook.com/docs/graph-api/changelog). |
| `servicos.wa_token` | Token permanente do usuário do sistema (segredo). |

Os campos antigos da Evolution (`servicos.wa_url`, `servicos.wa_instancia`, `servicos.wa_chave`) continuam declarados,
marcados como descontinuados. Os valores antigos ficam guardados; nada é apagado.

## Modelos aprovados e janela de 24 h

Fora da janela de 24 h desde a última mensagem do cliente, a Meta só aceita **modelo aprovado**.
A tabela `wa_modelo` liga um tipo de aviso do Mooduo a um modelo:

| Coluna | Uso |
|---|---|
| `tipo` | Código da situação da OS (ex.: `oficina_pronta`), `aprovacao`, `lembrete`, `confirmacao`, `padrao`, ou `*` para todos. |
| `nome_meta`, `idioma` | Nome e idioma do modelo na Meta (ex.: `pt_BR`). |
| `parametros` | Ordem das variáveis `{{1}}`, `{{2}}`… do corpo. Padrão `["texto"]`: o texto já montado da mensagem. Aceita `"link"`. |
| `status_meta` | `APPROVED` libera o uso. O webhook `message_template_status_update` atualiza. |

Regra: janela aberta (há registro em `wa_janela` com menos de 24 h) → texto livre. Janela fechada ou desconhecida →
modelo aprovado. Sem modelo aprovado → não chama a Meta; a mensagem fica pendente com "Sem modelo aprovado — envie pelo
link do WhatsApp", sem gastar tentativas.

## Webhook

Endereço: `https://<central>/webhooks/whatsapp` (GET de verificação e POST de eventos).
As rotas entram pelo roteador de mensagens do Serviços (`mooduo/web/mensagens_web.py`), então o `app.py` não muda.

* Assinatura ausente ou errada → 403 e nada gravado.
* Válida → grava o bruto em `wa_evento_entrada`, processa e responde 200.
* `statuses` (`sent`, `delivered`, `read`, `failed`) → `svc_notificacao.entrega_estado` / `entrega_em` pela `wa_mensagem_id`
  (wamid). Idempotente; evento atrasado não faz o estado voltar.
* `messages` (cliente respondeu) → atualiza `wa_janela` do número. Não há chat.
* `phone_number_id` desconhecido ou repetido em mais de uma empresa → gravado sem empresa e registrado no log.

## Tentativas

A fila mantém `MAX_TENTATIVAS = 3`. Erro passageiro (sem conexão, 429, 5xx, limites da Meta) conta uma tentativa.
Erro definitivo (4xx, token inválido, modelo inexistente, número sem WhatsApp) leva as tentativas ao máximo: não repete.

## O que falta (fora deste PR)

* A `svc.notificacao` ainda não sobe pelo `sync_outbox`; a subida do caixa para a central precisa ser feita.
* A descida do estado de entrega ao caixa depende da descida da sincronização (E16 do plano do PDV).
* Papel de instalação (central/caixa) de verdade: hoje é a trava `MOODUO_WA_CENTRAL`.

## Passos na Meta (Italo)

1. Business Manager verificado e app de desenvolvedor com o produto WhatsApp.
2. Em **WhatsApp › Configuração da API**: copiar o **ID do número de telefone** e o **ID da conta do WhatsApp Business**
   para `servicos.wa_phone_number_id` e `servicos.wa_waba_id`.
3. Em **Configurações do negócio › Usuários › Usuários do sistema**: criar um usuário do sistema, dar acesso ao app e à
   WABA e gerar um **token permanente** com `whatsapp_business_messaging` e `whatsapp_business_management` →
   `servicos.wa_token`.
4. Em **App › Configurações › Básico**: copiar o **Chave secreta do app** para `MOODUO_WA_APP_SECRET` no `.env` da central.
5. Em **WhatsApp › Configuração**: URL de callback `https://<central>/webhooks/whatsapp`, token de verificação igual a
   `MOODUO_WA_VERIFY_TOKEN`; assinar os campos `messages` (e `message_template_status_update`).
6. Em **WhatsApp › Modelos de mensagem**: criar e aprovar os modelos (categoria *utility*) e cadastrá-los em `wa_modelo`.

**Envio real só depois que o Italo autorizar** (`MOODUO_WHATSAPP_ENVIO_REAL=1`).
