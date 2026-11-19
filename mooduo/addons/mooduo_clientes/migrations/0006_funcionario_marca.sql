-- Marca de vendedor e o ativo da pessoa. A lista de vendedor e a de cobrador
-- usam a marca de funcionário junto com a marca de cada um, e só quem está ativo.
ALTER TABLE core_parceiro ADD COLUMN IF NOT EXISTS eh_vendedor boolean NOT NULL DEFAULT false;
ALTER TABLE core_parceiro ADD COLUMN IF NOT EXISTS ativo boolean NOT NULL DEFAULT true;
