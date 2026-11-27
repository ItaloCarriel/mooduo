-- Tipo de produto: conta de devolução de venda (dedução da receita) e de devolução de compra (baixa do estoque ou
-- da despesa). Só a coluna; o preenchimento padrão por tipo SPED é feito por regras_contabeis.semear_tipos().
ALTER TABLE catalogo_tipo_produto ADD COLUMN IF NOT EXISTS conta_devolucao_venda_id uuid REFERENCES fin_conta(id);
ALTER TABLE catalogo_tipo_produto ADD COLUMN IF NOT EXISTS conta_devolucao_compra_id uuid REFERENCES fin_conta(id);
