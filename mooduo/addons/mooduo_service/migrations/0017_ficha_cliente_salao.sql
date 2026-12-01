-- mooduo_service: ficha da cliente do sal?o e da barbearia (anamnese, alergias, prefer?ncias). Idempotente.
ALTER TABLE core_parceiro
  ADD COLUMN IF NOT EXISTS salao_anamnese text,
  ADD COLUMN IF NOT EXISTS salao_alergias text,
  ADD COLUMN IF NOT EXISTS salao_preferencias text;
