# InfinitePay — Checkout Integrado

Recebimento por Pix e cartão com link de checkout da InfinitePay, ligado ao
fechamento da compra (`/entregas/fechamento/<pedido>`) e à cobrança de títulos
a receber (Financeiro › InfinitePay).

## Como funciona (e por que é seguro)

1. O cliente escolhe **Pagar com InfinitePay** na etapa de pagamento e clica
   em **Finalizar pagamento**. O Mooduo confirma a compra pelo caminho normal
   (pedido, fatura lançada com uma parcela a receber, contabilidade, estoque)
   e cria o link **no servidor**: `POST {url_base}/links` com `handle`,
   `order_nsu` (referência interna da cobrança), `items` com `price` em
   **centavos inteiros** (R$ 79,90 → `7990`), `redirect_url` e `webhook_url`.
   A chave (`inchk_...`) vai só no cabeçalho `X-Api-Key`, nunca ao navegador.
   O cliente é redirecionado para a URL do checkout.
2. **Webhook** `POST /api/infinitepay/aviso/<empresa>`: não tem assinatura,
   então o payload nunca é confiado. O Mooduo registra o aviso e confirma na
   hora com `POST {url_base}/payment_check` (`handle`, `order_nsu`,
   `transaction_nsu`, `slug`). Só baixa o título se `paid: true` **e** o valor
   (`amount`/`paid_amount`) conferir com o total da cobrança. Responde `200`
   em sucesso/idempotência (aviso repetido não duplica baixa) e `400` quando
   ainda não confirmado, para a InfinitePay reenviar; o evento também fica na
   fila de reconsulta automática do agendador.
3. **Retorno** `GET /infinitepay/retorno/<empresa>`: os parâmetros da URL só
   disparam a mesma conferência server-side. Se confirmado, mostra
   "Pagamento confirmado"; senão, "Aguardando confirmação" com botão
   **Verificar de novo**. Voltar para essa página nunca libera o pedido.
4. Falha ao criar o link deixa a cobrança **incerta** e bloqueia novo link
   para o mesmo título até conferência no painel InfinitePay — é o que evita
   cobrança duplicada. Cobrança já aberta devolve o mesmo link.

## Configuração (administrador)

Financeiro › InfinitePay › **Conta recebedora** › cadastrar/editar:

- **InfiniteTag (handle)** sem `$`;
- **Chave da API** (`inchk_...`): colada na tela, guardada cifrada no banco
  (requer `MOODUO_CHAVE_CIFRA_INFINITEPAY` no `.env` do servidor) e nunca
  exibida de volta. Não envie a chave por chat/e-mail.
- **Ambiente**: Produção ou Sandbox (testes);
- **URL base da API**: produção é `https://api.checkout.infinitepay.io`.
  Na sandbox, cole a URL base informada pela InfinitePay para a sua conta de
  testes (não há uma sandbox pública única);
- **URL pública HTTPS do Mooduo**: base pública do sistema (ex.:
  `https://app.mooduo.com.br`). É dela que saem o webhook
  (`/api/infinitepay/aviso/<empresa>`) e o retorno
  (`/infinitepay/retorno/<empresa>`) enviados à InfinitePay — não precisa
  cadastrar essas URLs no painel deles, elas vão em cada link criado;
- **Diário do recebível**: onde a baixa é lançada;
- **Ativo**: desligado (ou sem chave/handle), o método some do fechamento.

Botão **Testar credenciais**: confere handle, ambiente, URLs e se a chave
cadastrada abre no servidor, **sem criar cobrança** — a API não tem endpoint
inofensivo de validação, então o teste não prova que a chave é aceita pela
InfinitePay. A prova é o pagamento em sandbox, abaixo.

Pré-requisito na InfinitePay: habilitar o **Checkout Integrado** na conta
(app/Conta Web › Checkout) e gerar a chave de API da conta (sandbox ou
produção, conforme o ambiente escolhido).

## Roteiro de validação em sandbox (ponta a ponta)

1. Configure a conta com Ambiente = **Sandbox**, handle e chave da conta de
   testes, URL base da sandbox e a URL pública do Mooduo. Clique em
   **Testar credenciais** e confira a mensagem.
2. Crie um pedido de teste de valor baixo (ex.: R$ 1,00 ou mais) e abra o
   fechamento: `/entregas/fechamento/<pedido>`.
3. Escolha **Pagar com InfinitePay** e **Finalizar pagamento**. Você deve cair
   no checkout sandbox da InfinitePay com o valor certo.
4. Pague no checkout sandbox (Pix ou cartão de teste, conforme a conta).
5. Confira: você volta para `/infinitepay/retorno/...` com **Pagamento
   confirmado**; em Financeiro › InfinitePay a cobrança está **baixada** com
   link para a baixa; a parcela da fatura está paga uma única vez.
6. Repita pagando e fechando a aba antes do retorno: o webhook sozinho deve
   baixar o título em instantes.

### Se o webhook não chegar

- A **URL pública** configurada precisa ser alcançável pela internet em HTTPS
  (não `localhost`, não IP interno) e ser a do ambiente onde o Mooduo roda.
- Confira em Financeiro › InfinitePay o estado da cobrança e o detalhe da
  conferência; use **Reconsultar pagamentos pendentes** para forçar nova
  consulta.
- Nos logs do servidor, procure `Aviso InfinitePay recebido` e
  `Verificação InfinitePay` (a chave nunca é logada). Sem a primeira linha, o
  aviso não chegou — problema de URL pública/rede. Com aviso e resultado
  `pendente`, a InfinitePay ainda não confirmou; `divergencia` indica valor
  diferente do título.
- Enquanto não confirmar, o título fica em aberto — nenhum pedido é liberado
  só pelo retorno do navegador.

## Limites conhecidos

- Pagamento de **parcela única** por link (o parcelamento no cartão é da
  InfinitePay). Fatura com várias parcelas: cobre pelo título em Financeiro.
- Sem estorno, recorrência ou split pela API; repasse precisa de conciliação
  no extrato.
