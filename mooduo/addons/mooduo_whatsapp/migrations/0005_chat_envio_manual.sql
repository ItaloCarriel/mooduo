-- Durable reservation for manual real replies; a stranded reservation stays unknown.
ALTER TABLE wa_chat_item DROP CONSTRAINT IF EXISTS wa_chat_item_direcao_check;
ALTER TABLE wa_chat_item ADD CONSTRAINT wa_chat_item_direcao_check
 CHECK (direcao IN ('entrada','rascunho','simulada','saida'));
ALTER TABLE wa_chat_item ADD COLUMN IF NOT EXISTS envio_estado text
 CHECK (envio_estado IS NULL OR envio_estado IN ('incerto','aceito','recusado','nao_enviado'));
ALTER TABLE wa_chat_item ADD COLUMN IF NOT EXISTS disparada_em timestamptz;
CREATE INDEX IF NOT EXISTS wa_chat_item_incerto ON wa_chat_item(company_id,conversa_id)
 WHERE envio_estado='incerto';

