-- mooduo_dfe 0.1.0 — certificado digital A1 no cadastro da empresa
ALTER TABLE core_company
  ADD COLUMN cert_pfx       bytea,
  ADD COLUMN cert_senha_enc text,
  ADD COLUMN cert_titular   text,
  ADD COLUMN cert_cnpj      text,
  ADD COLUMN cert_validade  timestamptz;
