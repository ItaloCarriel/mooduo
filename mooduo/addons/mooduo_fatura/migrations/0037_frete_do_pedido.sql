-- Frete escolhido na simulação por CEP (transportadora instalável: Correios, Uber Direct, 99).
-- O valor compõe o total da compra e vira linha própria na fatura; vazio = frete a combinar.
ALTER TABLE venda_pedido
  ADD COLUMN IF NOT EXISTS frete_valor numeric(16,2),
  ADD COLUMN IF NOT EXISTS frete_transportadora text,
  ADD COLUMN IF NOT EXISTS frete_servico text,
  ADD COLUMN IF NOT EXISTS frete_prazo text,
  ADD COLUMN IF NOT EXISTS frete_cep_destino text,
  ADD COLUMN IF NOT EXISTS frete_referencia text;
