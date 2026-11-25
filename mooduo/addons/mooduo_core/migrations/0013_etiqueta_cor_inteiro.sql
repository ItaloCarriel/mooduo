-- Etiqueta gerencial no modelo do Odoo: cor é índice 0–11 (não hex) e a empresa é preenchida pelo sistema,
-- para o "Criar" na hora funcionar como nas outras relações.
ALTER TABLE etiqueta_gerencial ALTER COLUMN company_id DROP NOT NULL;
ALTER TABLE etiqueta_gerencial DROP COLUMN IF EXISTS cor;
ALTER TABLE etiqueta_gerencial ADD COLUMN cor integer NOT NULL DEFAULT 1 CHECK (cor BETWEEN 0 AND 11);
