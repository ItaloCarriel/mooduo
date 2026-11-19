-- Dados fiscais do item da NF-e: grupo de tributação, crédito de ICMS e ICMS apurado na entrada.
ALTER TABLE entrada_item ADD COLUMN grupo_tributacao_id uuid REFERENCES fiscal_grupo_tributacao(id) ON DELETE SET NULL;
ALTER TABLE entrada_item ADD COLUMN icms_credito numeric(14,2) NOT NULL DEFAULT 0;
ALTER TABLE entrada_item ADD COLUMN icms_apurado numeric(14,2) NOT NULL DEFAULT 0;
ALTER TABLE entrada_item ADD COLUMN custo_adicional numeric(14,2) NOT NULL DEFAULT 0;
ALTER TABLE entrada_item ADD COLUMN apuracao text;
