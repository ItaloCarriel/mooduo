-- mooduo_mensagens 0006 (chat interno): contador de não lidas por canal e índice da conversa com as apagadas.
-- Só acréscimos. O liga/desliga do chat saiu da configuração mensagens.chat_canais (0005) para Módulos por empresa
-- (core_company_module, módulo mooduo_mensagens): a linha antiga da configuração, se existir, não é mais lida.

-- Até quando o membro (seguidor do fio) já leu: as não lidas são as mensagens dos outros depois disto. Vazio = conta
-- a partir de quando entrou (msg_seguidor.criado_em). Serve também ao chatter dos formulários (fase 2).
ALTER TABLE msg_seguidor ADD COLUMN IF NOT EXISTS lido_ate timestamptz;

-- A conversa do canal agora mostra também as apagadas ("Mensagem apagada"): o índice da paginação deixa de ser parcial.
DROP INDEX IF EXISTS msg_mensagem_fio_recentes;
CREATE INDEX IF NOT EXISTS msg_mensagem_fio_recentes ON msg_mensagem (fio_id, criada_em DESC, id DESC);
