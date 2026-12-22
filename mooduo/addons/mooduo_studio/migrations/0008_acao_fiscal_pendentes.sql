-- Ação do servidor nativa do Fiscal: transmitir notas pendentes (NF-e/NFC-e em contingência, na fila ou sem
-- retorno), consultando a chave antes de cada envio. A ação é semeada por mooduo_fiscal_br.pendentes e
-- agendada por empresa como ação programada (studio_cron), na tela Fiscal › Notas pendentes.
ALTER TABLE studio_action DROP CONSTRAINT IF EXISTS studio_action_kind_check;
ALTER TABLE studio_action ADD CONSTRAINT studio_action_kind_check
  CHECK (kind IN ('atualizar', 'criar', 'codigo', 'enviar', 'varias', 'fiscal_pendentes'));
