-- mooduo_service: confirma??o do hor?rio pelo link p?blico e mensagens do agendamento (sal?o e barbearia). Idempotente.
ALTER TABLE svc_agendamento
  ADD COLUMN IF NOT EXISTS token_confirmacao text,
  ADD COLUMN IF NOT EXISTS confirmacao text,
  ADD COLUMN IF NOT EXISTS confirmacao_em timestamptz;
CREATE UNIQUE INDEX IF NOT EXISTS svc_agendamento_token_confirmacao_uq ON svc_agendamento (token_confirmacao)
  WHERE token_confirmacao IS NOT NULL;
ALTER TABLE svc_notificacao ALTER COLUMN ordem_id DROP NOT NULL;
ALTER TABLE svc_notificacao
  ADD COLUMN IF NOT EXISTS agendamento_id uuid REFERENCES svc_agendamento(id) ON DELETE CASCADE;
CREATE INDEX IF NOT EXISTS svc_notificacao_agendamento_idx ON svc_notificacao (agendamento_id);
