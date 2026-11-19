-- Regime a que o grupo vale: normal (lucro presumido/real) ou simples (Simples Nacional e MEI). Vazio: qualquer.
ALTER TABLE fiscal_grupo_tributacao ADD COLUMN IF NOT EXISTS regime text;
