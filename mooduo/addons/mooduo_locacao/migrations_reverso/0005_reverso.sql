-- Uma reversão de esquema com dados exige exportar e preservar a evidência primeiro.
DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM loc_assinatura_cliente) THEN
    RAISE EXCEPTION 'Há histórico de assinatura: preserve o histórico antes de reverter esta migração.';
  END IF;
END $$;
DROP TABLE loc_assinatura_cliente;
DROP FUNCTION loc_assinatura_preservar();
DELETE FROM mooduo_migration WHERE module = 'mooduo_locacao' AND filename = '0005_assinatura_cliente.sql';
