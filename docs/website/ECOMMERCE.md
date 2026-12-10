# E-commerce do Site

Em **Apps**, instale **E-commerce**. O módulo depende de **Site**, **Faturas** (pedidos de venda)
e **Cadastro de Produto**; não é instalado junto com o Site por padrão.

1. No app **Site**, abra **Sites**. A visão padrão é Kanban, com opção Lista, busca e filtros.
2. Crie e publique o site. Em **Site → E-commerce → Produtos**, abra um produto ativo da empresa,
   cadastre uma descrição/categoria se desejar e marque **Publicado na loja**.
3. Configure entrega e pagamento. As opções **Métodos de entrega**, **Prefixo do CEP**, **Formas de
   pagamento**, **Tokens de pagamentos**, **Atributos**, **Faixas de produtos** (selos da vitrine),
   **Limites de quantidade** e **Listas
   de preços** ficam no menu do Site, acessíveis de acordo com o acesso administrativo.
4. O menu público **Loja** abre catálogo, ficha, carrinho, consulta de entrega e finalização.
   A loja só existe para site no ar com o módulo instalado; desinstalar não apaga os pedidos.
5. O comprador recebe o número **WEB-…** no navegador. A equipe acompanha em **Pedidos**,
   **Pedidos não pagos** e **Relatórios**, podendo abrir um pedido e encaminhá-lo a **Vendas** como
   rascunho. Nenhum estoque é reservado, documento fiscal emitido ou contas a receber é baixado
   por apenas enviar o pedido. Valide o pedido e o frete cotado antes de confirmar/faturar.

Esta versão recebe pedidos com **formas de pagamento manuais**. Não coleta número de cartão,
não cria tokens nem invoca a InfinitePay, Pix ou cartão no site. Tokens são geridos por um
provedor homologado quando uma integração específica for habilitada. O status manual
“Pagamento informado” não representa conciliação ou baixa financeira.

A referência no Odoo 18 é a separação entre Website e eCommerce, com publicação de produtos,
carrinho e checkout: <https://www.odoo.com/documentation/18.0/applications/websites/ecommerce/checkout.html>.
