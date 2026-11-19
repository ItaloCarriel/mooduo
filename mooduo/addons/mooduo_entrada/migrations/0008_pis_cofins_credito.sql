-- Crédito de PIS e COFINS do item da entrada (lucro real, não cumulativo).
ALTER TABLE entrada_item ADD COLUMN pis_credito numeric(14,2) NOT NULL DEFAULT 0;
ALTER TABLE entrada_item ADD COLUMN cofins_credito numeric(14,2) NOT NULL DEFAULT 0;
