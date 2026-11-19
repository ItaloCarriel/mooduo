-- A alíquota do IBS fica no cadastro do estado e do município; o NCM guarda só a redução do produto.
DROP TABLE IF EXISTS fiscal_ibs_uf;
DROP TABLE IF EXISTS fiscal_ibs_municipio;
ALTER TABLE fiscal_ncm ADD COLUMN IF NOT EXISTS ibs_reducao_percentual numeric(9,4);
