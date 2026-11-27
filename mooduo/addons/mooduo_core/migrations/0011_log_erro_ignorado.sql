-- mooduo_core — situação "ignorado" nos Logs de erro (decisão do dono, 24/11/2026).
-- nova: precisa de revisão · corrigida: consertado (se voltar, aparece de novo como nova)
-- ignorado: não é bug (404 de endereço digitado/robô, dado inválido recusado na tela...). Repetições somam no ignorado.

DO $$
DECLARE c text;
BEGIN
  FOR c IN SELECT conname FROM pg_constraint
            WHERE conrelid = 'mooduo_log_erro'::regclass AND contype = 'c'
              AND pg_get_constraintdef(oid) ILIKE '%situacao%'
  LOOP
    EXECUTE format('ALTER TABLE mooduo_log_erro DROP CONSTRAINT %I', c);
  END LOOP;
END $$;

ALTER TABLE mooduo_log_erro
  ADD CONSTRAINT mooduo_log_erro_situacao_check CHECK (situacao IN ('nova', 'corrigida', 'ignorado'));

-- Antes desta situação existir, "ignorado" era gravado como corrigida com a nota "ignorado – ...".
UPDATE mooduo_log_erro SET situacao = 'ignorado'
 WHERE situacao = 'corrigida' AND corrigida_por ILIKE 'ignorado%';

CREATE INDEX IF NOT EXISTS mooduo_log_erro_ignorado_fp ON mooduo_log_erro (fingerprint, id DESC)
  WHERE situacao = 'ignorado';
