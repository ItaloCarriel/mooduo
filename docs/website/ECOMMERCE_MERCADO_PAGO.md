# Mercado Pago no e-commerce

A configuração é por empresa ativa. Na aplicação Mercado Pago, habilite Webhooks de
**Pagamentos**, gere a assinatura secreta, obtenha o Access Token da conta brasileira
e informe a origem pública HTTPS do Mooduo (não o endereço de uma página). O administrador
habilita Pix e/ou cartão de crédito em **Site → E-commerce → Configuração → Mercado Pago**.
As credenciais ficam cifradas e não aparecem na ficha. A versão da credencial é preservada
nos pedidos abertos para verificar avisos durante substituições de configuração.

Para baixa automática, selecione também um diário bancário ou caixa da empresa e
ative a opção. A baixa só é registrada após validar o pagamento e localizar uma
fatura de venda já lançada, no mesmo diário e com saldo integral igual ao pedido.
O checkout não emite fatura, não baixa rascunhos e não concilia o repasse ou as taxas.

O checkout é hospedado pelo provedor: nenhum campo de cartão é enviado ao Mooduo e nenhum
token de cartão é cadastrado pelo ERP. O dinheiro só altera a situação do pedido após a
notificação assinada e consulta autenticada à API compararem pedido, conta, valor, código,
moeda, meio e estado. Aprovação no retorno do navegador não é prova. Estorno ou chargeback
validado no provedor gera divergência para revisão, sem estorno contábil automático.
Link com envio incerto não é repetido automaticamente; confira na conta do Mercado Pago
antes de criar outra cobrança.

A versão foi desenvolvida para [Preferências Checkout Pro](https://www.mercadopago.com.br/developers/pt/reference/online-payments/checkout-pro-preferences/create-preference/post)
e [Webhooks de pagamentos](https://www.mercadopago.com.br/developers/pt/docs/checkout-pro-preferences/payment-notifications).
A validação local usa exclusivamente respostas simuladas. Antes de ativar em produção,
valide o domínio público e o recebimento de notificações na conta correta.
