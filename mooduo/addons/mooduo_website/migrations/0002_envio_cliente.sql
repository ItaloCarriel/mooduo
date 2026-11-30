-- Mensagem do site vira cliente: guarda o cadastro (core.parceiro) achado ou criado a partir do formulário.
ALTER TABLE site_envio ADD COLUMN IF NOT EXISTS parceiro_id uuid REFERENCES core_parceiro(id) ON DELETE SET NULL;
CREATE INDEX IF NOT EXISTS site_envio_parceiro ON site_envio (parceiro_id);
