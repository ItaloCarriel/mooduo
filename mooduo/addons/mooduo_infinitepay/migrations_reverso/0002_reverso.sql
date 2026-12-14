-- Reverso da 0002_credencial_chave.sql. Apaga as chaves cifradas e o histórico: rodar só numa cópia
-- ou ao desfazer de fato. Não reverte se ainda houver conta ou cobrança sem variável de ambiente.
DO $$ BEGIN
 IF EXISTS (SELECT 1 FROM infinitepay_config WHERE segredo_ref IS NULL)
    OR EXISTS (SELECT 1 FROM infinitepay_cobranca WHERE segredo_ref IS NULL) THEN
  RAISE EXCEPTION 'Há conta ou cobrança InfinitePay sem variável de ambiente; ajuste antes de reverter.';
 END IF;
END $$;
DROP TABLE IF EXISTS infinitepay_credencial_historico;
DROP TABLE IF EXISTS infinitepay_credencial;
ALTER TABLE infinitepay_config ALTER COLUMN segredo_ref SET NOT NULL;
ALTER TABLE infinitepay_cobranca ALTER COLUMN segredo_ref SET NOT NULL;
DELETE FROM mooduo_migration WHERE module = 'mooduo_infinitepay' AND filename = '0002_credencial_chave.sql';
