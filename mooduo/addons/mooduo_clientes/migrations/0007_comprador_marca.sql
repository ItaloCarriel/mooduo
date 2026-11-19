-- Marca de comprador no cadastro de parceiro (como vendedor, cobrador e técnico).
ALTER TABLE core_parceiro ADD COLUMN IF NOT EXISTS eh_comprador boolean NOT NULL DEFAULT false;
