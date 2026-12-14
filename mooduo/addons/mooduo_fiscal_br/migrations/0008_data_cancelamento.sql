-- mooduo_fiscal_br — data e hora OFICIAIS do cancelamento (etapa 6a do plano contábil; spec do Fiscal §3).
-- CHECK 'cancelada <=> data preenchida' (spec do Fiscal, 0009 da spec): NAO entra aqui. A 0009 virou o backfill; o CHECK
-- vai numa migracao de NUMERO A DEFINIR, depois do backfill com relatorio zerado (parecer do Contador 7.1, ressalva 2).
-- data_cancelamento é o INSTANTE do autorizador (dhRegEvento na NF-e/NFC-e/CT-e/MDF-e, dhProc na NFS-e), nunca o
-- dhEvento do pedido. A data contábil é esse instante no fuso da empresa (clock.local). Só estrutura: idempotente.
-- Reverso: migrations_reverso/0008_reverso.sql.
ALTER TABLE fiscal_emitido ADD COLUMN IF NOT EXISTS data_cancelamento timestamptz;
ALTER TABLE fiscal_emitido ADD COLUMN IF NOT EXISTS data_cancelamento_origem text;
DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fiscal_emitido_dcanc_origem_check') THEN
    ALTER TABLE fiscal_emitido ADD CONSTRAINT fiscal_emitido_dcanc_origem_check
      CHECK (data_cancelamento_origem IS NULL OR data_cancelamento_origem IN ('retorno','estimada','local'));
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fiscal_emitido_dcanc_par_check') THEN
    ALTER TABLE fiscal_emitido ADD CONSTRAINT fiscal_emitido_dcanc_par_check
      CHECK ((data_cancelamento IS NULL) = (data_cancelamento_origem IS NULL));
  END IF;
  -- limite folgado: 00:00 do dia da emissão no fuso mais a leste do Brasil (-02:00) = 02:00 UTC desse dia
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fiscal_emitido_dcanc_emissao_check') THEN
    ALTER TABLE fiscal_emitido ADD CONSTRAINT fiscal_emitido_dcanc_emissao_check
      CHECK (data_cancelamento IS NULL OR data_documento IS NULL
             OR data_cancelamento >= timezone('UTC', data_documento::timestamp + interval '2 hours'));
  END IF;
END $$;
CREATE INDEX IF NOT EXISTS fiscal_emitido_cancelamento
  ON fiscal_emitido (company_id, data_cancelamento) WHERE data_cancelamento IS NOT NULL;
