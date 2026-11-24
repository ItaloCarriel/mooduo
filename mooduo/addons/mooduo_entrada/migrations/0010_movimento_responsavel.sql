-- Estoque simples: o movimento lembra quem lançou, para quem/de quem foi (parceiro), o motivo e uma observação.
ALTER TABLE estoque_movimento ADD COLUMN IF NOT EXISTS usuario_id uuid REFERENCES core_user(id) ON DELETE SET NULL;
ALTER TABLE estoque_movimento ADD COLUMN IF NOT EXISTS parceiro_id uuid REFERENCES core_parceiro(id) ON DELETE SET NULL;
ALTER TABLE estoque_movimento ADD COLUMN IF NOT EXISTS motivo text;
ALTER TABLE estoque_movimento ADD COLUMN IF NOT EXISTS observacao text;
CREATE INDEX IF NOT EXISTS estoque_movimento_parceiro ON estoque_movimento (parceiro_id) WHERE parceiro_id IS NOT NULL;
