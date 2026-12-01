-- mooduo_service: preco e comissao padrao do servico (salao e barbearia). Idempotente.
ALTER TABLE svc_tipo
  ADD COLUMN IF NOT EXISTS preco numeric(14,2) NOT NULL DEFAULT 0,
  ADD COLUMN IF NOT EXISTS comissao_percentual numeric(8,4) NOT NULL DEFAULT 0;
