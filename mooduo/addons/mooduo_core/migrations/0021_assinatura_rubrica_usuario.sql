-- Rubrica do usuário: imagem desenhada na tela ou importada (PNG), usada nos documentos.
ALTER TABLE core_user ADD COLUMN IF NOT EXISTS assinatura_imagem bytea;
