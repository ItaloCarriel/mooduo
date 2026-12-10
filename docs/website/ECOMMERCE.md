# E-commerce do Site

Em **Apps**, instale **E-commerce**. O módulo depende de **Site**, **Faturas** (pedidos de venda)
e **Cadastro de Produto**; não é instalado junto com o Site por padrão.

1. No app **Site**, abra **Sites**. A visão padrão é Kanban, com opção Lista, busca e filtros.
2. Crie e publique o site. Em **Site → E-commerce → Produtos**, abra um produto ativo da empresa,
   cadastre foto, descrição e categoria e marque **Publicado na loja**. Um SKU publicado pode
   ter atributos, faixa visual, faixa de quantidade e preço específico do site.
3. Configure uma forma de entrega (retirada ou entrega com valor e prefixos de CEP).
4. Escolha as formas de pagamento que a empresa vai oferecer:
   * **InfinitePay**: configure a conta, chave, URL pública e diário em **Financeiro → InfinitePay**.
     Depois habilite a conta no menu **Site → Configuração → InfinitePay**. O checkout hospedado
     tem cartão; o Pix pode ser habilitado junto. A API não permite oferecer somente Pix na InfinitePay.
   * **Mercado Pago**: em **Site → Configuração → Mercado Pago**, cadastre a conta e o segredo
     de notificações, a URL pública e habilite Pix, cartão ou ambos. Consulte
     [o guia de configuração](ECOMMERCE_MERCADO_PAGO.md).
   * As formas manuais continuam disponíveis, se cadastradas. Não significam pagamento confirmado.
5. O menu público **Loja** abre catálogo, ficha com foto, seletor de quantidade e carrinho.
   O comprador seleciona entrega, pagamento e confirma. O servidor recalcula preço e frete.
   A confirmação cria um pedido `WEB-…`; a página mostra o link assim que o provedor o gerar.
   Pix/QR Code e os dados de cartão são apresentados **no ambiente hospedado pelo provedor**.
6. O aviso assíncrono inicia uma consulta aos dados do provedor. Só conta correta, referência correta
   e pagamento aprovado de valor compatível confirmam o pedido. Notificação repetida não cria pedido,
   link nem recebimento em dobro. Um retorno com resposta incerta não dispara outro link automaticamente.
7. Veja os resultados em **Pedidos**, **Pedidos não pagos** e **Relatórios**. A equipe revisa e
   encaminha o pedido para **Vendas** como rascunho, confirma o atendimento e lança a fatura.
   Quando foi habilitada a baixa automática, ela exige a fatura lançada no diário configurado
   e o saldo compatível. O eventual repasse e as taxas do provedor continuam sendo conciliados à parte.

A loja só existe para site no ar com o módulo instalado; desinstalar não apaga pedidos.
Em checkout online, o agendador precisa estar ativo. A aplicação **não guarda dados de cartão**
nem cria tokens nesses checkouts hospedados. A tela Tokens informa esse limite. Estornos,
chargebacks, devoluções e documentos fiscais seguem o fluxo administrativo e do provedor.

## Homologação

Primeiro teste catálogo, publicação, carrinho, frete e o valor final em uma empresa descartável.
O teste automatizado simula as respostas e os avisos dos provedores; isso não movimenta dinheiro.
Para homologação financeira real, use um ambiente isolado e o procedimento do provedor.
O fluxo operacional do Mooduo recusa transações de teste do Mercado Pago; a prévia local simula aprovações.
A InfinitePay documenta que não tem sandbox público: uma
verificação pelo serviço real precisa de autorização específica e valor controlado.
Nunca use cartões reais em um ambiente de teste.

Referências oficiais:
- [Checkout do Odoo 18](https://www.odoo.com/documentation/18.0/applications/websites/ecommerce/checkout.html).
- [InfinitePay: documentação do Checkout](https://www.infinitepay.io/checkout-documentacao).
- [Mercado Pago: Checkout Pro](https://www.mercadopago.com.br/developers/pt/docs/checkout-pro/overview).
