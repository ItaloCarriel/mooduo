-- Dados comerciais e saldo na linha da fatura; parceiro na parcela.
ALTER TABLE fin_movimento_linha ADD COLUMN codigo text;
ALTER TABLE fin_movimento_linha ADD COLUMN subtotal numeric(16,2) NOT NULL DEFAULT 0;
ALTER TABLE fin_movimento_linha ADD COLUMN valor_desconto numeric(16,2) NOT NULL DEFAULT 0;
ALTER TABLE fin_movimento_linha ADD COLUMN total numeric(16,2) NOT NULL DEFAULT 0;
ALTER TABLE fin_movimento_linha ADD COLUMN saldo numeric(16,2) NOT NULL DEFAULT 0;
ALTER TABLE fin_parcela ADD COLUMN parceiro_id uuid REFERENCES core_parceiro(id);

UPDATE fin_movimento_linha SET saldo = debito - credito;
UPDATE fin_movimento_linha l
   SET codigo = COALESCE(NULLIF(p.gtin, ''), p.sku)
  FROM core_produto p WHERE p.id = l.produto_id;
UPDATE fin_movimento_linha SET subtotal = round(quantidade * preco_unitario, 2)
 WHERE tipo_linha = 'produto';
UPDATE fin_movimento_linha SET valor_desconto = round(subtotal * desconto / 100, 2),
       total = subtotal - round(subtotal * desconto / 100, 2)
 WHERE tipo_linha = 'produto';
UPDATE fin_parcela p SET parceiro_id = m.parceiro_id FROM fin_movimento m WHERE m.id = p.movimento_id;
