-- Cupom aplicado e janela de entrega escolhida no fechamento da compra
-- (snapshot no pedido): o desconto do cupom compõe o total e entra na
-- fatura como desconto efetivo das linhas; a janela é o texto mostrado
-- ao cliente. Os campos são do pedido, por isso a migração vive aqui.
ALTER TABLE venda_pedido
  ADD COLUMN IF NOT EXISTS cupom_codigo text,
  ADD COLUMN IF NOT EXISTS cupom_desconto_valor numeric(16,2),
  ADD COLUMN IF NOT EXISTS entrega_janela text;
