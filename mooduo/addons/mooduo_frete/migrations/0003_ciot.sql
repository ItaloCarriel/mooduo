-- mooduo_frete 0.3.0 — CIOT pela API da ANTT (declaração, encerramento e cancelamento).
ALTER TABLE frete_veiculo ADD COLUMN IF NOT EXISTS n_eixos integer;
ALTER TABLE frete_viagem
  ADD COLUMN IF NOT EXISTS ciot_estado text,
  ADD COLUMN IF NOT EXISTS ciot_verificador text,
  ADD COLUMN IF NOT EXISTS ciot_protocolo text,
  ADD COLUMN IF NOT EXISTS ciot_aviso text,
  ADD COLUMN IF NOT EXISTS ciot_motivo text,
  ADD COLUMN IF NOT EXISTS ciot_destinatario text,
  ADD COLUMN IF NOT EXISTS ciot_fim_viagem date,
  ADD COLUMN IF NOT EXISTS ciot_distancia integer,
  ADD COLUMN IF NOT EXISTS ciot_natureza text;
