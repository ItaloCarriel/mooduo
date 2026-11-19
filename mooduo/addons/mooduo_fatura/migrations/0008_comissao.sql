-- Comissão do vendedor/comprador: provisão na fatura e fatura de comissão gerada pelos itens do diário.
ALTER TABLE fin_movimento_linha DROP CONSTRAINT IF EXISTS fin_movimento_linha_tipo_linha_check;
ALTER TABLE fin_movimento_linha ADD CONSTRAINT fin_movimento_linha_tipo_linha_check CHECK (tipo_linha IN (
  'produto', 'contrapartida', 'imposto', 'custo', 'lancamento', 'secao', 'nota', 'comissao'));

ALTER TABLE fin_movimento ADD COLUMN vendedor_id uuid REFERENCES core_parceiro(id);
ALTER TABLE fin_movimento ADD COLUMN comprador_id uuid REFERENCES core_parceiro(id);
ALTER TABLE fin_movimento ADD COLUMN comissao_percentual numeric(8,4) NOT NULL DEFAULT 0;
ALTER TABLE fin_movimento ADD COLUMN comissao_valor numeric(16,2) NOT NULL DEFAULT 0;
ALTER TABLE fin_movimento_linha ADD COLUMN comissao_fatura_id uuid REFERENCES fin_movimento(id) ON DELETE SET NULL;
ALTER TABLE compra_pedido ADD COLUMN comprador_id uuid REFERENCES core_parceiro(id);
ALTER TABLE compra_pedido ADD COLUMN comissao_percentual numeric(8,4) NOT NULL DEFAULT 0;
