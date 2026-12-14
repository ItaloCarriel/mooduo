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
* `phone_number_id` desconhecido ou repetido em mais de uma empresa → vai para a quarentena `wa_evento_quarentena` e é registrado no log.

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

## Revisão do PR #222: segredos fora da sincronização e quarentena

### B1 — token fora de `settings_value`

`settings.value` publica na sincronização (`_sync_publish = True`), e o payload leva o valor gravado. Por isso o token
não fica mais em `settings_value`:

* **`wa_credencial`** (uma linha por empresa): `company_id NOT NULL`, `phone_number_id`, `waba_id` (cópias, não são
  segredos), `token_enc` (token cifrado), `kid`, `criado_em`, `atualizado_em`. RLS `FORCE` só pela empresa.
* **`wa_credencial_arquivo`**: guarda, cifrada, a chave antiga da Evolution (`servicos.wa_chave`). Nada é apagado.
* **Cifra**: o mecanismo do `mooduo_email/cripto.py` (Fernet, chave derivada de `MOODUO_SECRET_KEY`), com **rótulo
  próprio do WhatsApp** na derivação (`mooduo-whatsapp-credencial`; o SMTP continua com `mooduo-email-smtp`). Nenhuma
  cifra nova: o `cripto.py` só ganhou o parâmetro opcional `rotulo`, com o do SMTP como padrão.
  `kid` = `mooduo-whatsapp-credencial:sha256(MOODUO_SECRET_KEY)`. Valores cifrados pela versão 0.1 (rótulo do SMTP)
  continuam legíveis: a leitura tenta o rótulo novo, cai no antigo e regrava com o novo; o agendador também regrava o que
  sobrar. Se a chave do servidor mudar, o token precisa ser digitado de novo.
* **Fora da sincronização**: a sincronização só publica pelo ORM, para modelos com `_sync_publish`. Essas tabelas não têm
  modelo publicado (o manifesto declara `sync.publish: []`). Teste: `test_tabelas_novas_ficam_fora_da_sincronizacao`.
* **Tela** (Configurações › WhatsApp): continua com o campo `servicos.wa_token`. O `mooduo_settings` tem um ponto de
  extensão para segredos guardados fora de `settings_value`: `registrar_guarda_segredo(chave, gravar=..., definido=...)`.
  O `mooduo_whatsapp` registra `servicos.wa_token` e `servicos.wa_chave` ao carregar (`__init__.py`). `set_values`
  entrega o valor ao guarda (cifrado em `wa_credencial`/`wa_credencial_arquivo`) e `get_values_info` devolve só o
  marcador "definido" ou nada. Sem troca de função em tempo de execução, sem mexer no `app.py` nem no template. Em branco
  mantém; "Limpar" apaga o token da `wa_credencial` (o arquivo da Evolution fica). Se a tabela do módulo ainda não
  existir, o guarda recusa e o valor segue o caminho normal (a sincronização continua pulando essas chaves).
* **Valores antigos**: `migrar_segredos_antigos` copia, cifrado, `servicos.wa_token` para `wa_credencial` e
  `servicos.wa_chave` para `wa_credencial_arquivo`, e só depois esvazia o valor em `settings_value` (`value = NULL`; a
  linha fica). O repositório não tem gancho Python pós-migração, então roda na **primeira volta do agendador**
  (`tick_envio` → `mooduo_service.envio.migrar_segredos_whatsapp`, uma vez por processo; de novo na volta seguinte se
  falhar), sem depender de alguém abrir a tela. Idempotente: um token já guardado não é sobrescrito e o arquivo da
  Evolution guarda o primeiro valor. Gravar pela tela também move antes o que houver de antigo daquela empresa (a leitura
  da tela não migra nada). O SQL não cifra com Fernet, por isso
  a migração 0002 só cria as tabelas.
* **Sincronização**: `mooduo_sync/models.py` não publica nenhuma configuração `type: secret` de qualquer settings.yaml
  (entre elas `servicos.wa_token`, `servicos.wa_chave` e o CSC da NFC-e). As demais configurações seguem iguais. Eventos antigos já gravados na
  `sync_outbox` com esses segredos não foram alterados.
* Linhas globais (`company_id` nulo) dessas chaves não cabem nas tabelas por empresa: ficam em `settings_value`, não
  sincronizam e a tela não mostra o conteúdo.

### B2 — eventos sem empresa

* `wa_evento_entrada.company_id` agora é `NOT NULL`, e a política de RLS não libera mais linhas sem empresa.
* **`wa_evento_quarentena`**: eventos de número desconhecido, de número repetido em mais de uma empresa ou com corpo
  ilegível. RLS `FORCE` com política que só libera quando a transação marca `mooduo.wa_sistema = '1'` (`SET LOCAL`),
  feito só pelo webhook. O repositório não tem papel de sistema separado (o papel da aplicação é dono das tabelas), então
  `REVOKE` não resolveria. É uma separação lógica, não um papel de banco diferente.
* A migração 0002 move (copia e tira) os eventos antigos sem empresa da `wa_evento_entrada` para a quarentena.
* Log estruturado: `extra={"evento": "wa_webhook_quarentena", "motivo": ..., "phone_number_id": ...}`.
* A 0001 não está no `main`, mas pode já ter rodado em bancos do branch; por isso a mudança ficou numa 0002 nova.
