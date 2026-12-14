-- mooduo_fiscal_br: CHECK "cancelada <=> data de cancelamento" (parecer do Contador 7.1 ressalva 2, 12.6; spec do Fiscal).
-- Entra DEPOIS do backfill (0009) e do relatorio. Toda cancelada tem data_cancelamento (e, pelo CHECK da 0008, a
-- origem); toda nota com data esta cancelada. A baixa so no sistema deixou de existir (#205): nenhum codigo grava
-- cancelada sem data (fila.py e cancelamento.campos).
-- Contagem em copia de producao de 14/12/2026 (apos 0008 e 0009): 0 notas canceladas, 0 violacoes. Se houver violacao
-- (outra base, legado), a constraint entra NOT VALID: vale para gravacoes novas e a validacao fica para depois do
-- relatorio data-cancelamento zerado (ALTER TABLE ... VALIDATE CONSTRAINT ...). Nada e alterado nas linhas existentes.
-- Idempotente. Reverso: migrations_reverso/0012_reverso.sql.
DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fiscal_emitido_cancelada_data_check') THEN
    IF EXISTS (SELECT 1 FROM fiscal_emitido WHERE (situacao = 'cancelada') <> (data_cancelamento IS NOT NULL)) THEN
      RAISE WARNING 'fiscal_emitido: ha notas que violam cancelada <=> data; CHECK criado NOT VALID (validar depois do relatorio)';
      ALTER TABLE fiscal_emitido ADD CONSTRAINT fiscal_emitido_cancelada_data_check
        CHECK ((situacao = 'cancelada') = (data_cancelamento IS NOT NULL)) NOT VALID;
    ELSE
      ALTER TABLE fiscal_emitido ADD CONSTRAINT fiscal_emitido_cancelada_data_check
        CHECK ((situacao = 'cancelada') = (data_cancelamento IS NOT NULL));
    END IF;
  END IF;
END $$;
