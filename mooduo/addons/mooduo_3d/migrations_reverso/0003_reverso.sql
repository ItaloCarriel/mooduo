-- Reverso da 0003_construtor.sql. Rodar só à mão, numa cópia primeiro. Perde os rascunhos não publicados do construtor
-- (as receitas válidas e as versões publicadas ficam).
DROP INDEX IF EXISTS m3d_modelo_versao_uma_em_preparo;
ALTER TABLE m3d_modelo_versao
  DROP CONSTRAINT IF EXISTS m3d_modelo_versao_rascunho_chk,
  DROP COLUMN IF EXISTS rascunho;
DELETE FROM mooduo_migration WHERE module = 'mooduo_3d' AND filename = '0003_construtor.sql';
