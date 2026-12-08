-- Reverso da 0011_normal_retorno_desconhecido.sql. Rodar só à mão, numa cópia primeiro.
-- As normais "retorno desconhecido" voltam a "assinada" (o estado antigo dessas tentativas interrompidas).
DO $$
DECLARE antes text := current_setting('mooduo.allowed_company_ids', true);
BEGIN
  PERFORM set_config('mooduo.allowed_company_ids',
                     coalesce((SELECT '{' || string_agg(id::text, ',') || '}' FROM core_company), '{}'), true);
  UPDATE fiscal_emitido SET situacao = 'assinada' WHERE situacao = 'retorno_desconhecido';
  PERFORM set_config('mooduo.allowed_company_ids', coalesce(antes, ''), true);
END $$;
ALTER TABLE fiscal_emitido DROP CONSTRAINT IF EXISTS fiscal_emitido_situacao_check;
ALTER TABLE fiscal_emitido ADD CONSTRAINT fiscal_emitido_situacao_check
  CHECK (situacao IN ('rascunho','assinada','autorizada','denegada','rejeitada','cancelada','inutilizada','contingencia'));
DROP INDEX IF EXISTS fiscal_fila_nfce_normal_pendente;
ALTER TABLE fiscal_fila_nfce DROP COLUMN IF EXISTS normal_conferida_em;
ALTER TABLE fiscal_fila_nfce DROP COLUMN IF EXISTS normal_conferencia;
ALTER TABLE fiscal_fila_nfce DROP COLUMN IF EXISTS normal_emitido_id;
DELETE FROM mooduo_migration WHERE module = 'mooduo_fiscal_br' AND filename = '0011_normal_retorno_desconhecido.sql';
