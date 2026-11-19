ALTER TABLE fin_movimento_linha ADD COLUMN pis_credito numeric(16,2) NOT NULL DEFAULT 0;
ALTER TABLE fin_movimento_linha ADD COLUMN cofins_credito numeric(16,2) NOT NULL DEFAULT 0;
