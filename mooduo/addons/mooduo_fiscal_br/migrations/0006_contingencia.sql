-- NFC-e emitida sem a SEFAZ (tpEmis 9) fica em contingência até a autorização.
DO $$
DECLARE r record;
BEGIN
  FOR r IN
    SELECT conname FROM pg_constraint
    WHERE conrelid = 'fiscal_emitido'::regclass AND contype = 'c'
      AND pg_get_constraintdef(oid) ILIKE '%situacao%'
  LOOP
    EXECUTE format('ALTER TABLE fiscal_emitido DROP CONSTRAINT %I', r.conname);
  END LOOP;
END $$;
ALTER TABLE fiscal_emitido ADD CONSTRAINT fiscal_emitido_situacao_check
  CHECK (situacao IN ('rascunho','assinada','autorizada','denegada','rejeitada','cancelada','inutilizada','contingencia'));
