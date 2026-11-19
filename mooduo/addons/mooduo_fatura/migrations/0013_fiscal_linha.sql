-- Dados fiscais gravados em cada item da fatura (base do SPED).
ALTER TABLE fin_movimento_linha ADD COLUMN ncm text;
ALTER TABLE fin_movimento_linha ADD COLUMN cest text;
ALTER TABLE fin_movimento_linha ADD COLUMN grupo_tributacao_id uuid;
ALTER TABLE fin_movimento_linha ADD COLUMN cfop text;
ALTER TABLE fin_movimento_linha ADD COLUMN cst_icms text;
ALTER TABLE fin_movimento_linha ADD COLUMN icms_base numeric(16,2) NOT NULL DEFAULT 0;
ALTER TABLE fin_movimento_linha ADD COLUMN icms_aliquota numeric(7,4) NOT NULL DEFAULT 0;
ALTER TABLE fin_movimento_linha ADD COLUMN icms_valor numeric(16,2) NOT NULL DEFAULT 0;
ALTER TABLE fin_movimento_linha ADD COLUMN icms_st_valor numeric(16,2) NOT NULL DEFAULT 0;
ALTER TABLE fin_movimento_linha ADD COLUMN ipi_valor numeric(16,2) NOT NULL DEFAULT 0;
ALTER TABLE fin_movimento_linha ADD COLUMN pis_valor numeric(16,2) NOT NULL DEFAULT 0;
ALTER TABLE fin_movimento_linha ADD COLUMN cofins_valor numeric(16,2) NOT NULL DEFAULT 0;
ALTER TABLE fin_movimento_linha ADD COLUMN icms_credito numeric(16,2) NOT NULL DEFAULT 0;
ALTER TABLE fin_movimento_linha ADD COLUMN icms_apurado numeric(16,2) NOT NULL DEFAULT 0;
ALTER TABLE fin_movimento_linha ADD COLUMN custo_adicional numeric(16,2) NOT NULL DEFAULT 0;
ALTER TABLE fin_movimento_linha ADD COLUMN apuracao text;
