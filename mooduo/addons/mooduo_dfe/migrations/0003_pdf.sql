-- mooduo_dfe 0.1.0 — DANFE/DACTE em PDF anexado ao documento
ALTER TABLE dfe_documento
  ADD COLUMN pdf    bytea,
  ADD COLUMN pdf_em timestamptz;
