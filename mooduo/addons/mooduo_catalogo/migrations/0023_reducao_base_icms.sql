-- Redução da base de cálculo do ICMS (CST 20): percentual, fundamento (norma/anexo/item) e condição que o sistema não confere.
-- Vale na regra do NCM/CEST por estado (fiscal_tributacao), no grupo de tributação e no produto. Idempotente: pode rodar de novo.
ALTER TABLE fiscal_tributacao
  ADD COLUMN IF NOT EXISTS icms_reducao_base_percentual numeric(9,4),
  ADD COLUMN IF NOT EXISTS icms_reducao_base_fundamento text,
  ADD COLUMN IF NOT EXISTS icms_reducao_base_condicao text;
ALTER TABLE fiscal_grupo_tributacao
  ADD COLUMN IF NOT EXISTS icms_reducao_base_percentual numeric(9,4),
  ADD COLUMN IF NOT EXISTS icms_reducao_base_fundamento text,
  ADD COLUMN IF NOT EXISTS icms_reducao_base_condicao text;
ALTER TABLE core_produto
  ADD COLUMN IF NOT EXISTS icms_reducao_base_percentual numeric(9,4),
  ADD COLUMN IF NOT EXISTS icms_reducao_base_fundamento text,
  ADD COLUMN IF NOT EXISTS icms_reducao_base_condicao text;

DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['fiscal_tributacao', 'fiscal_grupo_tributacao', 'core_produto'] LOOP
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid = t::regclass AND conname = t || '_icms_reducao_base_ck') THEN
      EXECUTE format('ALTER TABLE %I ADD CONSTRAINT %I CHECK (icms_reducao_base_percentual IS NULL OR '
                     '(icms_reducao_base_percentual > 0 AND icms_reducao_base_percentual < 100))',
                     t, t || '_icms_reducao_base_ck');
    END IF;
  END LOOP;
END $$;
