-- NFS-e municipal (Vilhena/RO WebISS ABRASF 2.02 e Porto Velho/RO API municipal) ao lado da NFS-e Nacional.
DO $$
DECLARE r record;
BEGIN
  FOR r IN
    SELECT conname FROM pg_constraint
    WHERE conrelid = 'fiscal_emitido'::regclass AND contype = 'c'
      AND pg_get_constraintdef(oid) ILIKE '%documento%'
  LOOP
    EXECUTE format('ALTER TABLE fiscal_emitido DROP CONSTRAINT %I', r.conname);
  END LOOP;
END $$;
ALTER TABLE fiscal_emitido ADD CONSTRAINT fiscal_emitido_documento_check
  CHECK (documento IN ('nfe','nfce','cte','mdfe','nfse_nacional','nfse_municipal'));
