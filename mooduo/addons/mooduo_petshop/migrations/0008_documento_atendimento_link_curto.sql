-- Termos dentro do pet e do atendimento: o documento passa a poder apontar para a OS (consulta, banho e tosa).
-- Aditiva: documentos antigos continuam valendo (ordem_id fica vazio).
ALTER TABLE petshop_documento ADD COLUMN IF NOT EXISTS ordem_id uuid REFERENCES svc_ordem(id) ON DELETE SET NULL;
CREATE INDEX IF NOT EXISTS petshop_documento_ordem ON petshop_documento (ordem_id);
CREATE INDEX IF NOT EXISTS petshop_documento_ativo ON petshop_documento (ativo_id);

-- Link curto para o tutor (/t/<codigo>). Não tem RLS de propósito, como site_endereco: o tutor abre o link sem login e
-- a rota precisa descobrir a empresa pelo código. O código é aleatório (10 caracteres) e só aponta para um documento.
CREATE TABLE IF NOT EXISTS petshop_link_curto (
  codigo       text PRIMARY KEY,
  company_id   uuid NOT NULL REFERENCES core_company(id),
  documento_id uuid NOT NULL REFERENCES petshop_documento(id) ON DELETE CASCADE,
  criado_em    timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX IF NOT EXISTS petshop_link_curto_documento ON petshop_link_curto (documento_id);
