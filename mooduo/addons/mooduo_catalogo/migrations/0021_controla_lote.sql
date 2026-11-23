-- Controle de lote por produto (medicamentos e vacinas): a entrada exige lote e validade.
ALTER TABLE core_produto ADD COLUMN IF NOT EXISTS controla_lote boolean NOT NULL DEFAULT false;
