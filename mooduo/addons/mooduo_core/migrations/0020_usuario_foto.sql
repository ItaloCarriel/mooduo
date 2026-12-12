-- Foto do usuário (cadastro igual ao do parceiro; exibida redonda no formulário e na barra superior).
ALTER TABLE core_user ADD COLUMN IF NOT EXISTS foto bytea;
