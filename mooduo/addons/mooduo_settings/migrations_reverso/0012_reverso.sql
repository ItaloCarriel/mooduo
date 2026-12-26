-- Somente em uma cópia previamente validada. Não perder configuração de grupos.
DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM acesso_grupo WHERE codigo_operacao IS NOT NULL) THEN
    RAISE EXCEPTION 'Há grupos operacionais configurados; preserve e reconcilie os vínculos antes de reverter.';
  END IF;
END $$;
ALTER TABLE acesso_grupo DROP CONSTRAINT IF EXISTS acesso_grupo_operacao_nao_padrao;
ALTER TABLE acesso_grupo DROP COLUMN IF EXISTS codigo_operacao;
DELETE FROM mooduo_migration
 WHERE module = 'mooduo_settings' AND filename = '0012_codigo_operacao_grupo.sql';
