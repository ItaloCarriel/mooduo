-- mooduo_loja_roupas 0.2.0 — grupo de tributação do modelo.
-- O mesmo campo do Cadastro de Produto (core_produto.grupo_tributacao_id): ao gerar as variações, o produto de cada uma
-- recebe o grupo e, por ele, CFOP, CST/CSOSN do ICMS, CST de PIS/COFINS e IBS/CBS. Sem grupo, vale a tributação do NCM.

ALTER TABLE loja_modelo ADD COLUMN grupo_tributacao_id uuid REFERENCES fiscal_grupo_tributacao(id);
